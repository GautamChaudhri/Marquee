"""Jump start: from no taste profile to the first one, by choosing posters in unranked runs.
Needs a credential, unless developer mode is on."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from marquee.api.schemas.jump_start import JumpStartFinish, JumpStartRequest, JumpStartStatus
from marquee.api.sessions import Session
from marquee.jobs import jump_start

router = APIRouter(tags=["jump start"])

REFUSED = {409: {"description": "Not possible now; the detail says why"}}


def _refused(exc: jump_start.JumpStartRefusedError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/jump-start")
async def get_jump_start(session: Session) -> JumpStartStatus:
    """Where jump start stands: how many posters were chosen of how many, and what holds it
    up, if anything does. Reads only."""
    return JumpStartStatus.model_validate(await jump_start.status(session))


@router.post(
    "/jump-start/start",
    responses={
        **REFUSED,
        422: {"description": "The library holds posters, and `hand_picked` was not answered"},
    },
)
async def start_jump_start(session: Session, body: JumpStartRequest) -> JumpStartStatus:
    """Start jump start, or start it again where it stopped. Run type becomes unranked, and
    runs of random movies are queued. With `hand_picked` true, the library's posters become
    training posters first. Safe to repeat: a library read that failed is queued again."""
    try:
        found = await jump_start.start(session, body.hand_picked)
    except jump_start.AnswerRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except jump_start.JumpStartRefusedError as exc:
        raise _refused(exc) from exc
    return JumpStartStatus.model_validate(found)


@router.post("/jump-start/stop", responses=REFUSED)
async def stop_jump_start(session: Session) -> JumpStartStatus:
    """Stop jump start before the profile is built. The runs it queued, and a queued read of
    the library, are canceled; what is running finishes, and the runs awaiting review stay.
    Liked posters keep counting."""
    try:
        return JumpStartStatus.model_validate(await jump_start.stop(session))
    except jump_start.JumpStartRefusedError as exc:
        raise _refused(exc) from exc


@router.post("/jump-start/finish", responses=REFUSED)
async def finish_jump_start(session: Session, body: JumpStartFinish) -> JumpStartStatus:
    """Save the run type chosen once the profile is built, and end jump start."""
    try:
        return JumpStartStatus.model_validate(await jump_start.finish(session, body.run_type))
    except jump_start.JumpStartRefusedError as exc:
        raise _refused(exc) from exc
