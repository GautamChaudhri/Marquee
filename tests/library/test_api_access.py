"""The API key in the database, and the sessions signed in with it."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import ApiKey, AuthSession
from marquee.library import api_access

pytestmark = pytest.mark.db

ENV_KEY = "an-environment-key-value"


@pytest.fixture
def no_env_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "API_KEY", None)


@pytest.fixture
def env_key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "API_KEY", SecretStr(ENV_KEY))
    return ENV_KEY


async def _row(db_session: AsyncSession) -> ApiKey:
    row = await db_session.get(ApiKey, 1, populate_existing=True)
    assert row is not None
    return row


async def test_the_first_key_is_the_environments_and_then_the_environment_is_not_read(
    db_session: AsyncSession,
    env_key: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="marquee.library.api_access"):
        assert await api_access.ensure_key(db_session) == env_key
    assert "imported from API_KEY" in caplog.text
    assert env_key not in caplog.text
    row = await _row(db_session)
    assert row.origin == "environment"
    assert env_key.encode() not in row.secret
    assert row.secret_hint == env_key[-4:]
    # A changed environment line is a starting value only.
    monkeypatch.setattr(settings, "API_KEY", SecretStr("a-later-environment-key"))
    assert await api_access.ensure_key(db_session) == env_key
    assert await api_access.hint(db_session) == env_key[-4:]


async def test_without_an_environment_key_one_is_generated_and_never_logged(
    db_session: AsyncSession, no_env_key: None, caplog: pytest.LogCaptureFixture
) -> None:
    assert await api_access.hint(db_session) == ""
    with caplog.at_level(logging.INFO, logger="marquee.library.api_access"):
        key = await api_access.ensure_key(db_session)
    # 32 random bytes, URL-safe.
    assert len(key) == 43
    assert key not in caplog.text
    assert "Read it with: marquee api-key show" in caplog.text
    assert (await _row(db_session)).origin == "generated"
    # Every scrubber blanks it from now on.
    assert key in settings.secret_values()


async def test_two_processes_starting_together_end_with_one_key(
    db_engine: AsyncEngine, no_env_key: None, caplog: pytest.LogCaptureFixture
) -> None:
    factory = create_session_factory(db_engine)

    async def start() -> str:
        async with factory() as session:
            return await api_access.ensure_key(session)

    with caplog.at_level(logging.WARNING, logger="marquee.library.api_access"):
        keys = await asyncio.gather(*(start() for _ in range(6)))
    assert len(set(keys)) == 1
    # Only the process whose key was stored says so.
    assert caplog.text.count("a new key was generated") == 1
    async with factory() as session:
        assert len((await session.scalars(select(ApiKey))).all()) == 1


async def test_a_replaced_key_file_makes_the_key_unreadable_until_regenerated(
    db_session: AsyncSession, env_key: str
) -> None:
    await api_access.ensure_key(db_session)
    settings.connections_key_path.unlink()
    with pytest.raises(api_access.KeyUnavailableError, match="marquee api-key regenerate"):
        await api_access.ensure_key(db_session)
    # Regenerating needs no old key.
    key = await api_access.regenerate(db_session)
    assert await api_access.ensure_key(db_session) == key


async def test_a_session_is_a_random_token_of_which_only_the_digest_is_kept(
    db_session: AsyncSession,
) -> None:
    now = datetime(2026, 12, 20, 12, tzinfo=UTC)
    token, expires = await api_access.create_session(db_session, now=now)
    other, _ = await api_access.create_session(db_session, now=now)
    assert token != other
    assert token.startswith("mqs_")
    assert len(token) == len("mqs_") + 43
    assert expires == now + timedelta(days=30)
    rows = (await db_session.scalars(select(AuthSession))).all()
    assert {row.token_sha256 for row in rows} == {
        api_access.digest(token),
        api_access.digest(other),
    }
    assert await api_access.session_valid(db_session, token, now=now + timedelta(days=29))
    assert not await api_access.session_valid(db_session, token, now=now + timedelta(days=30))
    assert not await api_access.session_valid(db_session, token[:-1] + "x", now=now)
    assert not await api_access.session_valid(db_session, token.removeprefix("mqs_"), now=now)


async def test_making_a_session_deletes_the_expired_ones(db_session: AsyncSession) -> None:
    start = datetime(2026, 11, 1, tzinfo=UTC)
    old, _ = await api_access.create_session(db_session, now=start)
    await api_access.create_session(db_session, now=start + timedelta(days=31))
    digests = {row.token_sha256 for row in (await db_session.scalars(select(AuthSession))).all()}
    assert api_access.digest(old) not in digests
    assert len(digests) == 1


async def test_signing_out_ends_only_that_session(db_session: AsyncSession) -> None:
    mine, _ = await api_access.create_session(db_session)
    other, _ = await api_access.create_session(db_session)
    assert await api_access.end_session(db_session, mine)
    assert not await api_access.end_session(db_session, mine)
    assert not await api_access.session_valid(db_session, mine)
    assert await api_access.session_valid(db_session, other)


async def test_regenerating_signs_out_every_session_but_the_one_kept(
    db_session: AsyncSession, env_key: str
) -> None:
    await api_access.ensure_key(db_session)
    kept, _ = await api_access.create_session(db_session)
    others = [(await api_access.create_session(db_session))[0] for _ in range(3)]
    key = await api_access.regenerate(db_session, keep=api_access.digest(kept))
    assert key != env_key
    assert await api_access.ensure_key(db_session) == key
    assert (await _row(db_session)).origin == "regenerated"
    assert await api_access.session_valid(db_session, kept)
    for token in others:
        assert not await api_access.session_valid(db_session, token)
    # Without one to keep, every session ends.
    await api_access.regenerate(db_session)
    assert not await api_access.session_valid(db_session, kept)


def test_key_comparison_hashes_both_sides() -> None:
    assert api_access.key_matches("same", "same")
    assert not api_access.key_matches("same", "same ")
    assert not api_access.key_matches("", "x")


async def test_looking_for_a_stored_key_never_stores_one(
    db_engine: AsyncEngine, database_url: str, no_env_key: None
) -> None:
    assert await api_access.stored_with_own_engine(database_url) is False
    assert await api_access.stored_with_own_engine(database_url) is False
    await api_access.show_with_own_engine(database_url)
    assert await api_access.stored_with_own_engine(database_url) is True
