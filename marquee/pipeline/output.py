"""Stage 7 inspectable ranked output placement."""

from __future__ import annotations

import asyncio
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from marquee.fs.download_guard import ensure_image_response
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.sources.candidate import PROVIDER_TMDB, PosterCandidate
from marquee.pipeline.types import CandidateScore

logger = logging.getLogger(__name__)

_OUTPUT_DOWNLOAD_SEMAPHORE = asyncio.Semaphore(5)


async def _download_original(
    score: CandidateScore,
    candidate: PosterCandidate,
    client: httpx.AsyncClient,
    source_cache: Path | None = None,
) -> tuple[CandidateScore, bool, str | None]:
    if candidate.provider != PROVIDER_TMDB:
        # fanart.tv and Mediux: the file the fetch stage kept, never a second download.
        try:
            if source_cache is None:
                raise FileNotFoundError("no source cache for this run")
            kept = source_cache / score.orig_filename
            score.image_path.write_bytes(await asyncio.to_thread(kept.read_bytes))
            return score, True, None
        except Exception as exc:
            return score, False, str(exc)
    async with _OUTPUT_DOWNLOAD_SEMAPHORE:
        try:
            response = await client.get(candidate.url(size="original"))
            response.raise_for_status()
            ensure_image_response(response)
            score.image_path.write_bytes(response.content)
            return score, True, None
        except Exception as exc:
            return score, False, str(exc)


@dataclass
class OutputResult:
    placed_count: int = 0
    gated_count: int = 0
    original_downloads: int = 0
    download_errors: list[str] = field(default_factory=list)
    original_download_status: dict[str, bool] = field(default_factory=dict)


def _orig_suffix(orig_filename: str) -> str:
    """Preserve the source extension so PNG/WebP bytes aren't labelled .jpg."""
    return Path(orig_filename).suffix or ".jpg"


def ranked_filename(score: CandidateScore) -> str:
    if score.rank is None or score.final_score is None:
        raise ValueError("Ranked output requires rank and final score")
    # Prefix the stack label ("1A", "2B", ...) when the stack layer ran, so
    # placed files self-describe both their design and global rank.
    stack_prefix = (
        f"{score.stack_rank}{score.stack_label}__"
        if score.stack_rank is not None and score.stack_label is not None
        else ""
    )
    return (
        f"{stack_prefix}{score.rank}__{score.final_score:.4f}__"
        f"{Path(score.orig_filename).stem}{_orig_suffix(score.orig_filename)}"
    )


def gated_filename(candidate: CandidateScore) -> str:
    """The name a gated poster has in the ``gated`` stage folder."""
    reason = candidate.gate_reason or "unknown_gate"
    stem = Path(candidate.orig_filename).stem
    return f"{reason}__{stem}{_orig_suffix(candidate.orig_filename)}"


def place_gated(
    candidates: list[CandidateScore],
    gated_dir: Path,
) -> int:
    gated_dir.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        destination = gated_dir / gated_filename(candidate)
        shutil.copy2(candidate.image_path, destination)
        candidate.image_path = destination
    return len(candidates)


async def place_ranked(
    ranked: list[CandidateScore],
    *,
    candidate_map: dict[str, PosterCandidate],
    ranked_dir: Path,
    top_n: int = 5,
    source_cache: Path | None = None,
    proxy: ProxySettings | None = None,
) -> OutputResult:
    ranked_dir.mkdir(parents=True, exist_ok=True)
    result = OutputResult()

    for score in ranked:
        destination = ranked_dir / ranked_filename(score)
        shutil.copy2(score.image_path, destination)
        score.image_path = destination
        result.placed_count += 1

    # Pick which candidates get re-fetched at full resolution. With stacks,
    # that's the representative (A) of each of the top-N stacks — one crisp
    # image per distinct design, rather than N near-identical variants of one.
    if any(score.stack_rank is not None for score in ranked):
        originals = sorted(
            (
                score
                for score in ranked
                if score.stack_pos == 1
                and score.stack_rank is not None
                and score.stack_rank <= top_n
            ),
            key=lambda score: score.stack_rank,
        )
    else:
        originals = ranked[:top_n]

    async with httpx.AsyncClient(timeout=60.0, transport=http_proxy.transport(proxy)) as client:
        # Build download tasks for valid candidates only.
        tasks: list[tuple[CandidateScore, PosterCandidate]] = []
        for score in originals:
            candidate = candidate_map.get(score.orig_filename)
            if candidate is None:
                message = f"Missing PosterCandidate for {score.orig_filename}"
                logger.warning(message)
                result.download_errors.append(message)
                score.original_download = False
                result.original_download_status[score.orig_filename] = False
            else:
                tasks.append((score, candidate))

        if tasks:
            gathered = await asyncio.gather(
                *[
                    _download_original(score, candidate, client, source_cache)
                    for score, candidate in tasks
                ]
            )
            for score, ok, error in gathered:
                if ok:
                    result.original_downloads += 1
                    score.original_download = True
                    result.original_download_status[score.orig_filename] = True
                else:
                    message = f"{score.orig_filename}: {error}"
                    logger.warning("Original-resolution download failed: %s", message)
                    result.download_errors.append(message)
                    score.original_download = False
                    result.original_download_status[score.orig_filename] = False

    return result
