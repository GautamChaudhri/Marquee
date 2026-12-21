"""The API key and the sessions signed in with it.

The key lives in the database, encrypted with the key file in the data directory
(:mod:`marquee.fs.secrets`). The first process to need it (the API at its start, or
``marquee api-key show``) stores it: ``API_KEY`` from the environment when that is set,
otherwise a new random one. Two processes doing that at once end with one key: the insert
does nothing when the row exists, and both read the row that won. After that the
environment's ``API_KEY`` is not read again.

A session is what a browser holds after signing in with the key: a random token of 32
bytes behind the prefix :data:`SESSION_PREFIX`, handed out once. Only its SHA-256 is
stored. A session lasts :data:`SESSION_LIFETIME` and is not extended by use.

Nothing here logs the key or a token, and every key read or made is remembered for the
scrubbers (:func:`marquee.config.remember_secret`).
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import remember_secret, settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import ApiKey, AuthSession
from marquee.db.models.auth import (
    API_KEY_ROW,
    ORIGIN_ENVIRONMENT,
    ORIGIN_GENERATED,
    ORIGIN_REGENERATED,
)
from marquee.fs.secrets import SecretCipher, SecretUnreadableError, hint_of

logger = logging.getLogger(__name__)

SESSION_PREFIX = "mqs_"
SESSION_LIFETIME = timedelta(days=30)
# Bytes of randomness in a generated key and in a session token.
TOKEN_BYTES = 32
# The longest key or token a request may present; anything longer is wrong without a lookup.
MAX_PRESENTED = 512

UNREADABLE = (
    "The stored API key cannot be decrypted: the key file in the data folder was lost or "
    "replaced. Make a new key with: marquee api-key regenerate"
)


class KeyUnavailableError(Exception):
    """The stored key cannot be decrypted."""


def digest(value: str) -> bytes:
    """The SHA-256 of ``value``: what a session row keeps, and what key comparisons compare,
    so a comparison takes the same time whatever the lengths."""
    return hashlib.sha256(value.encode("utf-8")).digest()


def key_matches(presented: str, key: str) -> bool:
    """Whether ``presented`` is ``key``, compared in constant time."""
    return secrets.compare_digest(digest(presented), digest(key))


def is_session_token(value: str) -> bool:
    return value.startswith(SESSION_PREFIX) and len(value) <= MAX_PRESENTED


def _cipher() -> SecretCipher:
    return SecretCipher.from_key_file()


def _reveal(row: ApiKey) -> str:
    try:
        value = _cipher().decrypt(row.secret)
    except SecretUnreadableError as exc:
        raise KeyUnavailableError(UNREADABLE) from exc
    remember_secret(value)
    return value


def _environment_key() -> str | None:
    configured = settings.API_KEY
    value = configured.get_secret_value().strip() if configured is not None else ""
    return value or None


async def _row(session: AsyncSession) -> ApiKey | None:
    return await session.get(ApiKey, API_KEY_ROW, populate_existing=True)


async def ensure_key(session: AsyncSession) -> str:
    """The stored key, stored first when there is none. It commits."""
    row = await _row(session)
    if row is not None:
        value = _reveal(row)
        await session.commit()
        return value
    environment = _environment_key()
    value = environment or secrets.token_urlsafe(TOKEN_BYTES)
    origin = ORIGIN_ENVIRONMENT if environment else ORIGIN_GENERATED
    remember_secret(value)
    inserted = (
        await session.execute(
            insert(ApiKey)
            .values(
                id=API_KEY_ROW,
                secret=_cipher().encrypt(value),
                secret_hint=hint_of(value),
                origin=origin,
            )
            .on_conflict_do_nothing(index_elements=[ApiKey.id])
            .returning(ApiKey.id)
        )
    ).scalar_one_or_none()
    await session.commit()
    if inserted is None:
        # Another process stored its key first; that one is the key.
        row = await _row(session)
        assert row is not None
        value = _reveal(row)
        await session.commit()
        return value
    if origin == ORIGIN_ENVIRONMENT:
        logger.info(
            "AUTH | the API key was imported from API_KEY; it is read from the database now, "
            "and the environment's line is not read again"
        )
    else:
        logger.warning(
            "AUTH | no API key was stored and API_KEY is not set, so a new key was "
            "generated. Read it with: marquee api-key show"
        )
    return value


async def hint(session: AsyncSession) -> str:
    """The stored key's last four characters; empty for a short key or none stored."""
    row = await _row(session)
    return row.secret_hint if row is not None else ""


async def regenerate(session: AsyncSession, keep: bytes | None = None) -> str:
    """Store a new random key and end every session but the one whose token's SHA-256 is
    ``keep``. The old key stops working at once in this process and within a few seconds in
    every other (:data:`marquee.api.auth.KEY_CACHE_SECONDS`). It commits."""
    value = secrets.token_urlsafe(TOKEN_BYTES)
    remember_secret(value)
    encrypted = _cipher().encrypt(value)
    await session.execute(
        insert(ApiKey)
        .values(
            id=API_KEY_ROW,
            secret=encrypted,
            secret_hint=hint_of(value),
            origin=ORIGIN_REGENERATED,
        )
        .on_conflict_do_update(
            index_elements=[ApiKey.id],
            set_={
                "secret": encrypted,
                "secret_hint": hint_of(value),
                "origin": ORIGIN_REGENERATED,
                "updated_at": func.now(),
            },
        )
    )
    ended = delete(AuthSession)
    if keep is not None:
        ended = ended.where(AuthSession.token_sha256 != keep)
    result = await session.execute(ended)
    await session.commit()
    logger.info(
        "AUTH | the API key was regenerated; %d session(s) signed out", result.rowcount or 0
    )
    return value


# ── Sessions ──────────────────────────────────────────────────────────────


async def create_session(
    session: AsyncSession, now: datetime | None = None
) -> tuple[str, datetime]:
    """A new session: its token (shown once) and when it ends. Expired rows go first. It
    commits."""
    now = now or datetime.now(UTC)
    await session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token = SESSION_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
    expires = now + SESSION_LIFETIME
    session.add(AuthSession(token_sha256=digest(token), expires_at=expires))
    await session.commit()
    return token, expires


async def session_valid(session: AsyncSession, token: str, now: datetime | None = None) -> bool:
    """Whether ``token`` is a session that has not ended."""
    if not is_session_token(token):
        return False
    now = now or datetime.now(UTC)
    found = await session.scalar(
        select(AuthSession.id).where(
            AuthSession.token_sha256 == digest(token), AuthSession.expires_at > now
        )
    )
    return found is not None


async def end_session(session: AsyncSession, token: str) -> bool:
    """Sign ``token``'s session out; False when there was none. It commits."""
    if not is_session_token(token):
        return False
    result = await session.execute(
        delete(AuthSession).where(AuthSession.token_sha256 == digest(token))
    )
    await session.commit()
    return bool(result.rowcount)


async def count_sessions(session: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    return int(
        await session.scalar(
            select(func.count()).select_from(AuthSession).where(AuthSession.expires_at > now)
        )
        or 0
    )


# ── For the command line ──────────────────────────────────────────────────


async def stored_with_own_engine(database_url: str | None = None) -> bool:
    """Whether a key is stored, on an engine of its own. Never stores one."""
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await _row(session) is not None
    finally:
        await engine.dispose()


async def show_with_own_engine(database_url: str | None = None) -> str:
    """The key, stored first when there is none, on an engine of its own."""
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await ensure_key(session)
    finally:
        await engine.dispose()


async def regenerate_with_own_engine(database_url: str | None = None) -> tuple[str, int]:
    """A new key and how many sessions it signed out (every one), on an engine of its own."""
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as session:
            signed_in = await count_sessions(session)
            return await regenerate(session), signed_in
    finally:
        await engine.dispose()
