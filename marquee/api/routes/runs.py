"""Runs: queue one or a batch, list and inspect them, serve a candidate's image, and queue a
deploy of one of their candidates. Every route needs the API key."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import weakref
from pathlib import PurePosixPath
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from fastapi.responses import Response as FileResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from marquee.api.files import file_response
from marquee.api.routes.jobs import job_item
from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.runs import (
    BatchPreview,
    BatchQueued,
    BatchRequest,
    CandidateEvidence,
    DeployRequest,
    LargeCopy,
    MaskedFilter,
    RunDetail,
    RunItem,
    RunList,
    RunState,
    Scope,
)
from marquee.api.schemas.text_profiles import Resorted
from marquee.api.sessions import Session
from marquee.artwork import evidence, large, resort, runs
from marquee.config import settings
from marquee.db.models import Movie, RunCandidate
from marquee.db.models.run import RUN_COMPLETED, RUN_UNRANKED
from marquee.fs.boundary import FilesystemBoundaryError, boundary_for_roots
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs.handlers.poster_large import enqueue_large
from marquee.jobs.handlers.poster_run import (
    enqueue_run,
    enqueue_runs,
    enqueue_scope,
    movies_being_run,
    scope_movies,
)
from marquee.jobs.handlers.poster_write import WriteRefusedError, enqueue_deploy
from marquee.library import proxy_settings, text_profiles
from marquee.taste import agreement, feedback

logger = logging.getLogger(__name__)

router = APIRouter(tags=["runs"])

_RUN_NOT_FOUND = {404: {"description": "No such run"}}
_ALREADY = {200: {"description": "A job of this kind was already queued or running; that job"}}
_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _accepted(response: Response, created: bool) -> None:
    if not created:
        response.status_code = status.HTTP_200_OK


@router.post(
    "/movies/{movie_id}/run",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        **_ALREADY,
        404: {"description": "No such movie"},
        409: {"description": "The movie cannot be run (no file, no TMDB details, retired)"},
    },
)
async def queue_run(session: Session, movie_id: int, response: Response) -> JobItem:
    """Queue a run of one movie (202), or return its run already queued or running (200)."""
    movie = await session.get(Movie, movie_id)
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Movie not found")
    reason = runs.ineligible_reason(movie)
    if reason is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    job, created = await enqueue_run(session, movie_id)
    _accepted(response, created)
    return await job_item(session, job)


@router.get("/runs/batch/preview")
async def preview_batch(session: Session, scope: Annotated[Scope, Query()]) -> BatchPreview:
    """How many movies a batch of this scope would cover now; queues nothing."""
    return BatchPreview(scope=scope, movies=len(await scope_movies(session, scope)))


@router.post(
    "/runs/batch",
    status_code=status.HTTP_202_ACCEPTED,
    responses={422: {"description": "A movie in movie_ids is unknown or cannot be run"}},
)
async def queue_batch(session: Session, request: BatchRequest) -> BatchQueued:
    """Queue a batch of runs, for a scope or for a list of movies."""
    if request.scope is not None:
        parent, children, found = await enqueue_scope(session, request.scope, limit=request.limit)
        return BatchQueued(
            batch=await job_item(session, parent), movies=found, queued=len(children)
        )
    wanted = list(dict.fromkeys(request.movie_ids or []))
    eligible = set(
        await session.scalars(select(Movie.id).where(Movie.id.in_(wanted), runs.eligible()))
    )
    refused = [movie_id for movie_id in wanted if movie_id not in eligible]
    if refused:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Movies that cannot be run: {len(refused)}",
        )
    payload: dict[str, Any] = {"movies": len(wanted)}
    if request.rerun:
        payload["rerun"] = True
    parent, children = await enqueue_runs(session, wanted, payload=payload)
    return BatchQueued(
        batch=await job_item(session, parent), movies=len(wanted), queued=len(children)
    )


@router.get("/runs")
async def list_runs(
    session: Session,
    movie_id: int | None = None,
    state: RunState | None = None,
    masked: Annotated[
        MaskedFilter,
        Query(description="false: runs of the product loop; true: blind evaluations' runs; any"),
    ] = "false",
    page: Annotated[int, Query(ge=1, description="Page number, from 1")] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RunList:
    """Runs, newest first. A blind evaluation's masked runs only when asked."""
    result = await runs.list_runs(
        session,
        movie_id=movie_id,
        state=state,
        masked={"false": False, "true": True, "any": None}[masked],
        page=page,
        page_size=page_size,
    )
    return RunList(
        total=result.total,
        page=page,
        page_size=page_size,
        items=[RunItem.model_validate(run) for run in result.items],
    )


@router.get("/runs/{run_id}", responses=_RUN_NOT_FOUND)
async def get_run(session: Session, run_id: int) -> RunDetail:
    """One run and its candidates: ranked ones by rank, or an unranked run's posters by design
    and place in it; then the rest."""
    run = await runs.get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    candidates = await runs.candidates_of(session, run_id)
    unranked = run.run_type == RUN_UNRANKED
    parts, copies, text_profile = await asyncio.to_thread(_from_folder, run.run_folder)
    sizes = await asyncio.to_thread(_poster_sizes, run.run_folder) if unranked else None
    policy = await text_profiles.resolve(session, run.movie_id)
    sorted_with = (run.text_policy or {}).get("extra_allowed")
    return RunDetail.build(
        run,
        candidates,
        blind=await feedback.blind_for(session, run),
        reviewed=await agreement.run_reviewed(session, run_id),
        parts=parts,
        text_profile=text_profile,
        extra_allowed=[str(p) for p in sorted_with] if isinstance(sorted_with, list) else [],
        policy_changed=run.text_policy is not None
        and not run.masked
        and not resort.is_current(run, policy),
        large=frozenset(
            c.id
            for c in candidates
            if c.sha256 is not None and _large_name(c.source_file) in copies
        ),
        sizes=sizes,
    )


def _large_name(source_file: str) -> str | None:
    try:
        return large.large_name(source_file)
    except large.LargeCopyError:
        return None


def _from_folder(
    run_folder: str,
) -> tuple[dict[str, list[runs.ScorePart]], frozenset[str], str | None]:
    """Blocking: what only the run's folder knows: the score parts, which large copies it
    holds, and the text profile its gate used. A folder that is gone gives none of them."""
    try:
        folder = runs.run_dir(run_folder)
    except runs.RunRecordError:
        return {}, frozenset(), None
    payload = runs.read_archive(folder)
    return (
        runs.score_parts_from(payload),
        large.available(run_folder),
        evidence.run_text_profile(payload),
    )


def _poster_sizes(run_folder: str) -> dict[str, tuple[int, int]]:
    """Blocking: each poster's size at its source, from an unranked run's record."""
    try:
        return runs.read_poster_sizes(runs.run_dir(run_folder))
    except runs.RunRecordError:
        return {}


def _image_response(
    run_folder: str, source_file: str, sha256: str, if_none_match: str | None
) -> FileResponse:
    """Blocking: the 500 px file the run downloaded, confined to the runs directory and
    checked against the hash its record certified."""
    root = settings.runs_dir
    boundary = boundary_for_roots({"runs": root}, access="read", purpose="runs")
    classified = boundary.classify(runs.run_dir(run_folder, root) / source_file, require_file=True)
    if len(classified.key.parts) != 2:
        raise FilesystemBoundaryError("a candidate's image is at the top of its run folder")

    def same_bytes(handle: BinaryIO) -> None:
        if hashlib.file_digest(handle, "sha256").hexdigest() != sha256:
            raise FilesystemBoundaryError("the file no longer matches its record")

    return file_response(
        boundary,
        classified,
        media_type=_MEDIA_TYPES.get(PurePosixPath(source_file).suffix.lower(), "image/jpeg"),
        etag=sha256,
        if_none_match=if_none_match,
        validator=same_bytes,
        cache_control="private, max-age=86400",
    )


@router.get(
    "/runs/{run_id}/candidates/{candidate_id}/image",
    response_class=FileResponse,
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "The 500 px file the run downloaded"},
        304: {"description": "Unchanged since the ETag the client holds"},
        404: {"description": "No such run or candidate, never downloaded, or the file is gone"},
    },
)
async def get_candidate_image(
    session: Session,
    run_id: int,
    candidate_id: int,
    if_none_match: Annotated[str | None, Header()] = None,
) -> FileResponse:
    """The 500 px image a run downloaded for one candidate."""
    run = await runs.get_run(session, run_id)
    candidate = await runs.get_candidate(session, run_id, candidate_id) if run else None
    if run is None or candidate is None or candidate.sha256 is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such image")
    try:
        return await asyncio.to_thread(
            _image_response, run.run_folder, candidate.source_file, candidate.sha256, if_none_match
        )
    except (runs.RunRecordError, FilesystemBoundaryError, OSError) as exc:
        logger.warning(
            "API | image of candidate %s unavailable: %s", candidate_id, type(exc).__name__
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="the image is gone or changed"
        ) from exc


_UNREADABLE = "Run record unreadable"
_NOT_IN_RECORD = "Poster not in the run record"


def _explain(
    run_folder: str, source_file: str, reason: str | None, rank: int | None
) -> evidence.Explanation:
    """Blocking: one candidate explained from its run's archive. An archive that is gone,
    damaged, or without the candidate's row gives what the database row alone says."""
    try:
        payload = json.loads(
            (runs.run_dir(run_folder) / runs.RUN_ARCHIVE).read_text(encoding="utf-8")
        )
    except (runs.RunRecordError, OSError, ValueError) as exc:
        logger.info("API | run archive %s unreadable: %s", run_folder, type(exc).__name__)
        return evidence.unreadable(reason, rank, _UNREADABLE)
    row = evidence.find_row(payload, source_file)
    if row is None:
        return evidence.unreadable(reason, rank, _NOT_IN_RECORD)
    config = payload.get("config") if isinstance(payload, dict) else None
    mode = payload.get("personalization_mode") if isinstance(payload, dict) else None
    return evidence.explain(
        row,
        config if isinstance(config, dict) else None,
        mode=mode if isinstance(mode, str) else None,
        title=evidence.gate_title(payload),
    )


def _frame(run_folder: str, source_file: str) -> tuple[int, int] | None:
    """Blocking: the width and height of a candidate's 500 px file, from its header, read
    inside the runs directory; ``None`` when it is gone or is not a picture."""
    root = settings.runs_dir
    try:
        boundary = boundary_for_roots({"runs": root}, access="read", purpose="runs")
        classified = boundary.classify(
            runs.run_dir(run_folder, root) / source_file, require_file=True
        )
        if len(classified.key.parts) != 2:
            return None
        with os.fdopen(boundary.open_read(classified), "rb") as handle, Image.open(handle) as image:
            width, height = image.size
    except (
        runs.RunRecordError,
        FilesystemBoundaryError,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ):
        return None
    return (width, height) if width > 0 and height > 0 else None


@router.get(
    "/runs/{run_id}/candidates/{candidate_id}/evidence",
    responses={
        404: {"description": "No such run, or the candidate is not one of its candidates"},
        409: {"description": "The run is unranked: nothing was checked"},
    },
)
async def get_candidate_evidence(
    session: Session, run_id: int, candidate_id: int
) -> CandidateEvidence:
    """Why one candidate was ranked or removed, from its run's record: the reason, the
    run's own numbers, and what the reader read where. A record that cannot be read gives
    the reason alone, never an error."""
    run = await runs.get_run(session, run_id)
    candidate = await runs.get_candidate(session, run_id, candidate_id) if run else None
    if run is None or candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poster not found")
    if run.run_type == RUN_UNRANKED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Not available: {resort.UNRANKED}"
        )
    found = await asyncio.to_thread(
        _explain, run.run_folder, candidate.source_file, candidate.rejection_reason, candidate.rank
    )
    frame = (
        await asyncio.to_thread(_frame, run.run_folder, candidate.source_file)
        if candidate.sha256 is not None
        else None
    )
    same_as = None
    if found.same_as is not None:
        same_as = await session.scalar(
            select(RunCandidate.id).where(
                RunCandidate.run_id == run_id, RunCandidate.source_file == found.same_as
            )
        )
    return CandidateEvidence.build(
        candidate_id,
        found,
        frame=frame,
        same_as=same_as,
        provider=candidate.provider,
        meta=candidate.provider_meta,
    )


def _large_response(run_folder: str, source_file: str, if_none_match: str | None) -> FileResponse:
    """Blocking: a candidate's large copy, confined to its run folder's ``large`` folder."""
    root = settings.runs_dir
    boundary = boundary_for_roots({"runs": root}, access="read", purpose="runs")
    classified = boundary.classify(
        large.large_path(run_folder, source_file, root), require_file=True
    )
    if len(classified.key.parts) != 3:
        raise FilesystemBoundaryError("a large copy is in its run folder's large folder")
    return file_response(
        boundary,
        classified,
        media_type=large.MEDIA_TYPE,
        if_none_match=if_none_match,
        cache_control="private, max-age=86400",
    )


@router.get(
    "/runs/{run_id}/candidates/{candidate_id}/image/large",
    response_class=FileResponse,
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "A copy up to 1500 px wide"},
        304: {"description": "Unchanged since the ETag the client holds"},
        404: {"description": "No such run or candidate, or the run kept no large copy of it"},
    },
)
async def get_candidate_large_image(
    session: Session,
    run_id: int,
    candidate_id: int,
    if_none_match: Annotated[str | None, Header()] = None,
) -> FileResponse:
    """The large copy a run kept of one ranked candidate, for looking at it closely."""
    run = await runs.get_run(session, run_id)
    candidate = await runs.get_candidate(session, run_id, candidate_id) if run else None
    if run is None or candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such image")
    try:
        return await asyncio.to_thread(
            _large_response, run.run_folder, candidate.source_file, if_none_match
        )
    except (runs.RunRecordError, large.LargeCopyError, FilesystemBoundaryError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="the run kept no large copy"
        ) from exc


LARGE_TIME_LIMIT_S = 60.0
"""For one large copy fetched while the owner waits."""

_large_locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()
"""One lock per candidate whose large copy is being fetched, so a second request for it waits
for the first instead of fetching it again; an entry goes when nobody holds it."""


@router.post(
    "/runs/{run_id}/candidates/{candidate_id}/large",
    responses={
        404: {"description": "No such run or candidate, or the run's folder is gone"},
        409: {
            "description": "The run is ranked or not completed, it does not show the poster, or "
            "the source did not send it"
        },
    },
)
async def fetch_candidate_large_image(
    session: Session, run_id: int, candidate_id: int
) -> LargeCopy:
    """Fetch the large copy (at most 1500 px wide) of a poster an unranked run shows from the
    poster's own source, keep it in the run's folder, and answer once it is there; at once
    when it already is. ``GET …/image/large`` then serves it."""
    run = await runs.get_run(session, run_id)
    candidate = await runs.get_candidate(session, run_id, candidate_id) if run else None
    if run is None or candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poster not found")
    if run.run_type != RUN_UNRANKED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Large copy: Only available for an unranked run",
        )
    if run.state != RUN_COMPLETED or candidate.sha256 is None or not runs.is_shown(candidate):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Large copy: The run shows no such poster"
        )
    folder = run.run_folder
    source = SourceRef(
        candidate.source_file,
        candidate.provider,
        candidate.provider_ref,
        dict(candidate.provider_meta or {}),
    )
    proxy = await proxy_settings.current(session)
    # The download may take a while; the connection goes back to the pool first.
    await session.commit()
    if not await asyncio.to_thread(lambda: runs.run_dir(folder).is_dir()):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run folder not found")
    async with _large_locks.setdefault(candidate_id, asyncio.Lock()):
        copies = await large.fetch_large(
            folder, [source], proxy=proxy, time_limit_s=LARGE_TIME_LIMIT_S
        )
    if copies.failed:
        logger.warning(
            "API | no large copy of candidate %s: %s", candidate_id, *copies.failed.values()
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Large copy not fetched: The source did not send the poster",
        )
    return LargeCopy(large_image_url=f"/api/runs/{run_id}/candidates/{candidate_id}/image/large")


@router.post(
    "/runs/{run_id}/deploy",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"description": "The same request is the movie's newest write and still queued"},
        404: {"description": "No such run, or the candidate is not one of its candidates"},
        409: {
            "description": "The candidate cannot be deployed (run not completed, never "
            "downloaded, no pick)"
        },
    },
)
async def queue_deploy(
    session: Session, run_id: int, response: Response, request: DeployRequest | None = None
) -> JobItem:
    """Queue the owner's deploy of a candidate of this run: the pick unless one is named."""
    run = await runs.get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    candidate_id = request.candidate_id if request is not None else None
    if candidate_id is None:
        pick = await runs.pick_of(session, run_id)
        if pick is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="The run has no top pick"
            )
        candidate_id = pick.id
    elif await runs.get_candidate(session, run_id, candidate_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poster not in this run")
    try:
        job, created = await enqueue_deploy(session, candidate_id)
    except WriteRefusedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    _accepted(response, created)
    return await job_item(session, job)


@router.post(
    "/runs/{run_id}/resort",
    responses={
        **_RUN_NOT_FOUND,
        409: {"description": "The run cannot be re-sorted; the detail says why"},
    },
)
async def resort_run(session: Session, run_id: int) -> Resorted:
    """Re-sort a run awaiting review with its movie's text policy now, from what the run
    recorded: no reader, no GPU. 409 with the reason when it cannot be."""
    run = await runs.get_run(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.run_type == RUN_UNRANKED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Not sorted: {resort.UNRANKED}"
        )
    review = await resort.review_run(session, run.movie_id)
    if review is None or review.id != run.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a run awaiting review can be re-sorted",
        )
    policy = await text_profiles.resolve(session, run.movie_id)
    being_run = run.movie_id in await movies_being_run(session)
    try:
        done = await resort.resort_run(session, run, policy, being_run=being_run)
    except resort.ResortRefusedError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    large_job = await enqueue_large(session, run.id, run.run_folder, done.newly_ranked)
    await session.commit()
    return Resorted(
        run_id=run.id,
        ranked_before=done.ranked_before,
        ranked_after=done.ranked_after,
        large_job_id=large_job.id if large_job is not None else None,
    )
