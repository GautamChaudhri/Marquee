from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.db.engine import create_session_factory
from marquee.db.models.connection import Connection
from marquee.fs.secrets import SecretCipher, hint_of
from marquee.library import app_settings, poster_sources

pytestmark = pytest.mark.db

PROJECT = "test-fanart-project-key-1111"
PERSONAL = "test-fanart-personal-key-2222"


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


async def _fanart(session: AsyncSession, personal: str | None = None) -> None:
    cipher = SecretCipher.from_key_file()
    session.add(
        Connection(
            kind="fanart",
            name="fanart.tv",
            secret=cipher.encrypt(PROJECT),
            secret_hint=hint_of(PROJECT),
            extra_secret=cipher.encrypt(personal) if personal else None,
            extra_secret_hint=hint_of(personal) if personal else "",
        )
    )
    await session.commit()


async def test_both_sources_are_on_by_default_and_fanart_waits_for_its_key(
    session: AsyncSession,
) -> None:
    on = await poster_sources.switches(session)
    assert on == {"fanart": True, "mediux": True}
    assert await poster_sources.run_payload(session, on) == {
        "fanart": {"enabled": False, "reason": "No project key"},
        "mediux": {"enabled": True},
    }


async def test_fanart_with_keys_and_mediux_switched_off(session: AsyncSession) -> None:
    await _fanart(session, PERSONAL)
    await app_settings.save(session, {"provider_mediux_enabled": False})
    on = await poster_sources.switches(session)
    payload = await poster_sources.run_payload(session, on)
    assert payload["fanart"] == {"enabled": True, "api_key": PROJECT, "client_key": PERSONAL}
    assert payload["mediux"] == {"enabled": False, "reason": "Off in Settings"}
    off = await poster_sources.run_payload(session, {"fanart": False, "mediux": False})
    assert off["fanart"] == {"enabled": False, "reason": "Off in Settings"}


def test_an_evaluation_uses_the_switches_it_recorded() -> None:
    recorded = {"fields": {}, "sources": {"fanart": True, "mediux": False}}
    assert poster_sources.recorded_switches(recorded) == {"fanart": True, "mediux": False}
    # One recorded before poster sources ran with TMDB alone.
    assert poster_sources.recorded_switches({"fields": {}}) == {"fanart": False, "mediux": False}
    assert poster_sources.recorded_switches(None) == {"fanart": False, "mediux": False}
