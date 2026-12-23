"""Deployments: the audit of every write to a movie folder, and restoring one. Every route
needs the API key."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response, status

from marquee.api.files import etag_matches
from marquee.api.routes.jobs import job_item
from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.library import ThumbnailWidth
from marquee.api.schemas.runs import DeploymentItem, DeploymentList
from marquee.api.sessions import Session
from marquee.artwork import backup, deploy, thumbnails
from marquee.db.models import Deployment
from marquee.jobs.handlers.poster_write import WriteRefusedError, enqueue_restore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/deployments", tags=["deployments"])


def _backup_bytes(backup_file: str, sha256: str) -> bytes:
    """Blocking: read a deployment's backed-up poster and verify its SHA-256."""
    data = backup.read_only(backup_file)
    if data is None:
        raise backup.BackupError(f"backup {backup_file} is missing")
    if backup.sha256_of(data) != sha256:
        raise backup.BackupError(f"backup {backup_file} does not match its recorded hash")
    return data


def _backup_thumbnail(backup_file: str, sha256: str, width: int) -> bytes:
    """Blocking: cached thumbnail of a backed-up poster, or a new one made and stored."""
    data = thumbnails.cached(sha256, width)
    if data is None:
        data = thumbnails.make(_backup_bytes(backup_file, sha256), width)
        thumbnails.store(sha256, width, data)
    return data


@router.get("")
async def list_deployments(
    session: Session,
    movie_id: int | None = None,
    page: Annotated[int, Query(ge=1, description="Page number, from 1")] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> DeploymentList:
    """Every write Marquee made to a movie folder, newest first."""
    result = await deploy.list_deployments(
        session, movie_id=movie_id, page=page, page_size=page_size
    )
    return DeploymentList(
        total=result.total,
        page=page,
        page_size=page_size,
        items=[DeploymentItem.build(row) for row in result.items],
    )


@router.get(
    "/{deployment_id}/backup",
    response_class=Response,
    responses={
        200: {
            "content": {"image/jpeg": {}},
            "description": "The backed-up previous poster, or a JPEG thumbnail of it",
        },
        304: {"description": "Unchanged since the ETag the client holds"},
        404: {"description": "No such deployment, no backup, or the backup is gone or changed"},
        409: {"description": "A thumbnail was asked for and the backup does not decode"},
    },
)
async def get_backup_image(
    session: Session,
    deployment_id: int,
    width: Annotated[
        ThumbnailWidth | None,
        Query(description="A thumbnail this wide (never enlarged); the backup itself without"),
    ] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """The poster backed up before this deployment, or a JPEG thumbnail of it."""
    row = await session.get(Deployment, deployment_id)
    if row is None or not row.backup_file or not row.previous_sha256:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no backup poster")
    sha256 = row.previous_sha256
    etag = f'"{sha256}"' if width is None else f'"{sha256}-{int(width)}"'
    headers = {"etag": etag, "cache-control": "private, max-age=86400"}
    if if_none_match is not None and etag_matches(if_none_match, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    try:
        if width is None:
            data = await asyncio.to_thread(_backup_bytes, row.backup_file, sha256)
        else:
            data = await asyncio.to_thread(_backup_thumbnail, row.backup_file, sha256, int(width))
        return Response(content=data, media_type="image/jpeg", headers=headers)
    except thumbnails.ThumbnailError as exc:
        logger.warning(
            "API | thumbnail of deployment %s backup: the image does not decode", deployment_id
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="the backup image does not decode"
        ) from exc
    except (backup.BackupError, OSError) as exc:
        logger.warning(
            "API | backup of deployment %s unavailable: %s", deployment_id, type(exc).__name__
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="the backup is gone or changed"
        ) from exc


@router.post(
    "/{deployment_id}/restore",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"description": "The same request is the movie's newest write and still queued"},
        404: {"description": "No such deployment"},
        409: {"description": "The deployment cannot be restored"},
    },
)
async def queue_restore(session: Session, deployment_id: int, response: Response) -> JobItem:
    """Queue a restore that puts back what was in the folder before this deployment (any
    deployment of a movie, not only the newest)."""
    if await session.get(Deployment, deployment_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    try:
        job, created = await enqueue_restore(session, deployment_id)
    except WriteRefusedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not created:
        response.status_code = status.HTTP_200_OK
    return await job_item(session, job)
