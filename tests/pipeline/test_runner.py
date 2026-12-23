"""Run archives must never contain NaN/Infinity — Starlette renders responses
with ``allow_nan=False``, so a single archived NaN would 500 every endpoint
that replays the archive (/api/pipeline/runs/{id}, /rescore, feedback)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from marquee.integrations.sources.base import SkippedSource, SourceFailedError
from marquee.integrations.sources.candidate import PosterCandidate
from marquee.integrations.sources.renditions import working_copy
from marquee.logging import PlainMessageError
from marquee.pipeline import runner
from marquee.pipeline.gate import PosterGate
from marquee.pipeline.runner import _attach_ocr_diagnostics, write_run_json
from marquee.pipeline.types import CandidateScore, OCRCandidateResult, SubjectRef


def _strict_loads(text: str) -> dict:
    def _reject(constant: str) -> None:
        raise AssertionError(f"archive contains non-finite literal {constant!r}")

    return json.loads(text, parse_constant=_reject)


def test_write_run_json_strips_nonfinite(tmp_path):
    payload = {
        "plain_nan": float("nan"),
        "plain_inf": float("inf"),
        "np_nan": np.float64("nan"),
        "np_value": np.float32(0.5),
        "array": np.array([1.0, np.nan, -np.inf]),
        "nested": {"deep": [{"x": float("nan")}, 2.0]},
        "fine": 1.25,
        "text": "NaN",  # strings must survive untouched
    }
    path = tmp_path / "run.json"
    write_run_json(path, payload)

    data = _strict_loads(path.read_text())
    assert data["plain_nan"] is None
    assert data["plain_inf"] is None
    assert data["np_nan"] is None
    assert data["np_value"] == pytest.approx(0.5)
    assert data["array"] == [1.0, None, None]
    assert data["nested"]["deep"][0]["x"] is None
    assert data["nested"]["deep"][1] == 2.0
    assert data["fine"] == 1.25
    assert data["text"] == "NaN"


def _ocr_result(*, accepted: bool, diagnostics: dict) -> OCRCandidateResult:
    return OCRCandidateResult(
        image_path=Path("poster.jpg"),
        accepted=accepted,
        detected_text="tomahawk",
        reason=None if accepted else "text_heavy",
        title_bbox=None,
        diagnostics=diagnostics,
    )


def _region(text: str, **extra) -> dict:
    return {
        "text": text,
        "confidence": 0.9,
        "category": "title",
        "is_title": True,
        "is_title_fragment": True,
        "is_significant": False,
        "counts_toward_rejection": False,
        "pass": "bottom",
        "title_match_source": "box",
        **extra,
    }


def test_archive_regions_without_the_added_text_rules_are_unchanged():
    """With both switches off the trace has no block of theirs: an accepted candidate keeps
    no regions and a rejected one keeps the same keys as before the two rules."""
    trace = {"detected_boxes": [_region("TOMA")]}
    accepted = CandidateScore(image_path=Path("a.jpg"), orig_filename="a.jpg")
    _attach_ocr_diagnostics(accepted, _ocr_result(accepted=True, diagnostics=trace))
    assert accepted.ocr_display_regions is None

    rejected = CandidateScore(image_path=Path("r.jpg"), orig_filename="r.jpg")
    _attach_ocr_diagnostics(rejected, _ocr_result(accepted=False, diagnostics=trace))
    assert rejected.ocr_display_regions is not None
    assert set(rejected.ocr_display_regions[0]) == {
        "text",
        "confidence",
        "category",
        "semantic_source",
        "semantic_span_text",
        "is_title",
        "is_title_fragment",
        "is_significant",
        "counts_toward_rejection",
    }


@pytest.mark.parametrize("block", ["small_copy_retry", "title_piece_rule", "second_read_rule"])
def test_archive_keeps_every_region_with_its_pass_when_an_added_rule_is_on(block: str):
    """A later reader can tell why a poster passed: every candidate keeps its regions, each
    with the pass that read it and whether it counted as a piece of the title."""
    trace = {
        block: {"triggered": True},
        "detected_boxes": [
            _region("TOMA"),
            _region("RAHAWN", title_match_source="title_piece", is_title_piece=True),
            _region("BONE", **{"pass": "small_60"}),
        ],
    }
    accepted = CandidateScore(image_path=Path("a.jpg"), orig_filename="a.jpg")
    _attach_ocr_diagnostics(accepted, _ocr_result(accepted=True, diagnostics=trace))
    regions = {region["text"]: region for region in accepted.ocr_display_regions or []}
    assert regions["TOMA"]["pass"] == "bottom"
    assert regions["TOMA"]["is_title_piece"] is False
    assert regions["RAHAWN"]["is_title_piece"] is True
    assert regions["BONE"]["pass"] == "small_60"


def test_archive_marks_what_the_second_read_rule_set_aside():
    """With the rule on, every region says whether it was set aside as a second read of the
    title; a region the rule set aside no longer counts toward rejection."""
    trace = {
        "second_read_rule": {"triggered": True, "second_reads": 1},
        "detected_boxes": [
            _region("WIND RIVER", **{"pass": "full"}, is_second_read=False),
            _region(
                "NATT",
                category="other",
                is_title=False,
                is_title_fragment=False,
                is_significant=True,
                is_second_read=True,
            ),
        ],
    }
    accepted = CandidateScore(image_path=Path("a.jpg"), orig_filename="a.jpg")
    _attach_ocr_diagnostics(accepted, _ocr_result(accepted=True, diagnostics=trace))
    regions = {region["text"]: region for region in accepted.ocr_display_regions or []}
    assert regions["WIND RIVER"]["is_second_read"] is False
    assert regions["NATT"]["is_second_read"] is True
    assert regions["NATT"]["counts_toward_rejection"] is False
    assert regions["NATT"]["pass"] == "bottom"


def test_archive_regions_carry_no_second_read_mark_without_the_rule():
    """With the second-read rule off its block is not in the trace, and no region gets the
    mark: the archive is what it was with the other two rules alone."""
    trace = {"small_copy_retry": {"triggered": False}, "detected_boxes": [_region("TOMA")]}
    rejected = CandidateScore(image_path=Path("r.jpg"), orig_filename="r.jpg")
    _attach_ocr_diagnostics(rejected, _ocr_result(accepted=False, diagnostics=trace))
    assert rejected.ocr_display_regions is not None
    assert "is_second_read" not in rejected.ocr_display_regions[0]


# ── Poster sources beside TMDB ─────────────────────────────────────────────


def _jpeg(width: int, height: int, shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (shade, 40, 80)).save(out, format="JPEG")
    return out.getvalue()


def _tmdb(name: str) -> PosterCandidate:
    return PosterCandidate(f"/{name}", 2000, 3000, 2 / 3, "en", 5.5, 4)


class FakeTMDB:
    async def get_movie_images(self, _tmdb_id: int) -> list[PosterCandidate]:
        return [_tmdb("aaa.jpg"), _tmdb("bbb.jpg")]

    async def get_movie_primary_poster(self, _tmdb_id: int) -> str:
        return "aaa.jpg"


class FakeSource:
    def __init__(self, name: str, posters: list[PosterCandidate], *, fail: str | None = None):
        self.name = name
        self.posters = posters
        self.fail = fail
        self.downloads: list[str] = []

    async def list_posters(self, _tmdb_id: int) -> list[PosterCandidate]:
        if self.fail:
            raise SourceFailedError(self.fail)
        return self.posters

    async def download(self, candidate: PosterCandidate) -> httpx.Response:
        self.downloads.append(candidate.file_name)
        if candidate.file_name.endswith("-broken.jpg"):
            return httpx.Response(200, text="<html>", headers={"content-type": "text/html"})
        return httpx.Response(
            200, content=_jpeg(1000, 1426, 200), headers={"content-type": "image/jpeg"}
        )

    async def close(self) -> None:
        return None


def _fanart(image_id: str) -> PosterCandidate:
    return PosterCandidate(
        f"/fanart-{image_id}.jpg",
        1000,
        1426,
        1000 / 1426,
        None,
        0.0,
        0,
        provider="fanart",
        provider_ref=image_id,
        provider_meta={"path": "/fanart/x.jpg"},
    )


@pytest.fixture
def tmdb_downloads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    fetched: list[str] = []

    async def fake_download(poster, destination: Path, _client):  # noqa: ANN001
        fetched.append(poster.file_name)
        destination.write_bytes(_jpeg(500, 750, 10))
        return "downloaded", None

    monkeypatch.setattr(runner, "_download_poster", fake_download)
    return fetched


async def _fetch(tmp_path: Path, sources) -> runner.FetchOutcome:  # noqa: ANN001
    return await runner.fetch_and_download(
        tmdb=FakeTMDB(),  # type: ignore[arg-type]
        movie=SubjectRef(id=1, title="Die Hard", tmdb_id=562),
        originals_dir=tmp_path / "run",
        timings={},
        sources=sources,
        source_cache=tmp_path / "cache",
    )


async def test_tmdb_alone_reports_only_tmdb(tmp_path: Path, tmdb_downloads: list[str]) -> None:
    (tmp_path / "run").mkdir()
    outcome = await _fetch(tmp_path, ())
    assert sorted(outcome.candidate_map) == ["aaa.jpg", "bbb.jpg"]
    assert set(outcome.providers) == {"tmdb"}
    assert outcome.providers["tmdb"]["found"] == 2
    assert not (tmp_path / "cache").exists()


async def test_an_optional_source_adds_working_copies_and_keeps_what_it_sent(
    tmp_path: Path, tmdb_downloads: list[str]
) -> None:
    (tmp_path / "run").mkdir()
    fanart = FakeSource("fanart", [_fanart("7"), _fanart("8-broken")])
    outcome = await _fetch(tmp_path, [fanart, SkippedSource("mediux", "Off in Settings")])

    assert sorted(outcome.candidate_map) == [
        "aaa.jpg",
        "bbb.jpg",
        "fanart-7.jpg",
        "fanart-8-broken.jpg",
    ]
    working = tmp_path / "run" / "fanart-7.jpg"
    kept = tmp_path / "cache" / "fanart-7.jpg"
    assert working.read_bytes() == working_copy(kept.read_bytes())
    with Image.open(working) as image:
        assert image.width == 500
    assert outcome.providers["fanart"] == {
        "state": "asked",
        "reason": None,
        "found": 2,
        "downloaded": 1,
        "errors": 1,
        "error_samples": [outcome.providers["fanart"]["error_samples"][0]],
    }
    assert "Not an image (text/html)" in outcome.providers["fanart"]["error_samples"][0]
    assert outcome.providers["mediux"]["state"] == "skipped"
    assert outcome.providers["mediux"]["reason"] == "Off in Settings"
    assert outcome.records["fanart-8-broken.jpg"].rejection_reason.startswith("download_error")
    assert tmdb_downloads == ["aaa.jpg", "bbb.jpg"]


async def test_the_log_says_what_is_wrong_with_a_fetched_file(
    tmp_path: Path, tmdb_downloads: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    class CutOff(FakeSource):
        async def download(self, candidate: PosterCandidate) -> httpx.Response:
            return httpx.Response(200, content=b"cut", headers={"content-type": "image/jpeg"})

    (tmp_path / "run").mkdir()
    outcome = await _fetch(tmp_path, [CutOff("fanart", [_fanart("7")])])
    # The record keeps the page's text; the log adds the reader's.
    assert outcome.records["fanart-7.jpg"].rejection_reason == "download_error: Image unreadable"
    assert "error=Image unreadable (cannot identify image file" in caplog.text


def test_the_log_says_why_a_poster_was_not_measured(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.jpg"
    record = CandidateScore(image_path=file, orig_filename="a.jpg")
    runner.score_and_gate(
        {"a.jpg": record},
        [
            (
                OCRCandidateResult(file, True, "", None, None),
                PlainMessageError("The poster could not be measured", "no face in it"),
            )
        ],
        scorer=None,
        gate=PosterGate(),
        signal=lambda *_: None,
        personalization_mode="personalized",
        errored_dir=None,
    )
    assert record.rejection_reason == "feature_error: The poster could not be measured"
    assert "error=The poster could not be measured (no face in it)" in caplog.text


async def test_a_failing_optional_source_never_fails_the_run(
    tmp_path: Path, tmdb_downloads: list[str]
) -> None:
    (tmp_path / "run").mkdir()
    outcome = await _fetch(tmp_path, [FakeSource("mediux", [], fail="Mediux answered HTTP 503")])
    assert sorted(outcome.candidate_map) == ["aaa.jpg", "bbb.jpg"]
    assert outcome.providers["mediux"]["state"] == "failed"
    assert outcome.providers["mediux"]["reason"] == "Mediux answered HTTP 503"


async def test_a_name_already_taken_is_dropped(tmp_path: Path, tmdb_downloads: list[str]) -> None:
    (tmp_path / "run").mkdir()
    twin = FakeSource("fanart", [_fanart("7"), _fanart("7")])
    outcome = await _fetch(tmp_path, [twin])
    assert outcome.providers["fanart"]["found"] == 1


def test_the_ledger_rows_say_where_each_candidate_came_from() -> None:
    records = {
        "aaa.jpg": CandidateScore(image_path=Path("aaa.jpg"), orig_filename="aaa.jpg"),
        "fanart-7.jpg": CandidateScore(
            image_path=Path("fanart-7.jpg"), orig_filename="fanart-7.jpg"
        ),
    }
    candidate_map = {"aaa.jpg": _tmdb("aaa.jpg"), "fanart-7.jpg": _fanart("7")}
    payload = runner.build_run_payload(
        movie=SubjectRef(id=1, title="M", tmdb_id=1),
        started_at="2026-12-19T00:00:00+00:00",
        status="completed",
        timings={},
        records=records,
        total_duration=0.0,
        candidate_map=candidate_map,
        providers={"tmdb": {"state": "asked"}},
    )
    rows = {r["orig_filename"]: r for r in payload["diagnostic_ledger"]["candidates"]}
    assert rows["aaa.jpg"]["provider"] == "tmdb"
    assert rows["aaa.jpg"]["provider_ref"] == "/aaa.jpg"
    assert rows["fanart-7.jpg"]["provider"] == "fanart"
    assert rows["fanart-7.jpg"]["provider_ref"] == "7"
    assert payload["providers"] == {"tmdb": {"state": "asked"}}
    # Without the map the rows are what they were before poster sources.
    plain = runner.build_run_payload(
        movie=SubjectRef(id=1, title="M", tmdb_id=1),
        started_at="2026-12-19T00:00:00+00:00",
        status="completed",
        timings={},
        records=records,
        total_duration=0.0,
    )
    assert "provider" not in plain["diagnostic_ledger"]["candidates"][0]
    assert "providers" not in plain


@pytest.mark.parametrize("keep", [False, True])
def test_the_full_trace_is_kept_only_when_the_caller_asks(keep: bool) -> None:
    """Run diagnostics arrive from the job (the Settings page's switch); the trace changes
    no decision, only what the record keeps."""
    trace = {"detected_boxes": [], "profile": {"id": "title_only", "name": "Title only"}}
    record = CandidateScore(image_path=Path("a.jpg"), orig_filename="a.jpg")
    _attach_ocr_diagnostics(record, _ocr_result(accepted=True, diagnostics=trace), keep_trace=keep)
    assert record.ocr_trace == (trace if keep else None)
    assert record.ocr_text_profile == {"id": "title_only", "name": "Title only"}


def test_the_trace_no_longer_follows_the_debug_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from marquee.config import settings

    monkeypatch.setattr(settings, "DEBUG", True)
    record = CandidateScore(image_path=Path("a.jpg"), orig_filename="a.jpg")
    _attach_ocr_diagnostics(record, _ocr_result(accepted=True, diagnostics={"x": 1}))
    assert record.ocr_trace is None
