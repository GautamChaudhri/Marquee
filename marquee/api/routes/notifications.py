"""The Settings page's Notifications tab. Needs the API key.

No answer, log line, or error holds a destination's address: only its last four
characters. A test sends one message at once, at most one a kind every few seconds; saving
an address sends nothing.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api.schemas.notifications import (
    NotificationAddress,
    NotificationEvents,
    NotificationEventsUpdate,
    NotificationSample,
    NotificationsInfo,
    NotificationTargetItem,
    NotificationTestRequest,
    NotificationTestResult,
    TargetKind,
)
from marquee.api.sessions import Session
from marquee.fs.secrets import SecretUnreadableError
from marquee.integrations.notify import client
from marquee.library import app_settings, notifications, proxy_settings
from marquee.library import notification_settings as switches

router = APIRouter(tags=["settings"])

TEST_SPACING_S = 5.0
_last_test: dict[str, float] = {}


async def _info(session: AsyncSession) -> NotificationsInfo:
    events = await switches.read_all(session)
    rows = {row.kind: row for row in await notifications.targets(session)}
    items = []
    for kind in client.KINDS:
        row = rows.get(kind)
        items.append(
            NotificationTargetItem(
                kind=kind,  # type: ignore[arg-type]
                set=row is not None,
                hint=(row.hint or None) if row is not None else None,
                readable=notifications.readable(row) if row is not None else True,
                last_at=row.last_at if row is not None else None,
                last_outcome=row.last_outcome if row is not None else None,
            )
        )
    await session.commit()
    return NotificationsInfo(
        events=NotificationEvents(**events),
        defaults=NotificationEvents(**switches.DEFAULTS),
        targets=items,
        samples={
            event: NotificationSample(tone=text.tone, title=text.title, body=text.body)  # type: ignore[arg-type]
            for event, text in notifications.samples().items()
        },
    )


@router.get("/notifications")
async def get_notifications(session: Session) -> NotificationsInfo:
    """The seven switches and their defaults; for each destination whether it is set, its
    hint, and the last attempt's time and outcome; and one sample message an event."""
    return await _info(session)


@router.put("/notifications/events")
async def put_notification_events(
    body: NotificationEventsUpdate, session: Session
) -> NotificationsInfo:
    """Save any subset of the switches, all or nothing."""
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    try:
        await switches.save(session, changes)
    except app_settings.SettingError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return await _info(session)


@router.post("/notifications/targets/{kind}/test")
async def post_notification_test(
    kind: TargetKind, body: NotificationTestRequest, session: Session
) -> NotificationTestResult:
    """Send one test message to the typed address, or to the stored one when none is
    given. 429 when the last test of this kind was a moment ago."""
    now = time.monotonic()
    if now - _last_test.get(kind, -TEST_SPACING_S) < TEST_SPACING_S:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "A test was sent a moment ago; try again shortly"
        )
    row = await notifications.target(session, kind)
    if body.address is not None and body.address.strip():
        try:
            address = client.check_address(kind, body.address)
        except client.AddressError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        stored = False
    else:
        if row is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "No address is set")
        try:
            address = notifications.reveal(row)
        except SecretUnreadableError as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{notifications.ADDRESS_UNREADABLE}: enter it again"
            ) from exc
        stored = True
    _last_test[kind] = now
    delivery = await notifications.send_test(
        kind, address, proxy=await proxy_settings.current(session)
    )
    if stored and row is not None:
        row.last_at = datetime.now(UTC)
        row.last_outcome = delivery.outcome
    await session.commit()
    return NotificationTestResult(delivered=delivery.delivered, outcome=delivery.outcome)


@router.put("/notifications/targets/{kind}")
async def put_notification_target(
    kind: TargetKind, body: NotificationAddress, session: Session
) -> NotificationsInfo:
    """Store the address, encrypted, after checking its shape again. Sends nothing."""
    try:
        await notifications.save_target(session, kind, body.address)
    except client.AddressError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return await _info(session)


@router.delete("/notifications/targets/{kind}")
async def delete_notification_target(kind: TargetKind, session: Session) -> NotificationsInfo:
    """Forget the address, and its messages not yet sent. 404 when none is set."""
    if not await notifications.remove_target(session, kind):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No address is set")
    return await _info(session)
