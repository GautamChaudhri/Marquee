"""The unranked run: what is shown, in what order, and that nothing else of the pipeline runs."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from PIL import Image

from marquee.cancellation import JobCancelledError
from marquee.config.pipeline import pipeline_settings
from marquee.integrations.sources.base import SkippedSource
from marquee.integrations.sources.candidate import PosterCandidate
from marquee.pipeline import runner, stacker, unranked
from marquee.pipeline.features import FeatureExtractor
from marquee.pipeline.types import CandidateScore, SubjectRef

RECORDED = Path(__file__).parent / "design_similarity.json"


# ── The faster linkage ─────────────────────────────────────────────────────


def _recorded() -> np.ndarray:
    rows = json.loads(RECORDED.read_text())["rows"]
    sim = np.eye(len(rows) + 1)
    for i, row in enumerate(rows):
        sim[i, i + 1 :] = sim[i + 1 :, i] = row
    return sim


@pytest.mark.parametrize("threshold", [0.6, 0.75, 0.82, 0.88, 0.95])
def test_the_linkage_equals_the_stackers_on_a_real_movies_posters(threshold: float) -> None:
    sim = _recorded()
    expected = stacker._cluster(len(sim), sim, threshold)
    assert unranked.cluster_average_linkage(len(sim), sim, threshold) == expected
    assert 1 < len(expected) < len(sim)


@pytest.mark.parametrize("seed", range(12))
def test_the_linkage_equals_the_stackers_on_random_posters(seed: int) -> None:
    rng = np.random.default_rng(seed)
    n = int(rng.integers(2, 45))
    centres = rng.normal(size=(int(rng.integers(1, 9)), 16))
    vectors = centres[rng.integers(0, len(centres), n)] + rng.normal(0, 0.45, (n, 16))
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    sim = vectors @ vectors.T
    if seed % 3 == 1:
        sim = np.round(sim, 1)  # many ties: the first pair must win, as in the loop
    if seed % 3 == 2:
        broken = int(rng.integers(0, n))
        sim[broken, :] = sim[:, broken] = np.nan
    for threshold in (-2.0, 0.3, 0.7, 0.9):
        assert unranked.cluster_average_linkage(n, sim, threshold) == stacker._cluster(
            n, sim, threshold
        )


def test_the_linkage_of_nothing_and_of_one_poster() -> None:
    assert unranked.cluster_average_linkage(0, np.zeros((0, 0)), 0.9) == []
    assert unranked.cluster_average_linkage(1, np.eye(1), 0.9) == [[0]]


# ── A run ──────────────────────────────────────────────────────────────────


def _jpeg(shade: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (500, 750), shade).save(out, format="JPEG")
    return out.getvalue()


RED, GREEN, BLUE = (200, 10, 10), (10, 200, 10), (10, 10, 200)
TMDB = {
    # In TMDB's order, which is not the file names'.
    "zed.jpg": _jpeg(GREEN),
    "mid.jpg": _jpeg(RED),
    "twin.jpg": _jpeg(GREEN),  # the same bytes as zed.jpg
    "abc.jpg": _jpeg((12, 198, 10)),  # zed's design, other bytes
    "tiny.jpg": b"",  # under the width floor: never downloaded
    "gone.jpg": b"",  # its download fails
}


class _TMDBClient:
    def __init__(self, **_kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> _TMDBClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_movie_images(self, _tmdb_id: int) -> list[PosterCandidate]:
        return [
            PosterCandidate(
                f"/{name}", 300 if name == "tiny.jpg" else 2000, 3000, 2 / 3, "en", 5.0, 3
            )
            for name in TMDB
        ]

    async def get_movie_primary_poster(self, _tmdb_id: int) -> str:
        return "zed.jpg"


class _Fanart:
    name = "fanart"

    async def list_posters(self, _tmdb_id: int) -> list[PosterCandidate]:
        return [
            PosterCandidate(
                "/fanart-7.jpg",
                1000,
                1426,
                1000 / 1426,
                None,
                0.0,
                0,
                provider="fanart",
                provider_ref="7",
                provider_meta={"path": "/fanart/x.jpg"},
            )
        ]

    async def download(self, _candidate: PosterCandidate) -> httpx.Response:
        return httpx.Response(200, content=_jpeg(BLUE), headers={"content-type": "image/jpeg"})

    async def close(self) -> None:
        return None


class _Encoder:
    """Embeds a flat picture as its colour, so equal colours share a design."""

    model_name = "fake"
    available = True

    def __init__(self) -> None:
        self.batches = 0

    def encode_batch(self, pixels: list[np.ndarray]) -> np.ndarray:
        self.batches += 1
        means = np.stack([p.reshape(3, -1).mean(axis=1) for p in pixels])
        # Undo most of the normalization's offset, which would make every picture alike.
        means = means - means.min(axis=1, keepdims=True)
        return (means / np.linalg.norm(means, axis=1, keepdims=True)).astype(np.float32)


@pytest.fixture
def movie_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """A run with fake sources and models. Anything a ranked run does beyond fetching raises."""

    async def download(poster: PosterCandidate, destination: Path, _client: Any):  # noqa: ANN202
        if poster.file_name == "gone.jpg":
            return "error", RuntimeError("TMDB answered HTTP 500")
        destination.write_bytes(TMDB[poster.file_name])
        return "downloaded", None

    def never(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("an unranked run must not do this")

    monkeypatch.setattr(runner, "_download_poster", download)
    monkeypatch.setattr(unranked, "TMDBClient", _TMDBClient)
    for name in (
        "marquee.pipeline.ocr_filter.PosterTextFilter.start_ocr_pool",
        "marquee.pipeline.ocr_filter.PosterTextFilter.__init__",
        "marquee.pipeline.ocr_filter._load_ocr",
        "marquee.pipeline.runner.run_sync_stages",
        "marquee.pipeline.runner.select_scorer",
        "marquee.pipeline.features.NumpyTasteStore",
        "marquee.pipeline.features.FeatureExtractor.preflight",
        "marquee.pipeline.features.FeatureExtractor.extract_style_batch",
        "marquee.pipeline.features.FeatureExtractor.complete_batch",
    ):
        monkeypatch.setattr(name, never)
    dino, clip = _Encoder(), _Encoder()
    extractor = FeatureExtractor(
        personalization_mode="collecting",
        encoder=clip,  # type: ignore[arg-type]
        dino_encoder=dino,  # type: ignore[arg-type]
        embedding_cache_enabled=False,
    )
    events: list[tuple[str, str]] = []
    left: list[int | None] = []

    def progress(event: Any) -> None:
        events.append((event.stage, event.state))
        if event.state == "end":
            left.append(event.survivors)

    return {
        "dino": dino,
        "clip": clip,
        "events": events,
        "left": left,
        "kwargs": {
            "movie": SubjectRef(id=9, title="Heat", tmdb_id=949),
            "run_dir": tmp_path / "00000001-heat",
            "tmdb_token": "token",
            "progress": progress,
            "extractor": extractor,
            "sources": [_Fanart(), SkippedSource("mediux", "Off in Settings")],
            "source_cache": tmp_path / "cache",
        },
    }


async def test_every_poster_is_shown_in_the_order_fetched_grouped_by_design(
    movie_run: dict[str, Any],
) -> None:
    output = await unranked.run_unranked(**movie_run["kwargs"])

    folder = movie_run["kwargs"]["run_dir"]
    archive = json.loads((folder / "run.json").read_text())
    assert archive == json.loads(json.dumps(output.payload))
    assert archive["run_type"] == "unranked"
    assert archive["status"] == output.status == "completed"
    assert archive["designs"] == [
        {"design": 1, "posters": ["zed.jpg", "abc.jpg"]},
        {"design": 2, "posters": ["mid.jpg"]},
        {"design": 3, "posters": ["fanart-7.jpg"]},
    ]
    rows = {row["orig_filename"]: row for row in archive["candidates"]}
    # Every poster found is on record, in the order the sources gave them.
    assert list(rows) == [*TMDB, "fanart-7.jpg"]
    assert (rows["abc.jpg"]["design"], rows["abc.jpg"]["label"]) == (1, "B")
    assert rows["abc.jpg"]["stage_reached"] == "designs"
    assert rows["abc.jpg"]["rejection_reason"] is None
    assert (rows["zed.jpg"]["width"], rows["zed.jpg"]["height"]) == (2000, 3000)
    assert rows["fanart-7.jpg"]["provider"] == "fanart"
    assert rows["fanart-7.jpg"]["provider_ref"] == "7"
    # What is not shown says why, as the fetch and duplicate stages of a ranked run do.
    assert rows["twin.jpg"]["rejection_reason"] == "dedup_sha256"
    assert rows["twin.jpg"]["dedup_kept"] == "zed.jpg"
    assert rows["tiny.jpg"]["rejection_reason"] == "resolution_floor"
    assert rows["gone.jpg"]["rejection_reason"] == "download_error: TMDB answered HTTP 500"
    assert all(rows[name]["design"] is None for name in ("twin.jpg", "tiny.jpg", "gone.jpg"))
    assert output.counts == {
        "posters_found": 7,
        "downloaded": 5,
        "skipped": 0,
        "errors": 1,
        "metadata_gated": 1,
        "posters": 4,
        "designs": 3,
    }
    assert archive["providers"]["fanart"]["downloaded"] == 1
    assert archive["providers"]["mediux"]["state"] == "skipped"
    # The 500 px files, the log, and the record: no stage folder, no re-sort record.
    assert sorted(path.name for path in folder.iterdir()) == [
        "abc.jpg",
        "fanart-7.jpg",
        "mid.jpg",
        "pipeline.log",
        "run.json",
        "twin.jpg",
        "zed.jpg",
    ]
    assert movie_run["events"] == [
        (stage, state) for stage in ("fetch", "sha256", "designs") for state in ("start", "end")
    ]
    # What each stage leaves is posters, the last one's too.
    assert movie_run["left"] == [5, 4, 4]
    # Grouped on DINOv2 alone.
    assert movie_run["dino"].batches == 1
    assert movie_run["clip"].batches == 0


async def test_the_designs_are_the_stackers_on_the_same_signal(
    movie_run: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline_settings, "STACK_SIM_THRESHOLD", 0.5)
    output = await unranked.run_unranked(**movie_run["kwargs"])
    folder = movie_run["kwargs"]["run_dir"]
    ranked = [
        CandidateScore(image_path=folder / name, orig_filename=name, final_score=0.5)
        for name in ("zed.jpg", "mid.jpg", "abc.jpg", "fanart-7.jpg")
    ]
    unranked.set_signals(ranked, movie_run["kwargs"]["extractor"])
    stacks = stacker.assign_stacks(ranked)
    assert sorted(sorted(m.orig_filename for m in stack.members) for stack in stacks) == sorted(
        sorted(design["posters"])
        for design in output.payload["designs"]  # type: ignore[attr-defined]
    )


@pytest.mark.parametrize(
    "values", [{"STACK_SIGNAL": "clip"}, {"STACK_SIGNAL": "dino", "DINO_ENABLED": "off"}]
)
async def test_clip_groups_the_designs_when_the_run_says_so(
    movie_run: dict[str, Any], monkeypatch: pytest.MonkeyPatch, values: dict[str, str]
) -> None:
    for name, value in values.items():
        monkeypatch.setattr(pipeline_settings, name, value)
    output = await unranked.run_unranked(**movie_run["kwargs"])
    assert output.counts["designs"] == 3
    assert (movie_run["dino"].batches, movie_run["clip"].batches) == (0, 1)
    # The second time each embedding comes from the cache.
    kwargs = {**movie_run["kwargs"], "run_dir": movie_run["kwargs"]["run_dir"].with_name("again")}
    await unranked.run_unranked(**kwargs)
    assert movie_run["clip"].batches == 1


async def test_a_perceptual_hash_needs_no_model(
    movie_run: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("imagehash")
    monkeypatch.setattr(pipeline_settings, "STACK_SIGNAL", "phash")
    output = await unranked.run_unranked(**movie_run["kwargs"])
    assert output.counts["posters"] == 4
    assert (movie_run["dino"].batches, movie_run["clip"].batches) == (0, 0)


async def test_with_grouping_off_every_poster_is_a_design(
    movie_run: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipeline_settings, "STACK_ENABLED", False)
    output = await unranked.run_unranked(**movie_run["kwargs"])
    assert output.counts["designs"] == output.counts["posters"] == 4
    assert (movie_run["dino"].batches, movie_run["clip"].batches) == (0, 0)


async def test_a_file_that_does_not_decode_is_shown_as_its_own_design(
    movie_run: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(TMDB, "abc.jpg", b"not a picture")
    output = await unranked.run_unranked(**movie_run["kwargs"])
    assert [design["posters"] for design in output.payload["designs"]] == [  # type: ignore[attr-defined]
        ["zed.jpg"],
        ["mid.jpg"],
        ["abc.jpg"],
        ["fanart-7.jpg"],
    ]


async def test_a_canceled_run_stops_and_lets_go_of_its_log(movie_run: dict[str, Any]) -> None:
    import logging

    handlers = list(logging.getLogger("marquee").handlers)
    with pytest.raises(JobCancelledError):
        await unranked.run_unranked(**movie_run["kwargs"], should_cancel=lambda: True)
    assert logging.getLogger("marquee").handlers == handlers
    assert not (movie_run["kwargs"]["run_dir"] / "run.json").exists()
