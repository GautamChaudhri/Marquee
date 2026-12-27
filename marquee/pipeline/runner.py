"""Pipeline execution core — the stages, decoupled from any HTTP route.

This module owns the actual poster-selection work. It is import-light (no
FastAPI or database session) so contained runners and focused tests can drive
the same stage implementation.

Two changes vs the original inline version:

  - Every stage boundary fires an optional ``progress`` callback (start/end,
    plus per-poster ticks inside the long OCR stage), so adapters can publish
    live progress.
  - The expensive ``FeatureExtractor`` is injected, not constructed per run —
    callers control its lifetime and can reuse loaded model sessions.

Stage order (cheapest signal first):

  FETCH (metadata gate pre-download) -> SHA-256 -> GATE:resolution (safety net)
        -> STYLE FEATURES (batched CLIP: knn_sim, aesthetic, metadata scalars)
        -> OCR (text gate + title/residual geometry, every poster still standing)
        -> GATE:style (aesthetic floor + rescue, off-style floor)
        -> pHash -> DETAIL FEATURES (face, colorfulness, sharpness, residual)
        -> GATE:fan-junk -> RANK -> OUTPUT

With GATE_STYLE_AFTER_TEXT off the style gate comes before OCR, which then reads its
survivors only. What is ranked is the same.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import math
import re
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np

from marquee.cancellation import JobCancelledError
from marquee.config import settings
from marquee.config.pipeline import pipeline_settings
from marquee.fs.download_guard import ensure_image_response
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.sources.base import (
    STATE_FAILED,
    STATE_SKIPPED,
    PosterSource,
    ProviderReport,
    SourceSkippedError,
)
from marquee.integrations.sources.candidate import (
    PROVIDER_TMDB,
    PosterCandidate,
    ledger_fields,
)
from marquee.integrations.sources.renditions import working_copy
from marquee.integrations.tmdb.client import TMDBClient
from marquee.logging import PlainMessageError, with_detail
from marquee.ml.hardware import active_backend
from marquee.pipeline.deduper import DedupRemoval, PosterDeduper
from marquee.pipeline.features import FeatureExtractor, file_sha256, load_cached_embedding
from marquee.pipeline.gate import PosterGate
from marquee.pipeline.ocr_filter import OcrPool, PosterTextFilter
from marquee.pipeline.output import OutputResult, place_gated, place_ranked
from marquee.pipeline.resort import RESORT_RECORD, build_record, write_record
from marquee.pipeline.scorer import (
    PosterScorer,
    ResidualCompatibilityError,
    ResidualRuntimeContext,
    WeightedScorer,
    select_scorer,
)
from marquee.pipeline.stacker import assign_stacks
from marquee.pipeline.text_profiles import OcrGateContext
from marquee.pipeline.title_aliases import kept_aliases
from marquee.pipeline.types import (
    BoundingBox,
    CandidateScore,
    FeatureVector,
    OCRCandidateResult,
    OCRTextBox,
    SubjectRef,
)

logger = logging.getLogger(__name__)

_RUNS_WORK_DATA = settings.runs_dir
_EXPERIMENTS_DATA = _RUNS_WORK_DATA
_DOWNLOAD_SEMAPHORE = asyncio.Semaphore(5)
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
_GENERATED_DIR_NAMES = {
    # Current flat reject/output structure
    "1-sha256-rejected",
    "2-ocr-rejected",
    "3-phash-rejected",
    "gated",
    "ranked",
    "errored",
    # Legacy names (cleanup of prior runs with old stage ordering)
    "2-phash-rejected",
    "3-ocr-rejected",
    # Older legacy nested names
    "sha256",
    "phash",
    "ocr",
    "sha256_rejected",
    "phash_rejected",
    "ocr_rejected",
    "ranked_lower",
    "clip",
    "clip_rejected",
}


# ---------------------------------------------------------------------------
# Progress events (consumed by runner adapters)
# ---------------------------------------------------------------------------


@dataclass
class ProgressEvent:
    """A single progress beat emitted at a pipeline stage boundary.

    Optional movie identity fields let adapters attach a human-readable subject
    without coupling the stage engine to a particular transport.
    """

    stage: str
    state: str  # "start" | "progress" | "end"
    done: int | None = None
    total: int | None = None
    survivors: int | None = None
    elapsed_s: float | None = None
    movie_id: int | None = None
    title: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "stage": self.stage,
            "state": self.state,
            "done": self.done,
            "total": self.total,
            "survivors": self.survivors,
            "elapsed_s": self.elapsed_s,
            "movie_id": self.movie_id,
            "title": self.title,
        }


ProgressCallback = Callable[[ProgressEvent], None]
ShouldCancel = Callable[[], bool]


def _emit(progress: ProgressCallback | None, event: ProgressEvent) -> None:
    if progress is not None:
        progress(event)


# ---------------------------------------------------------------------------
# Filesystem + logging helpers
# ---------------------------------------------------------------------------


def _sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _candidate_filename(candidate: PosterCandidate) -> str:
    return candidate.file_path.lstrip("/").split("/")[-1]


def _clear_generated_outputs(out_dir: Path) -> None:
    """Remove stale stage artifacts while retaining flat w500 downloads."""
    for child in out_dir.iterdir():
        if child.is_dir() and child.name in _GENERATED_DIR_NAMES:
            shutil.rmtree(child)
        elif child.is_file() and child.name in {"pipeline.log", "pipeline_run.json"}:
            child.unlink()


def _add_run_file_handler(log_path: Path) -> logging.FileHandler:
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )
    logging.getLogger("marquee").addHandler(handler)
    return handler


def _remove_run_file_handler(handler: logging.FileHandler) -> None:
    logging.getLogger("marquee").removeHandler(handler)
    handler.close()


def _root_images(out_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in out_dir.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_EXTENSIONS
    )


def _copy_with_reason(path: Path, destination: Path, reason: str) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    safe_reason = re.sub(r"[^a-z0-9_]+", "_", reason.lower()).strip("_")
    output = destination / f"{safe_reason}__{path.name}"
    shutil.copy2(path, output)
    return output


def _ocr_bbox_to_list(bbox: BoundingBox | None) -> list | None:
    """A title bbox (4 corner points) as JSON-native [[x, y], ...]."""
    if bbox is None:
        return None
    return [[float(x), float(y)] for x, y in bbox]


def _ocr_box_to_dict(box: OCRTextBox) -> dict:
    """An OCR text box as a JSON-native dict for the per-run archive."""
    return {
        "text": box.text,
        "confidence": float(box.confidence),
        "bbox": _ocr_bbox_to_list(box.bbox),
        "area": float(box.area),
        "geometry_valid": bool(box.geometry_valid),
    }


def _ocr_display_regions(diagnostics: dict | None) -> list[dict] | None:
    """Keep the user-facing subset of an OCR trace for rejected candidates.

    The complete trace is useful for DEBUG label capture but too large for
    normal archives.  The inspector only needs literal detected text, its
    confidence, and the gate's classification of each region.
    """
    if not isinstance(diagnostics, dict):
        return None
    raw_boxes = diagnostics.get("detected_boxes")
    if not isinstance(raw_boxes, list):
        return []

    regions: list[dict] = []
    for raw_box in raw_boxes:
        if not isinstance(raw_box, dict):
            continue
        text = raw_box.get("text")
        if not isinstance(text, str) or not text:
            continue
        confidence = raw_box.get("confidence")
        regions.append(
            {
                "text": text,
                "confidence": float(confidence)
                if isinstance(confidence, int | float) and not isinstance(confidence, bool)
                else None,
                "category": raw_box.get("category")
                if isinstance(raw_box.get("category"), str)
                else None,
                "semantic_source": raw_box.get("semantic_source")
                if isinstance(raw_box.get("semantic_source"), str)
                else None,
                "semantic_span_text": raw_box.get("semantic_span_text")
                if isinstance(raw_box.get("semantic_span_text"), str)
                else None,
                "is_title": bool(raw_box.get("is_title")),
                "is_title_fragment": bool(raw_box.get("is_title_fragment")),
                "is_significant": bool(raw_box.get("is_significant")),
                "counts_toward_rejection": raw_box.get("counts_toward_rejection")
                if isinstance(raw_box.get("counts_toward_rejection"), bool)
                else None,
            }
        )
        if _reports_added_text_rules(diagnostics):
            regions[-1]["pass"] = (
                raw_box.get("pass") if isinstance(raw_box.get("pass"), str) else None
            )
            regions[-1]["is_title_piece"] = bool(raw_box.get("is_title_piece"))
        if "second_read_rule" in diagnostics:
            regions[-1]["is_second_read"] = bool(raw_box.get("is_second_read"))
        # Only when the movie had additional allowed text, so other archives are unchanged.
        if "is_allowed_extra" in raw_box:
            regions[-1]["is_allowed_extra"] = bool(raw_box.get("is_allowed_extra"))
    return regions


def _reports_added_text_rules(diagnostics: dict | None) -> bool:
    """Whether the text gate ran with the smaller-copy retry, the title-piece rule, or the
    second-read rule on.

    Their trace blocks appear only when a switch is on. Then the archive keeps every
    candidate's regions, accepted ones too, with the pass that read each region and
    whether it counted as a piece of the title, so a later reader can tell why a poster
    passed; with the second-read rule on each region also says whether the rule set it
    aside. With every switch off the archive is what it was before the three rules.
    """
    return isinstance(diagnostics, dict) and (
        "small_copy_retry" in diagnostics
        or "title_piece_rule" in diagnostics
        or "second_read_rule" in diagnostics
    )


def _attach_ocr_diagnostics(
    record: CandidateScore, result: OCRCandidateResult, *, keep_trace: bool = False
) -> None:
    """Persist what OCR actually read onto the record so the diagnostics live in
    the immutable per-run archive instead of only the volatile pipeline.log.

    Used by the ``run_sync_stages`` engine so the OCR diagnostics live in the
    immutable per-run archive, not only the volatile pipeline.log.

    The full structured trace (``result.diagnostics``) is only persisted with
    ``keep_trace`` (the Settings page's run diagnostics, which the caller passes in) — it is
    several KB per poster and only the OCR-label tooling consumes it, so archives stay lean.
    """
    record.ocr_detected_text = result.detected_text
    record.ocr_title_bbox = _ocr_bbox_to_list(result.title_bbox)
    record.ocr_residual_boxes = [_ocr_box_to_dict(box) for box in result.residual_boxes]
    record.ocr_display_regions = (
        _ocr_display_regions(result.diagnostics)
        if not result.accepted or _reports_added_text_rules(result.diagnostics)
        else None
    )
    profile = result.diagnostics.get("profile") if isinstance(result.diagnostics, dict) else None
    record.ocr_text_profile = (
        {
            key: value
            for key, value in profile.items()
            if key in {"id", "name"} and isinstance(value, str)
        }
        if isinstance(profile, dict)
        else None
    )
    record.ocr_trace = result.diagnostics if keep_trace else None


def _stage_done(
    name: str,
    started: float,
    timings: dict[str, float],
    *,
    survivors: int,
    progress: ProgressCallback | None = None,
) -> None:
    elapsed = time.perf_counter() - started
    timings[name] = round(elapsed, 3)
    logger.info("STAGE END | %s | survivors=%d | elapsed=%.3fs", name, survivors, elapsed)
    _emit(
        progress,
        ProgressEvent(
            stage=name,
            state="end",
            survivors=survivors,
            elapsed_s=round(elapsed, 3),
        ),
    )


def _stage_start(
    name: str,
    *,
    total: int | None = None,
    progress: ProgressCallback | None = None,
) -> float:
    if total is None:
        logger.info("STAGE START | %s", name)
    else:
        logger.info("STAGE START | %s | input=%d", name, total)
    _emit(progress, ProgressEvent(stage=name, state="start", total=total))
    return time.perf_counter()


def _log_detail_features(
    feature_extractor: FeatureExtractor,
    record: CandidateScore,
) -> None:
    """Per-candidate decision trace: every measured value, every typicality."""
    features = record.features
    raw = {
        name: (round(value, 6) if value is not None else None)
        for name, value in features.raw_values().items()
    }
    logger.info(
        "FEATURES | file=%s | raw=%s",
        record.orig_filename,
        json.dumps(raw, sort_keys=True),
    )
    if features.extended:
        logger.info(
            "FEATURES EXTENDED | file=%s | %s",
            record.orig_filename,
            json.dumps(
                {k: round(v, 6) for k, v in features.extended.items()},
                sort_keys=True,
            ),
        )
    calibration = getattr(feature_extractor, "_calibration", None)
    if features.typicality_detail and calibration is not None:
        entries = []
        for name in sorted(features.typicality_detail):
            value = features.aesthetic if name == "aesthetic" else features.extended.get(name)
            band = calibration.band(name)
            band_text = (
                f"[p10={band.p10:.3f} med={band.median:.3f} p90={band.p90:.3f}]" if band else "[?]"
            )
            entries.append(
                f"{name}={value:.4f}->{features.typicality_detail[name]:.3f} {band_text}"
            )
        logger.info(
            "TYPICALITY | file=%s | mean=%s | %s",
            record.orig_filename,
            (
                f"{features.taste_typicality:.4f}"
                if features.taste_typicality is not None
                else "n/a"
            ),
            " | ".join(entries),
        )


def _log_dedup_removal(removal: DedupRemoval) -> None:
    logger.info(
        "DEDUP REMOVE | file=%s | reason=%s | kept=%s | removed_hash=%s | "
        "kept_hash=%s | distance=%s",
        removal.removed.name,
        removal.reason,
        removal.kept.name if removal.kept else None,
        removal.removed_hash,
        removal.kept_hash,
        removal.distance,
    )


# How the archived review survivors were ordered. Onboarding depends on the
# neutral one: it presents candidates for an unbiased pick, so a ranked order
# would be leading the witness.
NEUTRAL_REVIEW_ORDER = "source_family_round_robin_sha256_v1"
SCORED_REVIEW_ORDER = "scored_rank_v1"

# Upper bound on rejected-candidate images archived per run for the review UI's
# per-stage tabs. These are evidence only — never objectively eligible — so the
# cap is about artifact volume, not correctness.
MAX_REVIEW_EVIDENCE = 120


def build_review_evidence(records: dict[str, CandidateScore]) -> list[dict[str, object]]:
    """The rejected candidates whose image the review UI can still show.

    Deliberately *not* part of ``review.survivors``: these failed an objective
    gate, so they carry ``objective_eligible: False`` and are archived under a
    separate key. A candidate only qualifies if its image is actually on disk,
    which excludes the resolution gate — that one rejects on TMDB metadata
    before anything is downloaded.
    """
    evidence: list[dict[str, object]] = []
    for name in sorted(records):
        if len(evidence) >= MAX_REVIEW_EVIDENCE:
            break
        record = records[name]
        if record.rank is not None:
            continue
        if not record.image_path.is_file():
            continue
        evidence.append(
            {
                "reference": record.orig_filename,
                "position": len(evidence),
                "objective_eligible": False,
                "original_download": bool(record.original_download),
            }
        )
    return evidence


def build_run_payload(
    *,
    movie: SubjectRef,
    started_at: str,
    status: str,
    timings: dict[str, float],
    records: dict[str, CandidateScore],
    total_duration: float,
    run_id: str | None = None,
    error: str | None = None,
    media_type: str = "movie",
    subject: dict[str, object] | None = None,
    review_survivors: list[CandidateScore] | None = None,
    review_order_algorithm: str = NEUTRAL_REVIEW_ORDER,
    candidate_map: dict[str, PosterCandidate] | None = None,
    providers: dict[str, dict[str, object]] | None = None,
) -> dict[str, object]:
    """The full ``pipeline_run.json`` payload (also archived per run_id).

    ``media_type``/``subject`` are additive TV fields — movie
    callers keep the default, so the payload shape only gains the new
    ``media_type: "movie"`` key.

    ``review_survivors`` is the set every reviewable candidate image is registered
    from, so it is populated on every run regardless of scoring mode.
    ``review_order_algorithm`` names the order they arrived in, because a consumer
    that trusts a neutral ordering must be able to tell a ranked one apart.

    With ``candidate_map``, each ledger row also says where its candidate came from
    (``provider``, ``provider_ref``, ``provider_meta``); ``providers`` is each source's
    part in the run (asked or skipped and why, found, downloaded, errors).
    """
    from marquee.ml.taste_store import compute_taste_profile_hash  # noqa: PLC0415

    diagnostics = [
        records[name].to_dict()
        if candidate_map is None
        else {**records[name].to_dict(), **ledger_fields(candidate_map.get(name))}
        for name in sorted(records)
    ]
    survivors = review_survivors or []
    ordered_survivors: list[dict[str, object]] = []
    for position, record in enumerate(survivors):
        if (
            record.gate_decision != "passed"
            or record.rejection_reason is not None
            or record.features is None
        ):
            raise ValueError("review survivors must pass every objective gate")
        reference = record.orig_filename
        opaque_id = hashlib.sha256(
            f"jmc7b-review-v1{chr(0)}{run_id or ''}{chr(0)}{reference}".encode()
        ).hexdigest()
        ordered_survivors.append(
            {
                "candidate_id": opaque_id,
                "reference": reference,
                "position": position,
                "objective_eligible": True,
            }
        )

    payload: dict[str, object] = {
        "run_id": run_id,
        "movie_id": movie.id,
        "title": movie.title,
        "tmdb_id": movie.tmdb_id,
        "started_at": started_at,
        "completed_at": datetime.now(UTC).isoformat(),
        "status": status,
        "error": error,
        "model_name": pipeline_settings.AI_MODEL,
        "taste_profile_hash": compute_taste_profile_hash(),  # For reproducibility
        # The processor it ran on; an archive without ``backend`` was made on an NVIDIA GPU.
        "config": {**pipeline_settings.snapshot(), "backend": active_backend().name},
        "stage_timings_seconds": timings,
        "total_duration_seconds": round(total_duration, 3),
        "diagnostic_ledger": {
            "version": 1,
            "candidates": diagnostics,
        },
        "review": {
            "version": 1,
            "order_algorithm": review_order_algorithm,
            "survivors": ordered_survivors,
            "eligible_count": len(ordered_survivors),
            "archived_count": 0,
            "truncated_count": 0,
        },
        "review_evidence": {
            "version": 1,
            "candidates": build_review_evidence(records),
            "archived_count": 0,
            "truncated_count": 0,
        },
        "media_type": media_type,
    }
    if providers is not None:
        payload["providers"] = providers
    if subject is not None:
        payload["subject"] = subject
    return payload


def _json_default(obj: object) -> object:
    """Coerce the numpy scalars/arrays the ML feature extras emit (calibration
    typicality, zero-shot axes, etc.) into JSON-native values so every run
    archives instead of silently failing to serialize. Keeps numeric fidelity
    (float/int, not str) because the archive is replayed for rescoring."""
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, np.ndarray):
        return _strip_nonfinite(obj.tolist())
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _strip_nonfinite(obj: object) -> object:
    """Replace NaN/±Infinity with None throughout a JSON-bound structure.

    Archives are echoed back through Starlette responses, which render with
    ``allow_nan=False`` — a single NaN feature (e.g. title geometry with no
    title box) would 500 every endpoint that replays the archive.
    """
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {key: _strip_nonfinite(value) for key, value in obj.items()}
    if isinstance(obj, list | tuple):
        return [_strip_nonfinite(item) for item in obj]
    return obj


def write_run_json(path: Path, payload: dict[str, object]) -> None:
    path.write_text(
        json.dumps(_strip_nonfinite(payload), indent=2, default=_json_default),
        encoding="utf-8",
    )


async def _download_poster(
    poster: PosterCandidate,
    destination: Path,
    client: httpx.AsyncClient,
) -> tuple[str, Exception | None]:
    if destination.exists():
        return "skipped", None
    try:
        async with _DOWNLOAD_SEMAPHORE:
            response = await client.get(poster.url(size=pipeline_settings.TMDB_POSTER_SIZE))
            response.raise_for_status()
            ensure_image_response(response)
            destination.write_bytes(response.content)
        return "downloaded", None
    except Exception as exc:
        return "error", exc


async def _download_from_source(
    source: PosterSource,
    poster: PosterCandidate,
    destination: Path,
    source_cache: Path | None,
) -> tuple[str, Exception | None]:
    """Fetch a fanart.tv or Mediux poster and write the 500 px working copy the engine reads.

    What the source sent is kept in ``source_cache`` under the run's file name, so the large
    copy and the ranked output need no second download; the working copy is the same bytes
    on every run from the same fetched bytes.
    """
    if destination.exists():
        return "skipped", None
    try:
        async with _DOWNLOAD_SEMAPHORE:
            response = await source.download(poster)
        ensure_image_response(response)
        data = response.content
        if source_cache is not None:
            source_cache.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread((source_cache / destination.name).write_bytes, data)
        copy = await asyncio.to_thread(working_copy, data)
        destination.write_bytes(copy)
        return "downloaded", None
    except Exception as exc:
        return "error", exc


# ---------------------------------------------------------------------------
# Fetch (async edge)
# ---------------------------------------------------------------------------


class NoPostersError(PlainMessageError, RuntimeError):
    """None of a run's posters could be downloaded."""


@dataclass
class FetchOutcome:
    candidate_map: dict[str, PosterCandidate]
    records: dict[str, CandidateScore]
    resolution_by_name: dict[str, tuple[int, int]]
    all_files: list[Path]
    primary_name: str | None
    counts: dict[str, int]
    providers: dict[str, dict[str, object]] = field(default_factory=dict)


async def fetch_candidates(
    tmdb: TMDBClient,
    movie: SubjectRef,
    *,
    media_type: str = "movie",
    season_number: int | None = None,
) -> tuple[list[PosterCandidate], str | None]:
    """Fetch TMDB poster metadata for one subject — no downloads.

    ``media_type`` picks the TMDB namespace. A series id sent to ``/movie`` is
    not merely a 404: ids are allocated per namespace, so a series id that also
    exists as a movie id returns that unrelated movie's posters.

    Returns ``(candidates, primary_name)``.  The caller is responsible for
    applying metadata gates and downloading the survivors.
    """
    if media_type == "season":
        if season_number is None:
            raise ValueError("a season poster run requires the season number")
        candidates = await tmdb.get_season_images(movie.tmdb_id, season_number)
    elif media_type == "series":
        candidates = await tmdb.get_tv_images(movie.tmdb_id)
    elif media_type == "movie":
        candidates = await tmdb.get_movie_images(movie.tmdb_id)
    else:
        raise ValueError(f"unsupported poster media type: {media_type!r}")

    try:
        if media_type == "season":
            primary_name = await tmdb.get_season_primary_poster(movie.tmdb_id, season_number)
        elif media_type == "series":
            primary_name = await tmdb.get_tv_primary_poster(movie.tmdb_id)
        else:
            primary_name = await tmdb.get_movie_primary_poster(movie.tmdb_id)
    except Exception as exc:
        primary_name = None
        logger.warning(
            "FETCH | primary poster lookup failed (%s) — official_family disabled this run",
            exc,
        )
    logger.info("FETCH | media_type=%s primary_poster=%s", media_type, primary_name)
    return candidates, primary_name


async def fetch_optional_sources(
    sources: Sequence[PosterSource],
    movie: SubjectRef,
    *,
    taken: set[str],
) -> tuple[list[tuple[PosterSource, PosterCandidate]], dict[str, ProviderReport]]:
    """Ask each optional source for the movie's posters, no downloads.

    A source that cannot be asked (off, no key) or fails (an error, a bad answer, a limit)
    is left out of this run: its report says why, and the run goes on with the rest. A
    candidate whose file name is already ``taken`` is dropped.
    """
    found: list[tuple[PosterSource, PosterCandidate]] = []
    reports: dict[str, ProviderReport] = {}
    for source in sources:
        report = ProviderReport()
        reports[source.name] = report
        if movie.tmdb_id is None:
            report.state, report.reason = STATE_SKIPPED, "No TMDB ID"
            continue
        try:
            posters = await source.list_posters(movie.tmdb_id)
        except SourceSkippedError as exc:
            report.state, report.reason = STATE_SKIPPED, str(exc)
            logger.info("FETCH | %s skipped: %s", source.name, exc)
            continue
        except Exception as exc:  # noqa: BLE001 - an optional source never fails the run
            report.state, report.reason = STATE_FAILED, (str(exc) or type(exc).__name__)[:200]
            logger.warning("FETCH | %s left out of this run: %s", source.name, exc)
            continue
        for poster in posters:
            name = _candidate_filename(poster)
            if name in taken:
                continue
            taken.add(name)
            found.append((source, poster))
            report.found += 1
        logger.info("FETCH | %s: %d poster(s)", source.name, report.found)
    return found, reports


async def fetch_and_download(
    *,
    tmdb: TMDBClient,
    movie: SubjectRef,
    originals_dir: Path,
    timings: dict[str, float],
    progress: ProgressCallback | None = None,
    media_type: str = "movie",
    season_number: int | None = None,
    sources: Sequence[PosterSource] = (),
    source_cache: Path | None = None,
    proxy: ProxySettings | None = None,
) -> FetchOutcome:
    """Stage 1: fetch candidate metadata, gate by resolution (no download),
    then download every survivor at the configured size.

    TMDB is required: its failure fails the run, as it always has. Each optional source in
    ``sources`` adds its posters to the same pool; from here on the engine does not know
    where a poster came from. Their fetched files are kept in ``source_cache``. ``proxy`` is
    the outbound proxy the downloads go through, or None.
    """
    stage_started = _stage_start("fetch", progress=progress)
    candidates, primary_name = await fetch_candidates(
        tmdb, movie, media_type=media_type, season_number=season_number
    )
    tmdb_report = ProviderReport(found=len(candidates))
    taken = {_candidate_filename(candidate) for candidate in candidates}
    extra, reports = (
        await fetch_optional_sources(sources, movie, taken=taken)
        if media_type == "movie" and sources
        else ([], {})
    )
    source_of: dict[str, PosterSource] = {}
    for source, poster in extra:
        candidates.append(poster)
        source_of[_candidate_filename(poster)] = source
    reports = {PROVIDER_TMDB: tmdb_report, **reports}

    # Build candidate_map, records, and resolution_by_name for ALL
    # candidates (gated candidates stay in the map so downstream stages
    # and run archives see the full candidate set).
    candidate_map: dict[str, PosterCandidate] = {}
    records: dict[str, CandidateScore] = {}
    for candidate in candidates:
        filename = _candidate_filename(candidate)
        candidate_map[filename] = candidate
        records[filename] = CandidateScore(
            image_path=originals_dir / filename,
            orig_filename=filename,
            stage_reached="fetch",
        )
    resolution_by_name = {
        filename: (candidate.width, candidate.height)
        for filename, candidate in candidate_map.items()
    }

    # ── Metadata gates (resolution floor + future metadata-only gates) ───
    # Run BEFORE any download so bandwidth/disk-rejected posters are never
    # fetched from the CDN.
    gate = PosterGate()
    downloadable: list[PosterCandidate] = []
    metadata_gated = 0
    for candidate in candidates:
        decision = gate.evaluate_metadata(original_width=candidate.width)
        if decision.passed:
            downloadable.append(candidate)
        else:
            filename = _candidate_filename(candidate)
            records[filename].rejection_reason = "resolution_floor"
            records[filename].gate_decision = "gated"
            metadata_gated += 1
    if metadata_gated:
        logger.info(
            "FETCH | metadata_gated=%d (of %d total candidates)",
            metadata_gated,
            len(candidates),
        )

    downloaded = skipped = download_errors = 0
    async with httpx.AsyncClient(timeout=60.0, transport=http_proxy.transport(proxy)) as client:
        results = await asyncio.gather(
            *[
                _download_poster(
                    candidate,
                    originals_dir / _candidate_filename(candidate),
                    client,
                )
                if _candidate_filename(candidate) not in source_of
                else _download_from_source(
                    source_of[_candidate_filename(candidate)],
                    candidate,
                    originals_dir / _candidate_filename(candidate),
                    source_cache,
                )
                for candidate in downloadable
            ]
        )
    for candidate, (status, error) in zip(downloadable, results, strict=True):
        filename = _candidate_filename(candidate)
        report = reports.get(candidate.provider, tmdb_report)
        if status == "downloaded":
            downloaded += 1
            report.downloaded += 1
        elif status == "skipped":
            skipped += 1
            report.downloaded += 1
        else:
            download_errors += 1
            report.note_error(f"{filename}: {error}")
            records[filename].rejection_reason = f"download_error: {error}"
            logger.error("FETCH ERROR | file=%s | error=%s", filename, error and with_detail(error))

    cached_root_files = {path.name: path for path in _root_images(originals_dir)}
    all_files = sorted(
        cached_root_files[filename] for filename in candidate_map if filename in cached_root_files
    )
    if not all_files:
        raise NoPostersError("No poster could be downloaded")
    _stage_done("fetch", stage_started, timings, survivors=len(all_files), progress=progress)

    return FetchOutcome(
        candidate_map=candidate_map,
        records=records,
        resolution_by_name=resolution_by_name,
        all_files=all_files,
        primary_name=primary_name,
        counts={
            "posters_found": len(candidates),
            "downloaded": downloaded,
            "skipped": skipped,
            "errors": download_errors,
            "metadata_gated": metadata_gated,
        },
        providers={name: report.to_dict() for name, report in reports.items()},
    )


# ---------------------------------------------------------------------------
# Synchronous CPU/GPU stages
# ---------------------------------------------------------------------------


@dataclass
class SyncOutcome:
    """Everything the CPU/GPU-bound stages produce, handed back to the async edge."""

    status: str = "completed"
    ranked: list[CandidateScore] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


def _neutral_candidate_order(
    records: list[CandidateScore],
    *,
    movie_title: str,
    candidate_map: dict[str, PosterCandidate],
) -> list[CandidateScore]:
    """Stable, source-diverse ordering with no quality or taste score."""
    groups: dict[str, list[CandidateScore]] = {}
    for record in records:
        candidate = candidate_map[record.orig_filename]
        source_family = candidate.language or "language-neutral"
        groups.setdefault(source_family, []).append(record)
    for source_family, members in groups.items():
        members.sort(
            key=lambda record: hashlib.sha256(
                f"{movie_title}\0{source_family}\0{record.orig_filename}".encode()
            ).digest()
        )
    ordered: list[CandidateScore] = []
    families = sorted(groups)
    while any(groups.values()):
        for family in families:
            if groups[family]:
                ordered.append(groups[family].pop(0))
    for rank, record in enumerate(ordered, start=1):
        record.rank = rank
        record.final_score = None
        record.contributions = {}
    return ordered


def _stack_signal_value(
    record: CandidateScore,
    image_path: Path,
    dino_vector,
    *,
    embedding_loader: Callable[[str], np.ndarray | None] | None = None,
):
    """The per-poster similarity value the stacker groups on (STACK_SIGNAL).

    dino → the DINOv2 vector retained from detail features (CLIP cache as a
    fallback when DINO is off); clip → the cached CLIP embedding; phash → a
    perceptual hash. Returns None when the signal can't be computed, so the
    stacker leaves that poster as its own singleton.
    """
    signal = pipeline_settings.STACK_SIGNAL
    load_embedding = embedding_loader or (
        lambda _name: load_cached_embedding(file_sha256(image_path))
    )
    if signal == "phash":
        import imagehash  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415

        try:
            with Image.open(image_path) as img:
                return imagehash.phash(img)
        except Exception:  # noqa: BLE001 — missing hash → singleton stack
            logger.warning("STACK | pHash failed for %s — singleton", image_path.name)
            return None
    if signal == "clip":
        return load_embedding(record.orig_filename)
    # dino (default): use the retained vector, fall back to the CLIP cache
    # when DINO produced nothing for this poster (model off / per-item error).
    if dino_vector is not None:
        return dino_vector
    return load_embedding(record.orig_filename)


def run_sync_stages(
    *,
    movie_title: str,
    ocr_title: str | None = None,
    out_dir: Path,
    records: dict[str, CandidateScore],
    candidate_map: dict[str, PosterCandidate],
    all_files: list[Path],
    resolution_by_name: dict[str, tuple[int, int]],
    timings: dict[str, float],
    feature_extractor: FeatureExtractor,
    primary_name: str | None = None,
    progress: ProgressCallback | None = None,
    should_cancel: ShouldCancel | None = None,
    ocr_gate: OcrGateContext | None = None,
    ocr_pool: OcrPool | None = None,
    residual_path: Path | None = None,
    residual_context: ResidualRuntimeContext | None = None,
    personalization_mode: str = "personalized",
    score_text_rejected: bool = True,
    keep_ocr_trace: bool = False,
) -> SyncOutcome:
    """All CPU/GPU-bound stages, run off the event loop via asyncio.to_thread.

    ``keep_ocr_trace`` keeps each candidate's full text-reading trace in the record; it
    changes no decision.

    The run also writes the record a re-sort reads (``resort.json.gz``, see
    :mod:`marquee.pipeline.resort`). With ``score_text_rejected`` (a run of the product
    loop) the posters the text gate left out are measured and kept in it too; a masked run
    passes False and keeps only the readings.
    """

    def check_cancelled() -> None:
        if should_cancel is not None and should_cancel():
            raise JobCancelledError("Canceled")

    outcome = SyncOutcome()
    gate = PosterGate()
    gated: list[CandidateScore] = []
    errored_dir = out_dir / "errored"
    errored_dir.mkdir(exist_ok=True)
    check_cancelled()

    # Stage 2a: exact SHA-256 dedup.
    stage_started = _stage_start("sha256", total=len(all_files), progress=progress)
    sha_rejected_dir = out_dir / "1-sha256-rejected"
    sha_rejected_dir.mkdir()
    sha_result = PosterDeduper(
        sha256_only=True,
        resolution_by_name=resolution_by_name,
    ).deduplicate(all_files)
    check_cancelled()
    for removal in sha_result.removals:
        _log_dedup_removal(removal)
        record = records[removal.removed.name]
        record.stage_reached = "dedup"
        record.rejection_reason = f"dedup_{removal.reason}"
        record.dedup_kept = removal.kept.name if removal.kept else None
        record.image_path = _copy_with_reason(
            removal.removed,
            sha_rejected_dir,
            removal.reason,
        )
    for path in sha_result.survivors:
        records[path.name].image_path = path
        records[path.name].stage_reached = "dedup"
    outcome.counts["sha256_survivors"] = sha_result.final
    _stage_done("sha256", stage_started, timings, survivors=sha_result.final, progress=progress)

    # Gate 1: resolution floor — pure TMDB metadata, before any inference.
    # Metadata gates run pre-download in fetch_and_download,
    # so this loop is a safety net — it should never fire under normal operation.
    stage_started = _stage_start("gate-resolution", total=sha_result.final, progress=progress)
    resolution_survivors: list[Path] = []
    for path in sorted(sha_result.survivors):
        check_cancelled()
        record = records[path.name]
        candidate = candidate_map[path.name]
        decision = gate.evaluate_metadata(original_width=candidate.width)
        if decision.passed:
            resolution_survivors.append(path)
            continue
        record.stage_reached = "gate"
        record.gate_decision = "gated"
        record.gate_reason = decision.reason
        record.rejection_reason = decision.reason
        gated.append(record)
        logger.info(
            "GATE REJECT | file=%s | reason=%s | detail=%s",
            path.name,
            decision.reason,
            decision.detail,
        )
    outcome.counts["resolution_gated"] = len(gated)
    _stage_done(
        "gate-resolution",
        stage_started,
        timings,
        survivors=len(resolution_survivors),
        progress=progress,
    )

    # Stage 4a: style features (batched CLIP). Preflight is the extractor
    # owner's responsibility; systemic failures raise.
    stage_started = _stage_start(
        "style-features", total=len(resolution_survivors), progress=progress
    )
    style_items = [(path, candidate_map[path.name]) for path in resolution_survivors]
    check_cancelled()
    style_results = feature_extractor.extract_style_batch(style_items, primary_name=primary_name)
    styled: list[Path] = []
    for (path, _candidate), result in zip(style_items, style_results, strict=True):
        check_cancelled()
        record = records[path.name]
        record.stage_reached = "features"
        if isinstance(result, Exception):
            record.rejection_reason = f"feature_error: {result}"
            record.image_path = _copy_with_reason(path, errored_dir, "feature_error")
            logger.error("FEATURE ERROR | file=%s | error=%s", path.name, with_detail(result))
            continue
        record.features = result
        styled.append(path)
        logger.info(
            "STYLE FEATURES | file=%s | knn_sim=%.4f | aesthetic=%.4f | axes=%s",
            path.name,
            result.knn_sim,
            result.aesthetic,
            json.dumps(
                {k: round(v, 4) for k, v in result.extended.items()},
                sort_keys=True,
            ),
        )
    _stage_done("style-features", stage_started, timings, survivors=len(styled), progress=progress)

    # Gate 2: style gates (aesthetic floor + rescue, off-style floor). Before the reader
    # they spare it the posters under a floor; after it (GATE_STYLE_AFTER_TEXT) those are
    # read as well, and the gates apply to what the reader accepts.
    style_after_text = pipeline_settings.GATE_STYLE_AFTER_TEXT
    to_read = styled
    if not style_after_text:
        stage_started = _stage_start("gate-style", total=len(styled), progress=progress)
        style_gated = gate_by_style(
            [records[path.name] for path in styled],
            gate,
            personalization_mode=personalization_mode,
            check_cancelled=check_cancelled,
        )
        gated.extend(style_gated)
        outcome.counts["style_gated"] = len(style_gated)
        removed = {record.orig_filename for record in style_gated}
        to_read = [path for path in styled if path.name not in removed]
        _stage_done("gate-style", stage_started, timings, survivors=len(to_read), progress=progress)

    # Stage 3: OCR text gate and geometry emission.
    stage_started = _stage_start("ocr", total=len(to_read), progress=progress)
    ocr_rejected_dir = out_dir / "2-ocr-rejected"
    ocr_rejected_dir.mkdir()

    def _ocr_tick(done: int, total: int) -> None:
        check_cancelled()
        _emit(progress, ProgressEvent(stage="ocr", state="progress", done=done, total=total))

    check_cancelled()
    # Per-movie gate context (director tokens + effective text profile); the
    # direct/test path without one falls back to the global default profile.
    gate_ctx = ocr_gate or OcrGateContext.default()
    text_filter = PosterTextFilter(
        ocr_title or movie_title,
        director=gate_ctx.director,
        studios=gate_ctx.studios,
        tagline=gate_ctx.tagline,
        season_number=gate_ctx.season_number,
        season_title=gate_ctx.season_title,
        profile=gate_ctx.profile,
        extra_allowed=gate_ctx.extra_allowed,
        title_aliases=kept_aliases(
            gate_ctx.tmdb_titles,
            ocr_title or movie_title,
            director=gate_ctx.director,
            studios=gate_ctx.studios,
        ),
    )
    ocr_results = text_filter.filter_batch(
        to_read,
        progress=_ocr_tick,
        pool=ocr_pool,
        # The no-text fallback looks at the posters it always has: those past the style gate.
        fallback_among={
            path
            for path in to_read
            if gate.evaluate_style(
                records[path.name].features, personalization_mode=personalization_mode
            ).passed
        },
    )
    ocr_survivors: list[OCRCandidateResult] = []
    # What a re-sort needs (pipeline/resort.py): each poster's reading, its style-only
    # features (the detail phase fills the same vector in place), and its gate result.
    gate_results: dict[str, OCRCandidateResult] = {}
    style_features: dict[str, FeatureVector] = {}
    for result in ocr_results:
        check_cancelled()
        record = records[result.image_path.name]
        gate_results[record.orig_filename] = result
        if record.features is not None:
            style_features[record.orig_filename] = copy.deepcopy(record.features)
        record.stage_reached = "ocr"
        # Durably capture what OCR actually read — for every candidate that
        # reached this stage, accepted or rejected — so the diagnostics live in
        # the immutable per-run archive instead of only the volatile log.
        _attach_ocr_diagnostics(record, result, keep_trace=keep_ocr_trace)
        logger.info(
            "OCR | file=%s | accepted=%s | reason=%s | text=%r | title_bbox=%s | residual_boxes=%d",
            result.image_path.name,
            result.accepted,
            result.reason,
            result.detected_text,
            result.title_bbox,
            len(result.residual_boxes),
        )
        if not result.accepted:
            reason = result.reason or "ocr_rejected"
            record.rejection_reason = reason
            destination_dir = errored_dir if reason.startswith("ocr_error") else ocr_rejected_dir
            record.image_path = _copy_with_reason(
                result.image_path,
                destination_dir,
                reason.split(":", 1)[0],
            )
            continue
        record.image_path = result.image_path
        ocr_survivors.append(replace(result, image_path=result.image_path))
    outcome.counts["ocr_survivors"] = len(ocr_survivors)
    _stage_done("ocr", stage_started, timings, survivors=len(ocr_survivors), progress=progress)

    if style_after_text:
        # No progress event: a page that lists the stages names this one and the style
        # features alike and joins them only side by side, so what this gate removes shows
        # with the next stage. The log and the timings have it as before.
        stage_started = _stage_start("gate-style", total=len(ocr_survivors))
        style_gated = gate_by_style(
            [records[result.image_path.name] for result in ocr_survivors],
            gate,
            personalization_mode=personalization_mode,
            check_cancelled=check_cancelled,
        )
        gated.extend(style_gated)
        outcome.counts["style_gated"] = len(style_gated)
        removed = {record.orig_filename for record in style_gated}
        ocr_survivors = [r for r in ocr_survivors if r.image_path.name not in removed]
        _stage_done("gate-style", stage_started, timings, survivors=len(ocr_survivors))

    # Stage 2b: perceptual dedup on OCR survivors (skipped when stacks group designs).
    ocr_survivors = dedup_survivors(
        ocr_survivors,
        records,
        out_dir=out_dir,
        resolution_by_name=resolution_by_name,
        primary_name=primary_name,
        personalization_mode=personalization_mode,
        timings=timings,
        progress=progress,
        check_cancelled=check_cancelled,
    )
    outcome.counts["phash_survivors"] = len(ocr_survivors)

    # Stage 4b: detail features + the remaining hard gate.
    stage_started = _stage_start("detail-features", total=len(ocr_survivors), progress=progress)
    diagnostic_scorer = (
        select_scorer(artifact_path=residual_path, context=residual_context)
        if personalization_mode == "personalized"
        else None
    )
    scorer_at_start = diagnostic_scorer.name if diagnostic_scorer is not None else None
    detail_items = [(records[r.image_path.name].features, r) for r in ocr_survivors]
    # The stacker reuses the DINOv2 vectors computed here as its grouping
    # signal — capture them keyed by item index (aligned to ocr_survivors).
    dino_vectors: dict = {}
    check_cancelled()
    detail_results = feature_extractor.complete_batch(detail_items, dino_vectors_out=dino_vectors)

    def _signal(index: int, record: CandidateScore, ocr_result: OCRCandidateResult):
        return _stack_signal_value(
            record,
            ocr_result.image_path,
            dino_vectors.get(index),
            embedding_loader=feature_extractor.load_run_embedding,
        )

    passed, detail_gated, diagnostic_scorer = score_and_gate(
        records,
        list(zip(ocr_survivors, detail_results, strict=True)),
        scorer=diagnostic_scorer,
        gate=gate,
        signal=_signal,
        personalization_mode=personalization_mode,
        errored_dir=errored_dir,
        check_cancelled=check_cancelled,
        log_features=lambda record: _log_detail_features(feature_extractor, record),
    )
    gated.extend(detail_gated)
    outcome.counts["feature_survivors"] = len(passed)
    _stage_done("detail-features", stage_started, timings, survivors=len(passed), progress=progress)

    # The record a re-sort reads (pipeline/resort.py). The survivors' measurements are the
    # ones above, untouched. For a run of the product loop the posters the text gate (or the
    # perceptual dedup) left out are measured too, in a batch of their own so nothing the
    # survivors were measured with changes.
    measured = {
        result.image_path.name: (
            detail_result,
            _signal(index, records[result.image_path.name], result)
            if not isinstance(detail_result, Exception)
            else None,
            result.title_bbox,
        )
        for index, (result, detail_result) in enumerate(
            zip(ocr_survivors, detail_results, strict=True)
        )
    }
    if score_text_rejected and personalization_mode == "personalized":
        stage_started = time.perf_counter()
        left_out = [
            result
            for name, result in gate_results.items()
            if name not in measured and result.reading is not None and name in style_features
        ]
        extra_vectors: dict = {}
        check_cancelled()
        extra_results = feature_extractor.complete_batch(
            [
                (copy.deepcopy(style_features[r.image_path.name]), replace(r, accepted=True))
                for r in left_out
            ],
            dino_vectors_out=extra_vectors,
        )
        for index, (result, detail_result) in enumerate(zip(left_out, extra_results, strict=True)):
            signal = None
            if not isinstance(detail_result, Exception):
                shadow = CandidateScore(
                    image_path=result.image_path,
                    orig_filename=result.image_path.name,
                    features=detail_result,
                )
                signal = _stack_signal_value(
                    shadow,
                    result.image_path,
                    extra_vectors.get(index),
                    embedding_loader=feature_extractor.load_run_embedding,
                )
            measured[result.image_path.name] = (detail_result, signal, result.title_bbox)
        timings["resort-features"] = round(time.perf_counter() - stage_started, 3)
    write_record(
        out_dir / RESORT_RECORD,
        build_record(
            text_filter=text_filter,
            gate_results=gate_results,
            style_features=style_features,
            measured=measured,
            scorer_at_start=scorer_at_start,
            scorer_at_end=diagnostic_scorer.name if diagnostic_scorer is not None else None,
            residual_path=residual_path,
            residual_context=residual_context,
            personalization_mode=personalization_mode,
            primary_name=primary_name,
            scored_text_rejected=score_text_rejected and personalization_mode == "personalized",
            resolution_by_name=resolution_by_name,
        ),
    )

    gated_dir = out_dir / "gated"
    place_gated(gated, gated_dir)
    outcome.counts["gated"] = len(gated)

    if not passed:
        outcome.status = "flagged_manual"
        logger.warning("RUN FLAGGED | all candidates removed before ranking")
        return outcome

    if personalization_mode == "collecting":
        stage_started = _stage_start("neutral-order", total=len(passed), progress=progress)
        outcome.ranked = _neutral_candidate_order(
            passed, movie_title=movie_title, candidate_map=candidate_map
        )
        outcome.counts["ranked"] = len(outcome.ranked)
        _stage_done(
            "neutral-order",
            stage_started,
            timings,
            survivors=len(outcome.ranked),
            progress=progress,
        )
        return outcome

    # Stage 6: within-movie ranking.
    stage_started = _stage_start("rank", total=len(passed), progress=progress)
    assert diagnostic_scorer is not None
    check_cancelled()
    ranked = rank_passed(passed, diagnostic_scorer, check_cancelled=check_cancelled)
    outcome.ranked = ranked
    outcome.counts["ranked"] = len(ranked)
    _stage_done("rank", stage_started, timings, survivors=len(ranked), progress=progress)
    return outcome


def gate_by_style(
    candidates: Sequence[CandidateScore],
    gate: PosterGate,
    *,
    personalization_mode: str,
    check_cancelled: Callable[[], None] = lambda: None,
) -> list[CandidateScore]:
    """Apply the style gate to ``candidates``, which hold their style features, and return
    the ones it removed, marked so. Shared by a run and a re-sort."""
    removed: list[CandidateScore] = []
    for record in candidates:
        check_cancelled()
        decision = gate.evaluate_style(record.features, personalization_mode=personalization_mode)
        if decision.passed:
            continue
        record.stage_reached = "gate"
        record.gate_decision = "gated"
        record.gate_reason = decision.reason
        record.rejection_reason = decision.reason
        removed.append(record)
        logger.info(
            "GATE REJECT | file=%s | reason=%s | detail=%s",
            record.orig_filename,
            decision.reason,
            decision.detail,
        )
    return removed


def dedup_survivors(
    ocr_survivors: list[OCRCandidateResult],
    records: dict[str, CandidateScore],
    *,
    out_dir: Path | None,
    resolution_by_name: dict[str, tuple[int, int]],
    primary_name: str | None,
    personalization_mode: str,
    timings: dict[str, float],
    progress: ProgressCallback | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> list[OCRCandidateResult]:
    """Stage 2b, the perceptual dedup on the text gate's survivors, shared by a run and a
    re-sort. When STACK_ENABLED (and personalized) the stack layer groups same-design
    variants instead, so nothing is removed. ``out_dir`` None (a re-sort) copies nothing
    into the stage folder."""
    if pipeline_settings.STACK_ENABLED and personalization_mode == "personalized":
        return ocr_survivors
    stage_started = _stage_start("phash", total=len(ocr_survivors), progress=progress)
    ocr_survivor_paths = [r.image_path for r in ocr_survivors]
    phash_rejected_dir = out_dir / "3-phash-rejected" if out_dir is not None else None
    if phash_rejected_dir is not None:
        phash_rejected_dir.mkdir()
    dedup_preference = {
        r.image_path.name: (
            1 if r.title_bbox is not None else 0,
            -len(r.residual_boxes),
            1 if r.image_path.name == primary_name else 0,
            (
                records[r.image_path.name].features.knn_sim
                if personalization_mode == "personalized"
                else 0.0
            ),
        )
        for r in ocr_survivors
        if records[r.image_path.name].features is not None
    }
    phash_result = PosterDeduper(
        min_width=0,
        resolution_by_name=resolution_by_name,
        preference_by_name=dedup_preference,
    ).deduplicate(ocr_survivor_paths)
    check_cancelled()
    phash_survivor_names = {path.name for path in phash_result.survivors}
    for removal in phash_result.removals:
        if removal.reason != "phash":
            continue
        _log_dedup_removal(removal)
        record = records[removal.removed.name]
        record.stage_reached = "phash"
        record.rejection_reason = "dedup_phash"
        record.dedup_kept = removal.kept.name if removal.kept else None
        if phash_rejected_dir is not None:
            record.image_path = _copy_with_reason(
                removal.removed,
                phash_rejected_dir,
                "phash",
            )
    survivors = [r for r in ocr_survivors if r.image_path.name in phash_survivor_names]
    _stage_done("phash", stage_started, timings, survivors=len(survivors), progress=progress)
    return survivors


def score_and_gate(
    records: dict[str, CandidateScore],
    items: list[tuple[OCRCandidateResult, FeatureVector | Exception]],
    *,
    scorer: PosterScorer | None,
    gate: PosterGate,
    signal: Callable[[int, CandidateScore, OCRCandidateResult], object],
    personalization_mode: str,
    errored_dir: Path | None,
    check_cancelled: Callable[[], None] = lambda: None,
    log_features: Callable[[CandidateScore], None] | None = None,
) -> tuple[list[CandidateScore], list[CandidateScore], PosterScorer | None]:
    """Stage 4b after the measurements, shared by a run and a re-sort: each survivor's
    detail features (or the error measuring it), its contributions, the final gate, and the
    stack signal of each one that passes. In ``auto`` a residual the features do not fit
    falls back to the weighted scorer here, so the scorer in use is handed back.
    ``errored_dir`` None (a re-sort) copies nothing."""
    passed: list[CandidateScore] = []
    gated: list[CandidateScore] = []
    for index, (ocr_result, detail_result) in enumerate(items):
        check_cancelled()
        filename = ocr_result.image_path.name
        record = records[filename]
        record.stage_reached = "features"
        if isinstance(detail_result, Exception):
            record.rejection_reason = f"feature_error: {detail_result}"
            if errored_dir is not None:
                record.image_path = _copy_with_reason(
                    ocr_result.image_path,
                    errored_dir,
                    "feature_error",
                )
            logger.error("FEATURE ERROR | file=%s | error=%s", filename, with_detail(detail_result))
            continue
        record.features = detail_result
        if scorer is not None:
            try:
                _, record.contributions = scorer.score(record.features)
            except RuntimeError as exc:
                if pipeline_settings.SCORER == "residual":
                    raise ResidualCompatibilityError(
                        f"forced residual cannot score this feature schema: {exc}"
                    ) from exc
                logger.warning("SCORER | weighted (auto: residual dormant: %s)", exc)
                scorer = WeightedScorer()
                _, record.contributions = scorer.score(record.features)
        if log_features is not None:
            log_features(record)

        record.stage_reached = "gate"
        decision = gate.evaluate_detail(record.features)
        record.gate_decision = "passed" if decision.passed else "gated"
        record.gate_reason = decision.reason
        if decision.passed:
            if pipeline_settings.STACK_ENABLED and personalization_mode == "personalized":
                record.embedding = signal(index, record, ocr_result)
            passed.append(record)
            logger.info("GATE PASS | file=%s", record.orig_filename)
        else:
            record.rejection_reason = decision.reason
            gated.append(record)
            logger.info(
                "GATE REJECT | file=%s | reason=%s | detail=%s",
                record.orig_filename,
                decision.reason,
                decision.detail,
            )
    return passed, gated, scorer


def rank_passed(
    passed: list[CandidateScore],
    scorer: PosterScorer,
    *,
    check_cancelled: Callable[[], None] = lambda: None,
) -> list[CandidateScore]:
    """Stage 6, shared by a run and a re-sort: order the survivors of every gate by score
    and, with STACK_ENABLED, group same-design variants into stacks (auto-pick = 1A)."""
    logger.info("RANK | scorer=%s", scorer.name)
    ranked = scorer.rank(passed)
    # Stage 6b: group same-design variants into stacks and rank designs
    # against each other (auto-pick = 1A). Mutates stack fields on records;
    # the flat `ranked` order (by global rank) is kept for output/back-compat.
    if pipeline_settings.STACK_ENABLED:
        assign_stacks(ranked)
    for record in ranked:
        check_cancelled()
        logger.info(
            "RANK | rank=%d | file=%s | final_score=%.4f | scorer=%s",
            record.rank,
            record.orig_filename,
            record.final_score,
            scorer.name,
        )
        configured_weights = pipeline_settings.scorer_weights
        active_total = sum(
            weight
            for name, weight in configured_weights.items()
            if weight > 0 and name in record.features.normalized
        )
        for feature_name, raw_value in record.features.raw_values().items():
            normalized = record.features.normalized.get(feature_name)
            if normalized is None:
                logger.info(
                    "RANK DETAIL | file=%s | feature=%s | absent (not computed "
                    "this run — weight redistributed)",
                    record.orig_filename,
                    feature_name,
                )
                continue
            configured_weight = configured_weights.get(feature_name, 0.0)
            effective_weight = (
                configured_weight / active_total
                if configured_weight > 0 and active_total > 0
                else 0.0
            )
            logger.info(
                "RANK DETAIL | file=%s | feature=%s | raw=%.6f | "
                "normalized=%.6f | weight=%.6f | contribution=%.6f",
                record.orig_filename,
                feature_name,
                raw_value if raw_value is not None else float("nan"),
                normalized,
                effective_weight,
                record.contributions.get(feature_name, 0.0),
            )
    return ranked


async def place_outputs(
    ranked: list[CandidateScore],
    *,
    candidate_map: dict[str, PosterCandidate],
    out_dir: Path,
    timings: dict[str, float],
    progress: ProgressCallback | None = None,
    source_cache: Path | None = None,
    proxy: ProxySettings | None = None,
) -> OutputResult:
    """Stage 7: ranked placement + best-effort full-resolution re-download."""
    stage_started = _stage_start("output", total=len(ranked), progress=progress)
    result = await place_ranked(
        ranked,
        candidate_map=candidate_map,
        ranked_dir=out_dir / "ranked",
        source_cache=source_cache,
        proxy=proxy,
    )
    for record in ranked[:5]:
        logger.info(
            "OUTPUT TOP | rank=%d | file=%s | score=%.4f | original_download=%s | path=%s",
            record.rank,
            record.orig_filename,
            record.final_score,
            record.original_download,
            record.image_path,
        )
    _stage_done("output", stage_started, timings, survivors=len(ranked), progress=progress)
    return result
