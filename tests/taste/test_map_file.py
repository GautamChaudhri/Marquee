"""The taste map's file: built from a profile, read back, refused when it is not this
code's, and pruned. The fit is stubbed; the layout has its own tests."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from marquee.config import pipeline_settings, settings
from marquee.ml.artifact_codec import unicode_array, unicode_scalar
from marquee.taste import map as layout_module
from marquee.taste import map_file

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
MODEL = pipeline_settings.AI_MODEL


@pytest.fixture(autouse=True)
def _data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    return tmp_path / "data"


def _stub(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
    return layout_module.pca_fit(x, n)


def _profile(path: Path, liked: int = 24, disliked: int = 2, seed: int = 4) -> str:
    """A profile as the trainer writes one; returns its hash."""
    rng = np.random.default_rng(seed)
    centres = rng.standard_normal((3, 512))
    rows = centres[np.arange(liked + disliked) % 3] + rng.standard_normal((liked + disliked, 512))
    names = ["darkness", "aesthetic", "global_colorfulness", "symmetry"]  # no face_count
    values = rng.uniform(0, 1, (len(names), liked))
    values[0, 3] = np.nan
    payload = {
        "embeddings": rows[:liked].astype(np.float32),
        "poster_names": unicode_array([f"Movie {i} (2000).png" for i in range(liked)]),
        "poster_sha256s": unicode_array([f"{i:064x}" for i in range(liked)]),
        "model_name": unicode_scalar(MODEL),
        "calib_feature_names": unicode_array(names),
        "calib_feature_values": values,
    }
    if disliked:
        payload["neg_embeddings"] = rows[liked:].astype(np.float32)
        payload["neg_poster_names"] = unicode_array([f"{'e' * 63}{i}.jpg" for i in range(disliked)])
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, **payload)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _request(profile: Path, sha: str, previous: Path | None = None) -> map_file.BuildRequest:
    return map_file.BuildRequest(
        profile_path=str(profile),
        profile_sha256=sha,
        model_name=MODEL,
        out_path=str(map_file.map_path(sha)),
        previous_path=str(previous) if previous else None,
    )


def test_a_map_is_built_from_the_profile_and_reads_back(tmp_path: Path) -> None:
    profile = tmp_path / "profile.npz"
    sha = _profile(profile)

    facts = map_file.build(_request(profile, sha), fit=_stub, now=NOW)

    assert facts["rows"] == 26 and facts["liked"] == 24 and facts["disliked"] == 2
    assert facts["method"] == "umap" and facts["fallback"] is None  # the stub stands in
    data = map_file.read(map_file.map_path(sha), model_name=MODEL)
    assert data is not None
    assert (data.profile_sha256, data.model_name, data.built_at) == (sha, MODEL, NOW)
    assert data.liked.tolist() == [True] * 24 + [False] * 2
    assert data.poster_sha256s[:2] == [f"{0:064x}", f"{1:064x}"]
    assert data.poster_sha256s[24:] == ["", ""]
    assert data.keys()[0] == f"pos:{0:064x}" and data.keys()[25] == f"neg:{'e' * 63}1.jpg"
    assert data.pos2.shape == (26, 2) and data.pos3.shape == (26, 3)
    assert set(data.groups.tolist()) == set(range(4))  # every row grouped; k = 4 for 26 rows
    assert data.nearest.shape == (26, 8)
    # Measured values for liked rows; none for disliked rows; a value the profile lacks is
    # NaN everywhere, and a NaN the profile holds stays NaN.
    assert np.isnan(data.measures["darkness"][3])
    assert np.isfinite(data.measures["darkness"][:3]).all()
    assert np.isnan(data.measures["aesthetic"][24:]).all()
    assert np.isnan(data.measures["face_count"]).all()
    assert not map_file.temporary_path(map_file.map_path(sha)).exists()


def test_a_fit_that_raises_is_drawn_by_pca_and_the_file_says_why(tmp_path: Path) -> None:
    profile = tmp_path / "profile.npz"
    sha = _profile(profile)

    def broken(*_: object) -> np.ndarray:
        raise MemoryError("no room")

    facts = map_file.build(_request(profile, sha), fit=broken, now=NOW)
    data = map_file.read(map_file.map_path(sha), model_name=MODEL)
    assert facts["method"] == "pca" and facts["fallback"] == "MemoryError: no room"
    assert data is not None and data.method == "pca" and data.fallback == "MemoryError: no room"


def test_a_profile_that_is_not_the_one_named_is_refused(tmp_path: Path) -> None:
    profile = tmp_path / "profile.npz"
    _profile(profile)
    with pytest.raises(
        map_file.MapFileError,
        match=r"^The taste profile changed. Rebuild the map.\n.*does not hold the profile",
    ):
        map_file.build(_request(profile, "f" * 64), fit=_stub)
    assert not map_file.map_path("f" * 64).exists()


def test_a_map_starts_from_the_previous_one(tmp_path: Path) -> None:
    first = tmp_path / "first.npz"
    first_sha = _profile(first, liked=24)
    map_file.build(_request(first, first_sha), fit=_stub, now=NOW)
    second = tmp_path / "second.npz"
    second_sha = _profile(second, liked=26)  # the same 24 and two more
    starts: list[np.ndarray | None] = []

    def fit(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
        if n == 2:
            starts.append(start)
        return layout_module.pca_fit(x, n)

    facts = map_file.build(
        _request(second, second_sha, map_file.map_path(first_sha)), fit=fit, now=NOW
    )
    assert facts["started_from"] == first_sha
    assert starts[0] is not None
    data = map_file.read(map_file.map_path(second_sha), model_name=MODEL)
    assert data is not None and data.started_from == first_sha


def test_a_map_of_another_format_or_model_or_unreadable_is_no_map(tmp_path: Path) -> None:
    profile = tmp_path / "profile.npz"
    sha = _profile(profile)
    map_file.build(_request(profile, sha), fit=_stub, now=NOW)
    path = map_file.map_path(sha)
    assert map_file.read(path, model_name=MODEL) is not None
    assert map_file.read(path, model_name="another-model") is None
    assert map_file.read(path.with_name("missing.npz"), model_name=MODEL) is None

    with np.load(path, allow_pickle=False) as data:
        payload = {key: data[key] for key in data.files}
    np.savez(path, **{**payload, "format": np.asarray(99)})
    assert map_file.read(path, model_name=MODEL) is None
    path.write_bytes(b"not a zip file")
    assert map_file.read(path, model_name=MODEL) is None


def test_prune_keeps_the_active_map_and_the_newest_other() -> None:
    folder = settings.taste_map_dir
    folder.mkdir(parents=True)
    names = [f"{c * 64}.npz" for c in "abcd"]
    for age, name in enumerate(names):
        (folder / name).write_bytes(b"x")
        when = NOW.timestamp() - age * 60  # a is the newest, d the oldest
        os.utime(folder / name, (when, when))
    (folder / "notes.txt").write_bytes(b"left alone")

    removed = map_file.prune("c" * 64)

    assert sorted(removed) == [names[1], names[3]]
    assert sorted(p.name for p in folder.iterdir()) == sorted([names[0], names[2], "notes.txt"])
    assert map_file.prune("c" * 64) == []


def test_a_partial_file_is_discarded() -> None:
    path = map_file.map_path("a" * 64)
    path.parent.mkdir(parents=True)
    leftover = map_file.temporary_path(path)
    leftover.write_bytes(b"half")
    map_file.discard_temporary(path)
    assert not leftover.exists()
    map_file.discard_temporary(path)  # nothing there is no error


def test_a_map_path_needs_a_profile_hash() -> None:
    with pytest.raises(map_file.MapFileError):
        map_file.map_path("../escape")
