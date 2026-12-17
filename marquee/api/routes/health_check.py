"""The System tab's health check. Needs the API key. The keyless ``/health/live`` and
``/health/ready`` are another router and stay as they are."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request, Response, status

from marquee.api import health_check
from marquee.api.schemas.health_check import HealthCheckItem, HealthCheckLatest
from marquee.api.sessions import Session

router = APIRouter(tags=["system"])


def _item(found: health_check.View) -> HealthCheckItem:
    return HealthCheckItem(**{**asdict(found), "rows": [asdict(row) for row in found.rows]})


@router.get("/health/check")
async def get_health_check(session: Session) -> HealthCheckLatest:
    """The last health check, with its time; none before the first. Opening the page starts
    nothing."""
    row = await health_check.latest(session)
    found = await health_check.view(session, row) if row is not None else None
    await session.commit()
    return HealthCheckLatest(check=_item(found) if found is not None else None)


@router.post("/health/check", status_code=status.HTTP_202_ACCEPTED)
async def post_health_check(
    request: Request, response: Response, session: Session
) -> HealthCheckItem:
    """Start a health check: the API's checks here, the ones that touch CUDA as a job in the
    worker. 200 with the running one when one runs."""
    row, created = await health_check.start(request.app.state.sessions, session)
    if not created:
        response.status_code = status.HTTP_200_OK
    found = await health_check.view(session, row)
    await session.commit()
    return _item(found)
