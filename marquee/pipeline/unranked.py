"""An unranked run: fetch one movie's posters, group them by design, and rank nothing.

The fetch stage is the ranked run's own (:func:`marquee.pipeline.runner.fetch_and_download`),
and so are the removal of byte-identical files, the grouping signal
(``runner._stack_signal_value``), and the rule for sharing a design
(:func:`marquee.pipeline.stacker.group_designs`). Nothing else of the pipeline runs: no gate,
no text reader, no feature, no score. No text reader process is started, no taste profile is
opened, and CLIP is loaded only when the designs are grouped by it.

There is no score to order by, so posters keep the order the fetch stage gave them (TMDB's
own, then each optional source's). A design sits where its first poster does.

The run folder holds the 500 px downloads, the log, and :data:`UNRANKED_ARCHIVE`, the full
record of the run. Like the rest of this package, this module does not know a database.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from marquee.cancellation import JobCancelledError
from marquee.config.pipeline import pipeline_settings
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.sources.base import PosterSource
from marquee.integrations.sources.candidate import PosterCandidate, ledger_fields
from marquee.integrations.tmdb.client import TMDBClient
from marquee.ml.dino import dino_active, preprocess_dino
from marquee.ml.embedding import preprocess_image
from marquee.ml.hardware import active_backend, effective_clip_batch_size
from marquee.pipeline import runner
from marquee.pipeline.deduper import PosterDeduper
from marquee.pipeline.features import FeatureExtractor, file_sha256
from marquee.pipeline.runner import ProgressCallback, ShouldCancel
from marquee.pipeline.single_run import RUN_LOG
from marquee.pipeline.stacker import _pos_label, group_designs
from marquee.pipeline.types import CandidateScore, SubjectRef

logger = logging.getLogger(__name__)

RUN_TYPE = "unranked"
UNRANKED_ARCHIVE = "run.json"
ARCHIVE_VERSION = 1
STAGE_DESIGNS = "designs"
"""The stage a poster that is shown reached: it has its design's number and its position."""


@dataclass(frozen=True)
class UnrankedOutput:
    run_id: str
    status: str
    counts: dict[str, int]
    payload: dict[str, object]


def cluster_average_linkage(n: int, sim: np.ndarray, threshold: float) -> list[list[int]]:
    """``stacker._cluster``'s answer, found faster.

    That loop takes the mean of every pair of clusters again after each merge, which is free
    for a few dozen ranked posters and takes many seconds for a hundred and more. A merge
    changes only the means that involve the merged cluster, so the others are kept. Each mean
    is taken over the same numbers in the same order, and a tie goes to the same (first)
    pair, so the clusters are the same to the bit.
    """
    clusters: list[list[int]] = [[i] for i in range(n)]
    if n < 2:
        return clusters

    def mean(a: list[int], b: list[int]) -> float:
        value = float(np.mean(sim[np.ix_(a, b)].ravel()))
        # The loop's "larger than the best so far" is never true of a NaN.
        return -np.inf if np.isnan(value) else value

    # means[i, j], i < j: the mean similarity of clusters i and j; the rest never wins.
    means = np.full((n, n), -np.inf, dtype=np.float64)
    upper = np.triu_indices(n, k=1)
    means[upper] = np.where(np.isnan(sim[upper]), -np.inf, sim[upper])
    while len(clusters) > 1:
        i, j = divmod(int(np.argmax(means)), len(clusters))
        best = means[i, j]
        if best == -np.inf or best < threshold:
            break
        clusters[i].extend(clusters[j])
        del clusters[j]
        means = np.delete(np.delete(means, j, axis=0), j, axis=1)
        for k in range(len(clusters)):
            if k < i:
                means[k, i] = mean(clusters[k], clusters[i])
            elif k > i:
                means[i, k] = mean(clusters[i], clusters[k])
    return clusters


def _check(should_cancel: ShouldCancel | None) -> None:
    if should_cancel is not None and should_cancel():
        raise JobCancelledError("Canceled")


def _encode(
    records: list[CandidateScore],
    preprocess: Any,
    encode_batch: Any,
    should_cancel: ShouldCancel | None,
) -> dict[str, np.ndarray]:
    """One vector per poster, by file name, a batch of pictures in memory at a time. A poster
    that does not decode has none and becomes a design of its own."""
    vectors: dict[str, np.ndarray] = {}
    size = max(1, effective_clip_batch_size())
    for start in range(0, len(records), size):
        _check(should_cancel)
        names: list[str] = []
        pixels: list[np.ndarray] = []
        for record in records[start : start + size]:
            try:
                with Image.open(record.image_path) as image:
                    pixels.append(preprocess(image.convert("RGB")))
            except Exception as exc:  # noqa: BLE001 - one poster's problem, not the run's
                logger.warning("DESIGNS | %s does not decode: %s", record.orig_filename, exc)
                continue
            names.append(record.orig_filename)
        if names:
            vectors.update(zip(names, encode_batch(pixels), strict=True))
    return vectors


def _clip_vectors(
    records: list[CandidateScore],
    extractor: FeatureExtractor,
    should_cancel: ShouldCancel | None,
) -> dict[str, np.ndarray]:
    """Each poster's CLIP embedding, from the content-keyed cache or encoded into it."""
    vectors: dict[str, np.ndarray] = {}
    digests: dict[str, str] = {}
    missing: list[CandidateScore] = []
    for record in records:
        digest = digests[record.orig_filename] = file_sha256(record.image_path)
        cached = extractor._load_cached_embedding(digest)
        if cached is None:
            missing.append(record)
        else:
            vectors[record.orig_filename] = cached
    if missing:
        encoded = _encode(missing, preprocess_image, extractor.encoder.encode_batch, should_cancel)
        for name, vector in encoded.items():
            extractor._save_cached_embedding(digests[name], vector)
        vectors.update(encoded)
    return vectors


def set_signals(
    records: list[CandidateScore],
    extractor: FeatureExtractor,
    should_cancel: ShouldCancel | None = None,
) -> None:
    """Give each poster the value a ranked run would group it on (``STACK_SIGNAL``).

    With DINOv2 in use every value is a DINOv2 one, or none: a poster it could not read is
    not compared by CLIP, whose vectors are of another size.
    """
    signal = pipeline_settings.STACK_SIGNAL
    dino: dict[str, np.ndarray] = {}
    clip: dict[str, np.ndarray] = {}
    if signal == "dino" and dino_active(log=True) and extractor.dino_encoder.available:
        dino = _encode(records, preprocess_dino, extractor.dino_encoder.encode_batch, should_cancel)
    elif signal != "phash":
        clip = _clip_vectors(records, extractor, should_cancel)
    for record in records:
        record.embedding = runner._stack_signal_value(
            record,
            record.image_path,
            dino.get(record.orig_filename),
            embedding_loader=clip.get,
        )


def assign_designs(records: list[CandidateScore]) -> int:
    """Number the designs of ``records`` in place and return how many there are. With design
    grouping switched off every poster is a design of its own."""
    groups = (
        group_designs(records, cluster=cluster_average_linkage)
        if pipeline_settings.STACK_ENABLED
        else [[index] for index in range(len(records))]
    )
    for number, group in enumerate(groups, start=1):
        for position, index in enumerate(group, start=1):
            record = records[index]
            record.stage_reached = STAGE_DESIGNS
            record.stack_id = number - 1
            record.stack_rank = number
            record.stack_pos = position
            record.stack_label = _pos_label(position)
            record.stack_size = len(group)
    logger.info("DESIGNS | %d posters -> %d designs", len(records), len(groups))
    return len(groups)


def group_posters(
    *,
    records: dict[str, CandidateScore],
    files: list[Path],
    resolution_by_name: dict[str, tuple[int, int]],
    timings: dict[str, float],
    extractor: FeatureExtractor,
    progress: ProgressCallback | None = None,
    should_cancel: ShouldCancel | None = None,
) -> dict[str, int]:
    """The CPU and GPU part: show byte-identical files once, then group the rest. Changes
    ``records`` in place; returns the counts."""
    _check(should_cancel)
    started = runner._stage_start("sha256", total=len(files), progress=progress)
    # No width floor here: the fetch stage applied the run's own before it downloaded. In the
    # order fetched, so of twins of one size the first one stays.
    place = {name: index for index, name in enumerate(records)}
    deduped = PosterDeduper(
        sha256_only=True, min_width=0, resolution_by_name=resolution_by_name
    ).deduplicate(sorted(files, key=lambda path: place[path.name]))
    for removal in deduped.removals:
        runner._log_dedup_removal(removal)
        record = records[removal.removed.name]
        record.stage_reached = "dedup"
        record.rejection_reason = f"dedup_{removal.reason}"
        record.dedup_kept = removal.kept.name if removal.kept else None
    kept = {path.name for path in deduped.survivors}
    runner._stage_done("sha256", started, timings, survivors=len(kept), progress=progress)

    shown = [record for name, record in records.items() if name in kept]
    started = runner._stage_start(STAGE_DESIGNS, total=len(shown), progress=progress)
    if pipeline_settings.STACK_ENABLED:
        set_signals(shown, extractor, should_cancel)
    _check(should_cancel)
    designs = assign_designs(shown)
    runner._stage_done(STAGE_DESIGNS, started, timings, survivors=len(shown), progress=progress)
    return {"posters": len(shown), "designs": designs}


def _candidate(record: CandidateScore, candidate: PosterCandidate) -> dict[str, object]:
    return {
        "orig_filename": record.orig_filename,
        **ledger_fields(candidate),
        "width": candidate.width,
        "height": candidate.height,
        "language": candidate.language,
        "stage_reached": record.stage_reached,
        "rejection_reason": record.rejection_reason,
        "dedup_kept": record.dedup_kept,
        "design": record.stack_rank,
        "position": record.stack_pos,
        "label": record.stack_label,
    }


def _designs(records: dict[str, CandidateScore]) -> list[dict[str, object]]:
    """Each design's posters by file name, both in the order they are shown."""
    shown = sorted(
        (record for record in records.values() if record.stack_rank is not None),
        key=lambda record: (record.stack_rank or 0, record.stack_pos or 0),
    )
    members: dict[int, list[str]] = {}
    for record in shown:
        members.setdefault(record.stack_rank or 0, []).append(record.orig_filename)
    return [{"design": number, "posters": names} for number, names in members.items()]


async def run_unranked(
    *,
    movie: SubjectRef,
    run_dir: Path,
    tmdb_token: str,
    progress: ProgressCallback | None = None,
    should_cancel: ShouldCancel | None = None,
    run_id: str | None = None,
    extractor: FeatureExtractor | None = None,
    sources: Sequence[PosterSource] = (),
    source_cache: Path | None = None,
    proxy: ProxySettings | None = None,
) -> UnrankedOutput:
    """Run ``movie`` inside ``run_dir`` (created here; it must not exist yet) and leave its
    archive there. The arguments are those of ``single_run.run_single_subject``."""
    run_dir.mkdir(parents=True, exist_ok=False)
    run_id = run_id or uuid.uuid4().hex
    started_at = datetime.now(UTC)
    timings: dict[str, float] = {}
    handler = runner._add_run_file_handler(run_dir / RUN_LOG)
    try:
        async with TMDBClient(
            read_access_token=tmdb_token, transport=http_proxy.transport(proxy)
        ) as tmdb:
            fetch = await runner.fetch_and_download(
                tmdb=tmdb,
                movie=movie,
                originals_dir=run_dir,
                timings=timings,
                progress=progress,
                sources=sources,
                source_cache=source_cache,
                proxy=proxy,
            )
        counts = await asyncio.to_thread(
            group_posters,
            records=fetch.records,
            files=fetch.all_files,
            resolution_by_name=fetch.resolution_by_name,
            timings=timings,
            # "Collecting" is the extractor without a taste profile; its models load on use.
            extractor=extractor or FeatureExtractor(personalization_mode="collecting"),
            progress=progress,
            should_cancel=should_cancel,
        )
        finished_at = datetime.now(UTC)
        counts = {**fetch.counts, **counts}
        payload: dict[str, object] = {
            "version": ARCHIVE_VERSION,
            "run_type": RUN_TYPE,
            "run_id": run_id,
            "movie_id": movie.id,
            "title": movie.title,
            "tmdb_id": movie.tmdb_id,
            "started_at": started_at.isoformat(),
            "completed_at": finished_at.isoformat(),
            "status": "completed",
            "config": {
                "backend": active_backend().name,
                "poster_size": pipeline_settings.TMDB_POSTER_SIZE,
                "designs": pipeline_settings.snapshot()["stacks"],
            },
            "stage_timings_seconds": timings,
            "total_duration_seconds": round((finished_at - started_at).total_seconds(), 3),
            "counts": counts,
            "providers": fetch.providers,
            "designs": _designs(fetch.records),
            "candidates": [
                _candidate(record, fetch.candidate_map[name])
                for name, record in fetch.records.items()
            ],
        }
        runner.write_run_json(run_dir / UNRANKED_ARCHIVE, payload)
    finally:
        runner._remove_run_file_handler(handler)
    return UnrankedOutput(run_id=run_id, status="completed", counts=counts, payload=payload)
