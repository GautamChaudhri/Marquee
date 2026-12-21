"""The administrator account: one username and password that sign the browser in.

There is at most one account (``accounts``, one row). The first visitor of a fresh
installation makes it in the setup pages, or ``marquee account create`` does on a headless
one; once it exists no second one can be made. The API key
(:mod:`marquee.library.api_access`) stays for scripts that send it in a header.

A username is 1 to :data:`USERNAME_MAX` characters once trimmed, with no control
characters, and is compared without regard to case. A password is :data:`PASSWORD_MIN` to
:data:`PASSWORD_MAX` characters with no rules on what it is made of, and is not the
username.

Only a hash of the password is kept: the standard library's scrypt with a random salt of
:data:`SALT_BYTES` bytes, stored as one text value that carries its own cost
(``scrypt$n=…,r=…,p=…$<salt>$<hash>``, both base64), so the cost can be raised later and
older hashes still check; a password that checks against an older cost is hashed again at
the current one. A check is one scrypt whatever the outcome (no account, another username,
another password), so the time it takes says nothing. Hashing takes about a third of a
second and 128 MiB, and always runs off the event loop, on threads of its own: at most
:data:`HASHES_AT_ONCE` at the same moment in a process, with :data:`HASHES_WAITING` more
waiting their turn and :class:`BusyError` past that.

Nothing here logs a password or puts one in an error.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets
import threading
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Account, AppSetting, AuthSession
from marquee.db.models.auth import ACCOUNT_ROW
from marquee.db.models.connection import KIND_RADARR, KIND_TMDB
from marquee.library import connections, library_folders

logger = logging.getLogger(__name__)

USERNAME_MAX = 64
PASSWORD_MIN = 8
PASSWORD_MAX = 256
SALT_BYTES = 16
HASH_BYTES = 32

HASHES_AT_ONCE = 2
"""How many passwords one process hashes at the same moment: 256 MiB at the current cost."""

HASHES_WAITING = 16
"""How many more may wait for a turn: under three seconds of hashing at the current cost."""

# pg_advisory_xact_lock key for making the account, so two at once make one.
CREATE_LOCK = 0x4D51_2300

SETUP_KEY = "setup_completed_at"
"""The ``app_settings`` row that says first-run setup is finished. Written here only; it is
not one of the settings the Settings page edits."""


@dataclass(frozen=True)
class Cost:
    """scrypt's cost: ``n`` (CPU and memory, a power of two), ``r`` (block size), ``p``
    (parallelism). Memory is about ``128 * n * r`` bytes."""

    n: int
    r: int
    p: int

    @property
    def maxmem(self) -> int:
        # Twice what scrypt needs, so OpenSSL never refuses for lack of room.
        return 256 * self.n * self.r * self.p + 1024 * 1024


COST = Cost(n=2**17, r=8, p=1)
"""The cost new hashes are made with. Read at each call, so a test can lower it."""


class AccountError(ValueError):
    """A username or password the account refuses; the message says why, in words, and
    never holds the password."""


class AccountExistsError(Exception):
    """An account exists already; there is only ever one."""


class NoAccountError(Exception):
    """No account exists yet."""


class WrongPasswordError(Exception):
    """The current password given is not the account's."""


class BusyError(Exception):
    """Too many passwords are waiting to be hashed already; nothing was checked or changed."""


@dataclass(frozen=True)
class AccountView:
    username: str
    password_changed_at: datetime


# ── Names and passwords ───────────────────────────────────────────────────


def _has_control(text: str) -> bool:
    return any(unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} for char in text)


def check_username(text: str) -> str:
    """``text`` trimmed, or :class:`AccountError` saying why it is refused."""
    name = text.strip()
    if not name:
        raise AccountError("Username: required.")
    if len(name) > USERNAME_MAX:
        raise AccountError(f"Username: {USERNAME_MAX} characters maximum.")
    if _has_control(name):
        raise AccountError("Username: control characters are not allowed.")
    return name


def same_username(first: str, second: str) -> bool:
    return first.strip().casefold() == second.strip().casefold()


def check_password(password: str, username: str) -> str:
    """``password`` as given, or :class:`AccountError` saying why it is refused."""
    if len(password) < PASSWORD_MIN:
        raise AccountError(f"Password: {PASSWORD_MIN} characters minimum.")
    if len(password) > PASSWORD_MAX:
        raise AccountError(f"Password: {PASSWORD_MAX} characters maximum.")
    if same_username(password, username):
        raise AccountError("Password: must differ from the username.")
    return password


# ── Hashing ───────────────────────────────────────────────────────────────


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)


def _derive(password: str, salt: bytes, cost: Cost) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=cost.n,
        r=cost.r,
        p=cost.p,
        maxmem=cost.maxmem,
        dklen=HASH_BYTES,
    )


def hash_password(password: str, cost: Cost | None = None) -> str:
    """The stored form of ``password``: ``scrypt$n=…,r=…,p=…$<salt>$<hash>``."""
    cost = cost or COST
    salt = secrets.token_bytes(SALT_BYTES)
    derived = _derive(password, salt, cost)
    return f"scrypt$n={cost.n},r={cost.r},p={cost.p}${_b64(salt)}${_b64(derived)}"


def _parse(stored: str) -> tuple[Cost, bytes, bytes] | None:
    try:
        scheme, params, salt_text, hash_text = stored.split("$")
        if scheme != "scrypt":
            return None
        values = dict(part.split("=", 1) for part in params.split(","))
        cost = Cost(n=int(values["n"]), r=int(values["r"]), p=int(values["p"]))
        return cost, _unb64(salt_text), _unb64(hash_text)
    except (ValueError, KeyError):
        return None


def password_matches(password: str, stored: str) -> bool:
    """Whether ``password`` is the one ``stored`` was made from; one scrypt in any case. A
    stored value this code cannot read matches nothing."""
    parsed = _parse(stored)
    if parsed is None:
        _derive(password, b"\0" * SALT_BYTES, COST)
        return False
    cost, salt, expected = parsed
    return hmac.compare_digest(_derive(password, salt, cost), expected)


def needs_rehash(stored: str) -> bool:
    parsed = _parse(stored)
    return parsed is None or parsed[0] != COST


_dummy: dict[Cost, str] = {}


def _dummy_hash() -> str:
    """A hash of a random password at the current cost: what a check with no account, or
    another username, compares against, so it takes as long as a real one."""
    cost = COST
    if cost not in _dummy:
        _dummy[cost] = hash_password(secrets.token_urlsafe(16), cost)
    return _dummy[cost]


# Neither belongs to an event loop: the API has one loop, each command makes its own.
_hashing = ThreadPoolExecutor(HASHES_AT_ONCE, thread_name_prefix="password-hash")
_places = threading.BoundedSemaphore(HASHES_AT_ONCE + HASHES_WAITING)


async def _off_loop[T](work: Callable[..., T], *args: object) -> T:
    """``work(*args)``, which hashes a password, on one of the hashing threads. Every hash of
    the account goes through here. :class:`BusyError` at once when no place is left."""
    if not _places.acquire(blocking=False):
        raise BusyError
    future = _hashing.submit(work, *args)
    # Also when the caller gave up waiting: a cancelled future is done, and never runs.
    future.add_done_callback(lambda _done: _places.release())
    return await asyncio.wrap_future(future)


# ── The account ───────────────────────────────────────────────────────────


async def _row(session: AsyncSession) -> Account | None:
    return await session.get(Account, ACCOUNT_ROW, populate_existing=True)


def _view(row: Account) -> AccountView:
    return AccountView(row.username, row.password_changed_at)


async def exists(session: AsyncSession) -> bool:
    return await session.scalar(select(Account.id).where(Account.id == ACCOUNT_ROW)) is not None


async def get(session: AsyncSession) -> AccountView | None:
    row = await _row(session)
    return _view(row) if row is not None else None


async def create(session: AsyncSession, username: str, password: str) -> AccountView:
    """Make the account. :class:`AccountExistsError` once one exists, also when two requests
    race (an advisory lock lets one through). :class:`AccountError` for a username or
    password it refuses. :class:`BusyError` when too many are waiting. It commits."""
    name = check_username(username)
    check_password(password, name)
    if await exists(session):
        raise AccountExistsError
    await session.commit()  # no connection is held while the hash waits its turn
    hashed = await _off_loop(hash_password, password)
    await session.execute(select(func.pg_advisory_xact_lock(CREATE_LOCK)))
    inserted = (
        await session.execute(
            insert(Account)
            .values(id=ACCOUNT_ROW, username=name, password_hash=hashed)
            .on_conflict_do_nothing(index_elements=[Account.id])
            .returning(Account.id)
        )
    ).scalar_one_or_none()
    if inserted is None:
        await session.rollback()
        raise AccountExistsError
    await session.commit()
    logger.info("AUTH | the administrator account was created")
    row = await _row(session)
    assert row is not None
    view = _view(row)
    await session.commit()
    return view


async def verify(session: AsyncSession, username: str, password: str) -> bool:
    """Whether ``username`` and ``password`` are the account's. One scrypt whatever the
    answer. A match made with an older cost is hashed again at the current one, or at a
    later sign-in when too many are waiting. :class:`BusyError` when nothing was checked."""
    row = await _row(session)
    await session.commit()
    stored = row.password_hash if row is not None else await _off_loop(_dummy_hash)
    matches = await _off_loop(password_matches, password, stored)
    if row is None or not matches or not same_username(username, row.username):
        return False
    if needs_rehash(stored):
        try:
            hashed = await _off_loop(hash_password, password)
        except BusyError:
            return True
        await session.execute(
            update(Account)
            .where(Account.id == ACCOUNT_ROW, Account.password_hash == stored)
            .values(password_hash=hashed)
        )
        await session.commit()
        logger.info("AUTH | the password's hash was renewed at the current cost")
    return True


async def _store_password(session: AsyncSession, password: str, keep: bytes | None) -> int:
    hashed = await _off_loop(hash_password, password)
    await session.execute(
        update(Account)
        .where(Account.id == ACCOUNT_ROW)
        .values(password_hash=hashed, password_changed_at=func.now())
    )
    ended = delete(AuthSession)
    if keep is not None:
        ended = ended.where(AuthSession.token_sha256 != keep)
    result = await session.execute(ended)
    await session.commit()
    signed_out = result.rowcount or 0
    logger.info("AUTH | the password was changed; %d session(s) signed out", signed_out)
    return signed_out


async def change_password(
    session: AsyncSession, current: str, new: str, keep: bytes | None = None
) -> int:
    """Change the password, given the current one; every session but the one whose token's
    SHA-256 is ``keep`` is signed out. Returns how many were. :class:`NoAccountError`,
    :class:`WrongPasswordError`, :class:`AccountError`, :class:`BusyError`. It commits."""
    row = await _row(session)
    if row is None:
        await _off_loop(_dummy_hash)
        raise NoAccountError
    username, stored = row.username, row.password_hash
    await session.commit()
    if not await _off_loop(password_matches, current, stored):
        raise WrongPasswordError
    check_password(new, username)
    return await _store_password(session, new, keep)


async def set_password(session: AsyncSession, new: str) -> int:
    """Set the password without the current one (the command line's recovery); every
    session is signed out. Returns how many were. It commits."""
    row = await _row(session)
    if row is None:
        raise NoAccountError
    check_password(new, row.username)
    return await _store_password(session, new, keep=None)


async def rename(session: AsyncSession, username: str) -> AccountView:
    """Give the account another username. It commits."""
    name = check_username(username)
    result = await session.execute(
        update(Account).where(Account.id == ACCOUNT_ROW).values(username=name)
    )
    if not result.rowcount:
        await session.rollback()
        raise NoAccountError
    await session.commit()
    row = await _row(session)
    assert row is not None
    view = _view(row)
    await session.commit()
    logger.info("AUTH | the account's username was changed")
    return view


# ── First-run setup ───────────────────────────────────────────────────────


async def setup_completed_at(session: AsyncSession) -> datetime | None:
    value: Any = await session.scalar(select(AppSetting.value).where(AppSetting.key == SETUP_KEY))
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


async def setup_complete(session: AsyncSession) -> bool:
    return await setup_completed_at(session) is not None


REQUIREMENTS = ("account", "radarr", "library_folders", "tmdb")
"""What setup needs before it can finish, in the order the pages ask for it."""


async def missing_for_setup(session: AsyncSession) -> list[str]:
    """Which of :data:`REQUIREMENTS` are not met: the account, a stored Radarr connection
    (with an address), library folders that apply, and a stored TMDB connection. Starting
    values from the environment count once imported, which reading here does."""
    missing: list[str] = []
    if not await exists(session):
        missing.append("account")
    radarr = await connections.ensure_imported(session, KIND_RADARR)
    if radarr is None or not radarr.address:
        missing.append("radarr")
    if not (await library_folders.resolve(session)).is_set:
        missing.append("library_folders")
    if await connections.ensure_imported(session, KIND_TMDB) is None:
        missing.append("tmdb")
    await session.commit()
    return missing


class SetupIncompleteError(Exception):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(", ".join(missing))
        self.missing = missing


async def complete_setup(session: AsyncSession) -> datetime:
    """Mark setup finished, once; a second call changes nothing and returns the first time.
    :class:`SetupIncompleteError` with what is missing. It commits."""
    already = await setup_completed_at(session)
    if already is not None:
        await session.commit()
        return already
    missing = await missing_for_setup(session)
    if missing:
        raise SetupIncompleteError(missing)
    now = datetime.now(UTC)
    await session.execute(
        insert(AppSetting)
        .values(key=SETUP_KEY, value=now.isoformat())
        .on_conflict_do_nothing(index_elements=[AppSetting.key])
    )
    await session.commit()
    logger.info("SETUP | first-run setup is finished")
    found = await setup_completed_at(session)
    await session.commit()
    return found or now


# ── For the command line ──────────────────────────────────────────────────


async def create_with_own_engine(username: str, password: str) -> AccountView:
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            return await create(session, username, password)
    finally:
        await engine.dispose()


async def set_password_with_own_engine(password: str) -> int:
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            return await set_password(session, password)
    finally:
        await engine.dispose()


async def show_with_own_engine() -> tuple[AccountView | None, datetime | None]:
    """The account, and when setup finished."""
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            view = await get(session)
            completed = await setup_completed_at(session)
            await session.commit()
            return view, completed
    finally:
        await engine.dispose()
