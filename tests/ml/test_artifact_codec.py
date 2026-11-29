from __future__ import annotations

import numpy as np
import pytest

from marquee.ml.artifact_codec import (
    GENRES_JSON_KEY,
    ArtifactMigrationError,
    decode_json_string_array,
    decode_unicode_list,
    decode_unicode_scalar,
    ensure_safe_artifact,
    json_string_array,
    load_npz_safe,
    save_npz_atomic,
    unicode_array,
    unicode_scalar,
    validate_payload,
)
from marquee.ml.taste_store import NumpyTasteStore
from marquee.ml.zeroshot import ZeroShotAxes


def test_codec_roundtrip_helpers():
    rows = [["Action", "Drama"], [], ["Comedy"]]
    encoded = json_string_array(rows)
    assert decode_json_string_array(encoded) == rows
    names = unicode_array(["a.jpg", "b.jpg"])
    assert decode_unicode_list(names) == ["a.jpg", "b.jpg"]
    assert decode_unicode_scalar(unicode_scalar("clip-vit-b-32")) == "clip-vit-b-32"


def test_legacy_taste_profile_migrates_and_loads(tmp_path):
    path = tmp_path / "taste_profile.clip-vit-b-32.npz"
    embeddings = np.eye(3, 512, dtype=np.float32)
    centroid = embeddings.mean(axis=0)
    centroid /= np.linalg.norm(centroid)
    np.savez(
        path,
        embeddings=embeddings,
        poster_names=np.asarray(["a.jpg", "b.jpg", "c.jpg"], dtype=object),
        centroid_emb=centroid.astype(np.float32),
        model_name=np.asarray("clip-vit-b-32"),
        calib_feature_names=np.asarray(["darkness"], dtype=object),
        calib_feature_values=np.asarray([[0.4, 0.5, 0.6]], dtype=np.float64),
        genres=np.asarray([["Action"], ["Drama"], []], dtype=object),
    )

    result = ensure_safe_artifact(path, "taste_profile")
    assert result.migrated is True
    with load_npz_safe(path) as data:
        assert decode_unicode_list(data["poster_names"]) == ["a.jpg", "b.jpg", "c.jpg"]
        assert decode_unicode_list(data["calib_feature_names"]) == ["darkness"]
        assert decode_json_string_array(data[GENRES_JSON_KEY]) == [
            ["Action"],
            ["Drama"],
            [],
        ]
    store = NumpyTasteStore(path)
    assert store.size == 3


def test_legacy_zeroshot_axes_migrates_and_loads(tmp_path):
    path = tmp_path / "zeroshot_axes.clip-vit-b-32.npz"
    np.savez(
        path,
        axis_names=np.asarray(["axis_one", "axis_two"], dtype=object),
        directions=np.zeros((2, 512), dtype=np.float32),
        model_name=np.asarray("clip-vit-b-32"),
    )

    assert ensure_safe_artifact(path, "zeroshot_axes").migrated is True
    loaded = ZeroShotAxes.load(path, expected_model_name="clip-vit-b-32")
    assert loaded is not None
    assert loaded.axis_names == ["axis_one", "axis_two"]


def _taste_map(rows: int = 3) -> dict[str, np.ndarray]:
    """A taste map as ``marquee.taste.map_file`` writes one."""
    return {
        "format": np.asarray(1, dtype=np.int64),
        "profile_sha256": unicode_scalar("a" * 64),
        "model_name": unicode_scalar("clip-vit-b-32"),
        "built_at": unicode_scalar("2026-11-29T00:00:00+00:00"),
        "method": unicode_scalar("pca"),
        "fallback": unicode_scalar(""),
        "started_from": unicode_scalar(""),
        "poster_sha256s": unicode_array([f"{i:064x}" for i in range(rows - 1)] + [""]),
        "poster_names": unicode_array([f"p{i}.png" for i in range(rows)]),
        "liked": np.asarray([True] * (rows - 1) + [False]),
        "coords_2d": np.zeros((rows, 2)),
        "coords_3d": np.zeros((rows, 3)),
        "groups": np.full(rows, -1, dtype=np.int64),
        "nearest": np.asarray([[(i + 1) % rows] for i in range(rows)], dtype=np.int64),
        "nearest_similarity": np.full((rows, 1), 0.5),
        "measure_names": unicode_array(["darkness"]),
        "measure_values": np.asarray([[0.1, 0.2, np.nan]]),
    }


def test_a_taste_map_is_validated_by_its_shapes(tmp_path):
    path = tmp_path / "cache" / "taste-map" / f"{'a' * 64}.npz"
    save_npz_atomic(path, _taste_map())
    assert ensure_safe_artifact(path, "taste_map").migrated is False

    for key, bad in (
        ("coords_2d", np.zeros((2, 2))),
        ("coords_3d", np.full((3, 3), np.nan)),
        ("nearest", np.asarray([[5], [0], [1]], dtype=np.int64)),
        ("measure_values", np.zeros((2, 3))),
    ):
        broken = {**_taste_map(), key: bad}
        with pytest.raises(ArtifactMigrationError):
            validate_payload("taste_map", broken)
    without = _taste_map()
    del without["groups"]
    with pytest.raises(ArtifactMigrationError, match="missing required keys: groups"):
        validate_payload("taste_map", without)


def test_an_old_taste_map_is_refused_and_left_untouched(tmp_path):
    """The old app's map file (object arrays, other keys) is not this map: the codec will not
    migrate it, and leaves the file as it was. The map job writes a new one beside it."""
    map_path = tmp_path / "cache" / "taste_map.clip-vit-b-32.npz"
    map_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        map_path,
        coords_3d=np.zeros((3, 3), dtype=np.float32),
        coords_2d=np.zeros((3, 2), dtype=np.float32),
        poster_names=np.asarray(["a.jpg", "b.jpg", "c.jpg"], dtype=object),
        self_knn=np.asarray([0.9, 0.8, 0.7], dtype=np.float64),
        projection_method=np.asarray("pca"),
        computed_at=np.asarray("2026-06-17T00:00:00+00:00"),
        cluster_names=np.asarray(["0:Cluster 0 (3)"], dtype=object),
        genres=np.asarray([["Action"], [], ["Drama"]], dtype=object),
    )
    original = map_path.read_bytes()

    with pytest.raises(ArtifactMigrationError):
        ensure_safe_artifact(map_path, "taste_map")
    assert map_path.read_bytes() == original


def test_failed_migration_leaves_original_untouched(tmp_path):
    path = tmp_path / "taste_profile.clip-vit-b-32.npz"
    embeddings = np.eye(1, 512, dtype=np.float32)
    centroid = embeddings[0]
    np.savez(
        path,
        embeddings=embeddings,
        poster_names=np.asarray(["a.jpg"], dtype=object),
        centroid_emb=centroid,
        model_name=np.asarray("clip-vit-b-32"),
        unsupported=np.asarray([{"bad": "payload"}], dtype=object),
    )
    original = path.read_bytes()
    with pytest.raises(ArtifactMigrationError):
        ensure_safe_artifact(path, "taste_profile")
    assert path.read_bytes() == original


def _tv_profile(tmp_path, **overrides):
    """A TV profile carrying the per-poster subject tags the library scan produces."""
    path = tmp_path / "taste_profile.tv.clip-vit-b-32.npz"
    embeddings = np.eye(3, 512, dtype=np.float32)
    payload = {
        "embeddings": embeddings,
        "poster_names": unicode_array(["show-1.jpg", "season-1-01.jpg", "show-2.jpg"]),
        "asset_kinds": unicode_array(["show", "season", "show"]),
        "series_titles": unicode_array(["Barry", "Barry", "Legion"]),
        "season_numbers": np.asarray([-1, 1, -1], dtype=np.int32),
        "centroid_emb": embeddings.mean(axis=0).astype(np.float32),
        "model_name": unicode_scalar("clip-vit-b-32"),
    }
    payload.update(overrides)
    np.savez(path, **payload)
    return path


def test_tv_profile_subject_tags_survive_the_production_loader(tmp_path):
    path = _tv_profile(tmp_path)

    assert ensure_safe_artifact(path, "taste_profile_tv").migrated is False
    store = NumpyTasteStore(path)
    store._ensure_loaded()

    assert store.metadata == [
        {"filename": "show-1.jpg", "asset_kind": "show", "series_title": "Barry"},
        {
            "filename": "season-1-01.jpg",
            "asset_kind": "season",
            "series_title": "Barry",
            "season_number": 1,
        },
        {"filename": "show-2.jpg", "asset_kind": "show", "series_title": "Legion"},
    ]


def test_movie_profile_omits_the_tv_only_subject_tags(tmp_path):
    """Movies carry no series identity, so those keys stay absent rather than blank."""
    path = tmp_path / "taste_profile.clip-vit-b-32.npz"
    embeddings = np.eye(2, 512, dtype=np.float32)
    np.savez(
        path,
        embeddings=embeddings,
        poster_names=unicode_array(["a.jpg", "b.jpg"]),
        asset_kinds=unicode_array(["movie", "movie"]),
        centroid_emb=embeddings.mean(axis=0).astype(np.float32),
        model_name=unicode_scalar("clip-vit-b-32"),
    )

    store = NumpyTasteStore(path)
    store._ensure_loaded()

    assert store.metadata == [
        {"filename": "a.jpg", "asset_kind": "movie"},
        {"filename": "b.jpg", "asset_kind": "movie"},
    ]


def test_partial_subject_tags_are_rejected(tmp_path):
    """A profile that can name only some of its posters is not attributable."""
    path = _tv_profile(tmp_path, series_titles=unicode_array(["Barry", "Barry"]))

    with pytest.raises(ArtifactMigrationError, match="series_titles length"):
        ensure_safe_artifact(path, "taste_profile_tv")


def test_series_titles_without_season_numbers_are_rejected(tmp_path):
    path = tmp_path / "taste_profile.tv.clip-vit-b-32.npz"
    embeddings = np.eye(2, 512, dtype=np.float32)
    np.savez(
        path,
        embeddings=embeddings,
        poster_names=unicode_array(["show-1.jpg", "show-2.jpg"]),
        series_titles=unicode_array(["Barry", "Legion"]),
        centroid_emb=embeddings.mean(axis=0).astype(np.float32),
        model_name=unicode_scalar("clip-vit-b-32"),
    )

    with pytest.raises(ArtifactMigrationError, match="must travel together"):
        ensure_safe_artifact(path, "taste_profile_tv")
