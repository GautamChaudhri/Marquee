"""The re-sort: a finished run's text gate decided again under another text policy, and
everything after it, from what the run recorded. No reader, no GPU.

A run writes ``resort.json.gz`` beside its archive (:func:`build_record`): the settings the
gate and the ranking read, the movie's gate context, the policy it ran with, the scorer,
and for every poster that reached the text gate its reading (``ocr_filter.TextReading``),
its style features, and, when it was measured, its detail features, the title box they were
measured with, and its stack signal. A run of the product loop measures the posters the
text gate left out as well, in a batch of their own (``runner.run_sync_stages``).

:func:`resort` then calls the same engine functions a run calls, in the same order: the
text gate's deciding step (``ocr_filter.decide_reading``), the opt-in no-text fallback, the
perceptual dedup when design grouping is off (``runner.dedup_survivors``), the scores and
the final gate (``runner.score_and_gate``), and the order and stacks
(``runner.rank_passed``). It carries no copy of a rule. It applies the run's recorded
settings (:data:`SETTING_FAMILIES`) to the process's engine settings for the time it runs,
under a lock, and puts them back.

The engine knows no database: loading a run, writing its rows, and deciding whether a run
may be re-sorted live in ``marquee/artwork/resort.py``.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import gzip
import json
import math
import threading
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from marquee.config.pipeline import PipelineSettings, pipeline_settings
from marquee.logging import PlainMessageError
from marquee.pipeline.types import CandidateScore, FeatureVector, OCRCandidateResult

if TYPE_CHECKING:
    from marquee.pipeline.ocr_filter import GateContext, PosterTextFilter
    from marquee.pipeline.scorer import PosterScorer, ResidualRuntimeContext
    from marquee.pipeline.title_aliases import TitleAlias

RESORT_RECORD = "resort.json.gz"
RECORD_VERSION = 1
STYLE_AFTER_TEXT_VERSION = 2
"""The version of a record made with GATE_STYLE_AFTER_TEXT on. Such a record holds readings of
posters the style gate removed. Code that knows only version 1 has no style gate in its
re-sort and would rank them, so it must refuse the record. Everything else in the two is the
same, and this code reads both."""

SOURCE_FIELDS: tuple[str, ...] = ("provider", "provider_ref", "provider_meta")
"""What an archive row says about where its poster came from
(``marquee.integrations.sources.candidate.ledger_fields``)."""

SETTING_FAMILIES: tuple[str, ...] = (
    "OCR_",
    "GATE_",
    "STACK_",
    "WEIGHT_",
    "SCORER",
    "RESIDUAL_",
    "DEDUP_",
)
"""The engine settings the text gate, the final gate, the scorer, the dedup, and the stacker
read. A run records them; a re-sort applies them. Every other setting (paths, models) is
the process's own and is never touched."""

ADDED_SWITCHES: tuple[str, ...] = (
    "OCR_RECOVERY_SHORT_PIECE_RULE",
    "OCR_CONFIDENT_NEAR_TITLE_COUNTS",
    "OCR_DIRECTOR_WORDS_COUNT",
    "OCR_SHORT_STUDIO_MARKS",
    "OCR_FORMAT_WHOLE_MARKS",
    "OCR_COLUMN_TITLE",
    "OCR_FOLD_RESCUE",
    "OCR_IGNORE_BRACKET_TOKENS",
    "OCR_STUDIO_MARK_NEVER_TITLE",
    "OCR_TITLE_ALIASES",
    "OCR_SHORT_FIND_RULE",
    "OCR_BAND_GLYPH_ONCE",
    "OCR_ODD_SPELLING_RULE",
    "OCR_TITLE_SIZE_MISREAD_RULE",
    "OCR_BIG_TITLE_LETTERING_RULE",
    "GATE_STYLE_AFTER_TEXT",
)
"""Rules added after runs were already waiting for review. A record that lacks one of these
was made before the rule existed and is replayed with it off, so a run keeps the rules it was
made with until the movie is run again. Any other setting a record lacks keeps this process's
value. OCR_RECOVERY_SHORT_PIECE_RULE belongs to the reader, which a re-sort never runs: it
changes no replay, and stands here so that a record is not said to have been read with it.
OCR_SHORT_FIND_RULE has a reader part as well; a re-sort applies its deciding part alone."""

_SETTINGS_LOCK = threading.Lock()


EARLIER_VERSION = "The run was made by an earlier version"
OTHER_VERSION = "Run record from another version"
UNREADABLE = "Run record unreadable"
CORRECTION_GONE = "The run's learned correction is no longer kept"


class RerunRequiredError(PlainMessageError):
    """The run cannot be re-sorted, and only a rerun helps. ``reason`` is why, as a phrase
    for a line that already says "Rerun required"; the message says both."""

    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(f"{reason}. Rerun required.", detail)
        self.reason = reason


def _setting_names() -> list[str]:
    return [
        name
        for name in PipelineSettings.model_fields
        if any(name.startswith(prefix) for prefix in SETTING_FAMILIES)
    ]


# ── The record ────────────────────────────────────────────────────────────


def _json_value(obj: object) -> object:
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"{type(obj).__name__} is not JSON-native")


def _features(value: FeatureVector) -> dict[str, Any]:
    return asdict(value)


def _features_from(value: Mapping[str, Any]) -> FeatureVector:
    return FeatureVector(**dict(value))


def _signal(value: object) -> dict[str, Any] | None:
    """A stack signal kept exactly: a vector's bytes, dtype, and shape. A perceptual hash is
    not kept (the re-sort reads the poster's file again)."""
    if isinstance(value, np.ndarray):
        array = np.ascontiguousarray(value)
        return {
            "dtype": str(array.dtype),
            "shape": list(array.shape),
            "data": base64.b64encode(array.tobytes()).decode("ascii"),
        }
    return None


def _signal_from(value: Mapping[str, Any] | None) -> np.ndarray | None:
    if value is None:
        return None
    raw = base64.b64decode(value["data"])
    return np.frombuffer(raw, dtype=np.dtype(value["dtype"])).reshape(value["shape"]).copy()


def _bbox(value: object) -> list | None:
    if value is None:
        return None
    return [[float(x), float(y)] for x, y in value]  # type: ignore[attr-defined]


def _context(value: GateContext) -> dict[str, Any]:
    """The movie's context for the text gate; its folded form and its other titles only when
    there are any."""
    kept: dict[str, Any] = {
        "title_tokens": sorted(value.title_tokens),
        "director_tokens": sorted(value.director_tokens),
        "title_text": value.title_text,
        "studio_tokens": sorted(value.studio_tokens),
        "tagline": value.tagline_text,
        "season_number": value.season_number,
        "season_title": value.season_title_text,
    }
    if value.folded is not None:
        kept["folded"] = _context(value.folded)
    if value.title_aliases:
        kept["title_aliases"] = [asdict(alias) for alias in value.title_aliases]
    return kept


def _context_from(value: Mapping[str, Any]) -> GateContext:
    from marquee.pipeline.ocr_filter import GateContext

    folded = value.get("folded")
    return GateContext(
        title_tokens=set(value["title_tokens"]),
        director_tokens=set(value["director_tokens"]),
        title_text=value["title_text"],
        studio_tokens=set(value["studio_tokens"]),
        tagline_text=value["tagline"],
        season_number=value["season_number"],
        season_title_text=value["season_title"],
        folded=_context_from(folded) if folded is not None else None,
        # A run made before they were recorded is decided without them.
        title_aliases=_aliases_from(value.get("title_aliases") or ()),
    )


def _aliases_from(stored: Iterable[Mapping[str, Any]]) -> tuple[TitleAlias, ...]:
    """The other titles a run recorded. A field this version does not know is left out; without
    one it needs, only a rerun helps."""
    from marquee.pipeline.title_aliases import TitleAlias

    known = {each.name for each in fields(TitleAlias)}
    try:
        return tuple(
            TitleAlias(**{name: item for name, item in alias.items() if name in known})
            for alias in stored
        )
    except (AttributeError, TypeError) as exc:
        raise RerunRequiredError(OTHER_VERSION, f"title_aliases: {exc}") from exc


def build_record(
    *,
    text_filter: PosterTextFilter,
    gate_results: Mapping[str, OCRCandidateResult],
    style_features: Mapping[str, FeatureVector],
    measured: Mapping[str, tuple[FeatureVector | Exception, object, object]],
    scorer_at_start: str | None,
    scorer_at_end: str | None,
    residual_path: Path | None,
    residual_context: ResidualRuntimeContext | None,
    personalization_mode: str,
    primary_name: str | None,
    scored_text_rejected: bool,
    resolution_by_name: Mapping[str, tuple[int, int]],
) -> dict[str, Any]:
    """What a re-sort needs, JSON-native (see the module's docstring)."""
    return {
        "version": (
            STYLE_AFTER_TEXT_VERSION if pipeline_settings.GATE_STYLE_AFTER_TEXT else RECORD_VERSION
        ),
        "settings": {name: getattr(pipeline_settings, name) for name in _setting_names()},
        "context": _context(text_filter.gate_context()),
        "policy": text_filter.policy_extras(),
        "personalization_mode": personalization_mode,
        "primary_name": primary_name,
        "scored_text_rejected": scored_text_rejected,
        "scorer": {
            "start": scorer_at_start,
            "end": scorer_at_end,
            "residual_file": residual_path.name if residual_path is not None else None,
            "residual_context": asdict(residual_context) if residual_context is not None else None,
        },
        "order": list(gate_results),
        "resolution": {
            name: list(resolution_by_name[name])
            for name in gate_results
            if name in resolution_by_name
        },
        "readings": {name: result.reading for name, result in gate_results.items()},
        "style": {name: _features(value) for name, value in style_features.items()},
        "measured": {
            name: {
                "features": None if isinstance(value, Exception) else _features(value),
                "error": str(value) if isinstance(value, Exception) else None,
                "signal": _signal(signal),
                "title_bbox": _bbox(title_bbox),
            }
            for name, (value, signal, title_bbox) in measured.items()
        },
    }


def write_record(path: Path, record: Mapping[str, Any]) -> None:
    """Write the record compressed, through a temporary name. Blocking."""
    data = json.dumps(record, default=_json_value, separators=(",", ":")).encode("utf-8")
    temporary = path.with_name(f".{path.name}.part")
    temporary.write_bytes(gzip.compress(data, compresslevel=6, mtime=0))
    temporary.replace(path)


def read_record(path: Path) -> dict[str, Any]:
    """The record a run wrote; :class:`RerunRequiredError` when there is none to use."""
    try:
        record = json.loads(gzip.decompress(path.read_bytes()))
    except FileNotFoundError as exc:
        raise RerunRequiredError(EARLIER_VERSION) from exc
    except (OSError, ValueError) as exc:
        raise RerunRequiredError(UNREADABLE, f"{path.name}: {exc}") from exc
    known = (RECORD_VERSION, STYLE_AFTER_TEXT_VERSION)
    if not isinstance(record, dict) or record.get("version") not in known:
        raise RerunRequiredError(OTHER_VERSION)
    return record


# ── The settings a re-sort runs with ──────────────────────────────────────


@contextlib.contextmanager
def recorded_settings(values: Mapping[str, Any]) -> Iterator[None]:
    """Apply a run's recorded engine settings to this process's ``pipeline_settings`` for
    the time the block runs, under a lock, then put the old values back. The values are
    checked first, the same way the engine's settings are. One of :data:`ADDED_SWITCHES` the
    record lacks is off."""
    values = {**dict.fromkeys(ADDED_SWITCHES, False), **values}
    names = [name for name in _setting_names() if name in values]
    checked = PipelineSettings.model_validate(
        {**pipeline_settings.model_dump(), **{name: values[name] for name in names}}
    )
    with _SETTINGS_LOCK:
        before = {name: getattr(pipeline_settings, name) for name in names}
        try:
            for name in names:
                object.__setattr__(pipeline_settings, name, getattr(checked, name))
            yield
        finally:
            for name, value in before.items():
                object.__setattr__(pipeline_settings, name, value)


# ── The re-sort ───────────────────────────────────────────────────────────


@dataclass
class ResortOutcome:
    payload: dict[str, Any]
    status: str
    ranked: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    scorer: str | None = None


def policy_extras(profile_payload: Mapping[str, Any], extra_allowed: list[str]) -> dict:
    """The policy part of a gate task's extras, as ``PosterTextFilter.policy_extras`` gives
    it, for a profile (``{"key", "name", "builtin", "rules"}``-like keys already turned into
    its gate payload by the caller) and the movie's additional text."""
    extras = dict(profile_payload)
    if extra_allowed:
        extras["extra_allowed"] = list(extra_allowed)
    return extras


def _candidate_from_row(row: Mapping[str, Any]) -> CandidateScore:
    """A candidate as the archive keeps it; its ``to_dict`` gives the row back."""
    raw = row.get("raw_features")
    features = (
        FeatureVector(
            **dict(raw),
            extended=dict(row.get("extended_features") or {}),
            typicality_detail=dict(row.get("typicality_detail") or {}),
            normalized=dict(row.get("normalized_features") or {}),
        )
        if isinstance(raw, Mapping)
        else None
    )
    return CandidateScore(
        image_path=Path(str(row.get("image_path"))),
        orig_filename=str(row["orig_filename"]),
        features=features,
        final_score=row.get("final_score"),
        contributions=dict(row.get("contributions") or {}),
        gate_decision=row.get("gate_decision"),
        gate_reason=row.get("gate_reason"),
        rank=row.get("rank"),
        stage_reached=str(row.get("stage_reached")),
        rejection_reason=row.get("rejection_reason"),
        original_download=row.get("original_download"),
        dedup_kept=row.get("dedup_kept"),
        ocr_detected_text=row.get("ocr_detected_text"),
        ocr_title_bbox=row.get("ocr_title_bbox"),
        ocr_residual_boxes=row.get("ocr_residual_boxes"),
        ocr_display_regions=row.get("ocr_display_regions"),
        ocr_text_profile=row.get("ocr_text_profile"),
        ocr_trace=row.get("ocr_trace"),
        stack_id=row.get("stack_id"),
        stack_rank=row.get("stack_rank"),
        stack_pos=row.get("stack_pos"),
        stack_label=row.get("stack_label"),
        stack_size=row.get("stack_size"),
        stack_score=row.get("stack_score"),
    )


def _same_box(a: object, b: object) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return _bbox(a) == _bbox(b)


def _scorer(record: Mapping[str, Any], residual_dir: Path) -> tuple[PosterScorer, Path | None]:
    from marquee.pipeline.scorer import ResidualRuntimeContext, WeightedScorer, select_scorer

    spec = record.get("scorer") or {}
    if spec.get("start") != "residual":
        return WeightedScorer(pipeline_settings), None
    name = spec.get("residual_file")
    context = spec.get("residual_context")
    if not name or not isinstance(context, Mapping):
        raise RerunRequiredError("The run's learned correction was not recorded")
    path = residual_dir / str(name)
    if not path.is_file():
        raise RerunRequiredError(CORRECTION_GONE)
    scorer = select_scorer(
        pipeline_settings, artifact_path=path, context=ResidualRuntimeContext(**context)
    )
    if scorer.name != "residual":
        raise RerunRequiredError("The run's learned correction no longer applies")
    return scorer, path


def resort(
    payload: Mapping[str, Any],
    record: Mapping[str, Any],
    extras: Mapping[str, Any],
    *,
    folder: Path,
    residual_dir: Path,
) -> ResortOutcome:
    """The run's archive (``payload``) sorted again under the policy ``extras`` names, from
    its ``record``. Raises :class:`RerunRequiredError` when it cannot be done from the record.
    Blocking; it reads only the record and, for a perceptual hash, the run's own files."""
    from marquee.pipeline import runner
    from marquee.pipeline.gate import PosterGate
    from marquee.pipeline.ocr_filter import (
        TextReading,
        apply_no_text_fallback,
        decide_reading,
    )
    from marquee.pipeline.output import gated_filename, ranked_filename
    from marquee.pipeline.types import SubjectRef

    if record.get("personalization_mode") != "personalized" or not record.get(
        "scored_text_rejected"
    ):
        raise RerunRequiredError("Posters rejected by the text check were not measured in this run")
    ledger = payload.get("diagnostic_ledger")
    rows = ledger.get("candidates") if isinstance(ledger, Mapping) else None
    if not isinstance(rows, list):
        raise RerunRequiredError("The run record holds no posters")
    with recorded_settings(record.get("settings") or {}):
        records = {str(row["orig_filename"]): _candidate_from_row(row) for row in rows}
        context = _context_from(record["context"])
        style = record.get("style") or {}
        readings = record.get("readings") or {}
        order: list[str] = [name for name in record.get("order") or [] if name in records]

        # The text gate's deciding step, on what the reader read.
        results: list[OCRCandidateResult] = []
        decided: list[str] = []
        for name in order:
            reading = readings.get(name)
            if reading is None:
                continue  # the reader failed on it: the row stays as it is
            path = folder / name
            try:
                parsed = TextReading.from_json(reading)
            except ValueError as exc:
                raise RerunRequiredError(UNREADABLE, f"the reading of {name}: {exc}") from exc
            results.append(decide_reading(path, parsed, context, dict(extras)))
            decided.append(name)
        # A run that read the posters under the style gate's floors decides that gate here,
        # where the run did. One that did not has no reading of them, and their rows stay.
        gate = PosterGate(pipeline_settings)
        style_after_text = pipeline_settings.GATE_STYLE_AFTER_TEXT
        results = apply_no_text_fallback(
            results,
            among={
                folder / name
                for name in decided
                if name in style and gate.evaluate_style(_features_from(style[name])).passed
            }
            if style_after_text
            else None,
        )

        survivors: list[OCRCandidateResult] = []
        for name, result in zip(decided, results, strict=True):
            row_record = records[name]
            fresh = CandidateScore(
                image_path=folder / name,
                orig_filename=name,
                features=_features_from(style[name]) if name in style else None,
                original_download=row_record.original_download,
                stage_reached="ocr",
            )
            runner._attach_ocr_diagnostics(fresh, result)
            if not result.accepted:
                fresh.rejection_reason = result.reason or "ocr_rejected"
            else:
                survivors.append(result)
            records[name] = fresh

        style_gated: list[CandidateScore] = []
        if style_after_text:
            style_gated = runner.gate_by_style(
                [records[r.image_path.name] for r in survivors],
                gate,
                personalization_mode="personalized",
            )
            removed = {candidate.orig_filename for candidate in style_gated}
            survivors = [r for r in survivors if r.image_path.name not in removed]
            for candidate in style_gated:
                candidate.image_path = folder / "gated" / gated_filename(candidate)

        survivors = runner.dedup_survivors(
            survivors,
            records,
            out_dir=None,
            resolution_by_name={
                name: tuple(size)  # type: ignore[misc]
                for name, size in (record.get("resolution") or {}).items()
            },
            primary_name=record.get("primary_name"),
            personalization_mode="personalized",
            timings={},
        )

        measured = record.get("measured") or {}
        items: list[tuple[OCRCandidateResult, FeatureVector | Exception]] = []
        signals: dict[str, np.ndarray | None] = {}
        for result in survivors:
            name = result.image_path.name
            entry = measured.get(name)
            if entry is None:
                raise RerunRequiredError("A poster this text profile accepts was not measured")
            if entry.get("error") is None and not _same_box(
                entry.get("title_bbox"), result.title_bbox
            ):
                raise RerunRequiredError("A poster's title position differs from the one measured")
            features = (
                _features_from(entry["features"])
                if entry.get("features") is not None
                else RuntimeError(str(entry.get("error")))
            )
            items.append((result, features))
            signals[name] = _signal_from(entry.get("signal"))

        def _recorded_signal(
            _index: int, candidate: CandidateScore, ocr_result: OCRCandidateResult
        ) -> object:
            if pipeline_settings.STACK_SIGNAL == "phash":
                return runner._stack_signal_value(candidate, ocr_result.image_path, None)
            return signals.get(candidate.orig_filename)

        scorer, _artifact = _scorer(record, residual_dir)
        passed, detail_gated, scorer = runner.score_and_gate(
            records,
            items,
            scorer=scorer,
            gate=gate,
            signal=_recorded_signal,
            personalization_mode="personalized",
            errored_dir=None,
        )
        ranked = runner.rank_passed(passed, scorer) if passed else []
        status = "completed" if ranked else "flagged_manual"
        # A run copies each ranked poster into its ``ranked`` stage folder and the archive
        # names the copy (``output.place_ranked``); a re-sort names it the same way.
        for candidate in ranked:
            candidate.image_path = folder / "ranked" / ranked_filename(candidate)

        # The archive, rebuilt the way a run builds it; what the run itself was (when, with
        # which settings and profile) stays as the run wrote it.
        movie = SubjectRef(
            id=payload.get("movie_id"),
            title=str(payload.get("title") or ""),
            tmdb_id=payload.get("tmdb_id"),
        )
        rebuilt = runner.build_run_payload(
            movie=movie,
            started_at=str(payload.get("started_at") or ""),
            status=status,
            timings=dict(payload.get("stage_timings_seconds") or {}),
            records=records,
            total_duration=float(payload.get("total_duration_seconds") or 0.0),
            run_id=payload.get("run_id"),
            error=payload.get("error"),
            media_type=str(payload.get("media_type") or "movie"),
            review_survivors=ranked,
            review_order_algorithm=runner.SCORED_REVIEW_ORDER,
        )
    # Where each poster came from is the run's to say (its fetch stage): a re-sort keeps
    # what the run wrote on every row.
    before = {str(row["orig_filename"]): row for row in rows}
    # Text-rejected posters are named in their stage folder, as a run names them.
    for row in rebuilt["diagnostic_ledger"]["candidates"]:
        name = row["orig_filename"]
        for key in SOURCE_FIELDS:
            if key in before.get(name, {}):
                row[key] = copy.deepcopy(before[name][key])
        if name in decided and row.get("rank") is None and row.get("stage_reached") == "ocr":
            reason = str(row.get("rejection_reason") or "ocr_rejected")
            row["image_path"] = str(_stage_path(folder, reason, name))
    for key in (
        "started_at",
        "completed_at",
        "model_name",
        "taste_profile_hash",
        "config",
        "stage_timings_seconds",
        "total_duration_seconds",
        "personalization_mode",
        "scorer",
        "message",
        "subject",
        "providers",
    ):
        if key in payload:
            rebuilt[key] = copy.deepcopy(payload[key])
    rebuilt["recommendation"] = (
        {
            "orig_filename": ranked[0].orig_filename,
            "rank": ranked[0].rank,
            "final_score": ranked[0].final_score,
            "stack_label": ranked[0].stack_label,
        }
        if ranked
        else None
    )
    # The candidates a review page can still show, as a run lists them when it builds its
    # archive: every one not ranked whose file was downloaded (a run kept it at the top of
    # its folder).
    evidence = []
    for name in sorted(records):
        if len(evidence) >= runner.MAX_REVIEW_EVIDENCE:
            break
        if records[name].rank is not None or not (folder / name).is_file():
            continue
        evidence.append(
            {
                "reference": name,
                "position": len(evidence),
                "objective_eligible": False,
                "original_download": bool(records[name].original_download),
            }
        )
    rebuilt["review_evidence"]["candidates"] = evidence
    rebuilt["resorted_at"] = datetime.now(UTC).isoformat()
    counts = {
        "ocr_survivors": sum(1 for r in results if r.accepted),
        "phash_survivors": len(survivors),
        "feature_survivors": len(passed),
        "detail_gated": len(detail_gated),
        "ranked": len(ranked),
    }
    if style_after_text:
        counts["style_gated"] = len(style_gated)
    return ResortOutcome(
        payload=_finite(rebuilt),
        status=status,
        ranked=[candidate.orig_filename for candidate in ranked],
        counts=counts,
        scorer=scorer.name if scorer is not None else None,
    )


def _stage_path(folder: Path, reason: str, name: str) -> Path:
    """Where a run copies a poster the text gate rejected (``runner._copy_with_reason``)."""
    import re

    destination = folder / ("errored" if reason.startswith("ocr_error") else "2-ocr-rejected")
    safe_reason = re.sub(r"[^a-z0-9_]+", "_", reason.split(":", 1)[0].lower()).strip("_")
    return destination / f"{safe_reason}__{name}"


def _finite(value: Any) -> Any:
    """The payload as the archive writer keeps it (non-finite numbers become null)."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite(item) for item in value]
    return value
