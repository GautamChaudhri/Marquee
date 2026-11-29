"""The taste map: read it, and queue a build. Both need the API key, like every route."""

from __future__ import annotations

import hashlib
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Response, status

from marquee.api.files import etag_matches
from marquee.api.routes.jobs import job_item
from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.taste_map import (
    MapEvaluation,
    MapGroup,
    MapLanding,
    MapMeasures,
    MapNeighbour,
    MapPoint,
    MapRequest,
    TasteMap,
)
from marquee.api.sessions import Session
from marquee.jobs.handlers.taste_map import add_map
from marquee.taste import map_view, rebuild
from marquee.taste.map import MIN_ROWS

router = APIRouter(tags=["taste map"])

_CACHE = "private, no-cache"


async def _answer(session: Session) -> TasteMap:
    view = await map_view.read(session)
    return TasteMap(
        state=view.state,
        current=view.current,
        job=await job_item(session, view.job) if view.job is not None else None,
        method=view.method,  # type: ignore[arg-type]
        fallback=view.fallback,
        built_at=view.built_at,
        profile_id=view.profile_id,
        left_out=view.left_out,
        points=[
            MapPoint(
                exemplar_id=p.exemplar_id,
                movie_id=p.movie_id,
                title=p.title,
                year=p.year,
                genres=p.genres,
                liked=p.liked,
                source=p.source,  # type: ignore[arg-type]
                event_id=p.event_id,
                state=p.state,  # type: ignore[arg-type]
                ended_by_event_id=p.ended_by_event_id,
                image_url=f"/api/taste/exemplars/{p.exemplar_id}/image",
                pos2=list(p.pos2),
                pos3=list(p.pos3),
                group=p.group,
                measures=MapMeasures.model_validate(p.measures),
                nearest=[MapNeighbour(exemplar_id=e, similarity=s) for e, s in p.nearest],
                landing=(
                    MapLanding(
                        outcome=p.landing.outcome,  # type: ignore[arg-type]
                        card=p.landing.card,
                        same_design=p.landing.same_design,
                    )
                    if p.landing is not None
                    else None
                ),
            )
            for p in view.points
        ],
        groups=[MapGroup(id=g.id, name=g.name, size=g.size) for g in view.groups],
        evaluation=(
            MapEvaluation(id=view.evaluation_id, finished_at=view.evaluation_finished_at)
            if view.evaluation_id is not None
            else None
        ),
    )


@router.get(
    "/taste/map",
    responses={304: {"description": "Unchanged since the ETag the client holds"}},
)
async def get_taste_map(
    session: Session,
    response: Response,
    if_none_match: Annotated[str | None, Header()] = None,
) -> TasteMap:
    """The taste map of the active profile, joined to the movies and the newest blind
    evaluation. It only reads: it never builds a map and never queues one."""
    answer = await _answer(session)
    etag = f'"{hashlib.sha256(answer.model_dump_json().encode()).hexdigest()[:32]}"'
    if if_none_match is not None and etag_matches(if_none_match, etag):
        return Response(  # type: ignore[return-value]
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={"etag": etag, "cache-control": _CACHE},
        )
    response.headers["etag"] = etag
    response.headers["cache-control"] = _CACHE
    return answer


@router.post(
    "/taste/map",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"description": "A build of this profile was already queued or running; that job"},
        409: {"description": "No active profile, or too few posters for a map"},
    },
)
async def queue_taste_map(
    session: Session, response: Response, request: MapRequest | None = None
) -> JobItem:
    """Queue a build of the active profile's map. With ``fresh`` it is drawn again from
    scratch."""
    active = await rebuild.active_profile(session)
    if active is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="there is no active taste profile"
        )
    if active.positives + active.negatives < MIN_ROWS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"a map needs at least {MIN_ROWS} posters in the taste profile",
        )
    job, created = await add_map(
        session, active.sha256, fresh=request.fresh if request is not None else False
    )
    await session.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    return await job_item(session, job)
