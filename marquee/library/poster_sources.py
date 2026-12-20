"""Which poster sources a run asks besides TMDB, and with what.

Two switches on the Settings page (``provider_fanart_enabled``, ``provider_mediux_enabled``,
in :mod:`marquee.library.app_settings`) and fanart.tv's stored keys decide it, read when a
run is queued to the GPU child. What comes out is a plain dict that travels through the
child's pipe only, like TMDB's token: never into a stored payload or a log.

A blind evaluation records the two switches when it is queued (beside its engine values),
and its runs use what it recorded; an evaluation recorded before poster sources ran with
TMDB alone.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from marquee.library import app_settings, connections

FANART = "fanart"
MEDIUX = "mediux"
SWITCHES = {FANART: "provider_fanart_enabled", MEDIUX: "provider_mediux_enabled"}

OFF = "Off in Settings"
NO_KEY = "No project key"
KEY_UNREADABLE = "Key unreadable: enter it again"
RECORDED_OFF = "Off for this evaluation"


async def switches(session: AsyncSession) -> dict[str, bool]:
    """Each optional source's switch as saved now."""
    return {name: bool(await app_settings.read(session, key)) for name, key in SWITCHES.items()}


def recorded_switches(engine: dict[str, Any] | None) -> dict[str, bool]:
    """The switches an evaluation recorded; none recorded means TMDB alone."""
    recorded = (engine or {}).get("sources")
    if not isinstance(recorded, dict):
        return dict.fromkeys(SWITCHES, False)
    return {name: recorded.get(name) is True for name in SWITCHES}


async def run_payload(session: AsyncSession, on: dict[str, bool]) -> dict[str, Any]:
    """What the GPU child is told about each optional source: ``{"enabled": True, ...keys}``
    or ``{"enabled": False, "reason": ...}``. Secrets are in it; it goes through the pipe
    only."""
    fanart: dict[str, Any]
    if not on.get(FANART):
        fanart = {"enabled": False, "reason": OFF}
    else:
        try:
            keys = await connections.resolve_fanart_keys(session)
        except connections.UnreadableError:
            keys = None
            fanart = {"enabled": False, "reason": KEY_UNREADABLE}
        else:
            fanart = (
                {"enabled": True, "api_key": keys.project_key, "client_key": keys.personal_key}
                if keys is not None
                else {"enabled": False, "reason": NO_KEY}
            )
    mediux: dict[str, Any] = {"enabled": True} if on.get(MEDIUX) else {"enabled": False}
    if not on.get(MEDIUX):
        mediux["reason"] = OFF
    return {FANART: fanart, MEDIUX: mediux}


def describe(on: dict[str, bool]) -> list[str]:
    """The sources a run with these switches asks, TMDB first."""
    return ["tmdb", *(name for name in SWITCHES if on.get(name))]
