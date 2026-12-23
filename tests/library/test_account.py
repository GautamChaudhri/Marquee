"""The administrator account: names, passwords, hashing, and first-run setup."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Account, AppSetting, AuthSession, Connection
from marquee.fs.secrets import SecretCipher
from marquee.library import account, api_access, library_folders

PASSWORD = "correct horse battery"


# ── Names and passwords ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("typed", "kept"), [("admin", "admin"), ("  Owner Name ", "Owner Name"), ("x" * 64, "x" * 64)]
)
def test_a_username_is_trimmed(typed: str, kept: str) -> None:
    assert account.check_username(typed) == kept


@pytest.mark.parametrize(
    ("typed", "reason"),
    [
        ("", "Username: Required"),
        ("   ", "Username: Required"),
        ("x" * 65, "64 characters maximum"),
        ("ad\tmin", "Control characters not allowed"),
        ("ad\nmin", "Control characters not allowed"),
        ("ad\u200bmin", "Control characters not allowed"),
        ("ad\u2028min", "Control characters not allowed"),
    ],
)
def test_a_username_is_refused(typed: str, reason: str) -> None:
    with pytest.raises(account.AccountError, match=reason):
        account.check_username(typed)


def test_usernames_compare_without_regard_to_case() -> None:
    assert account.same_username("Admin", " admin ")
    assert not account.same_username("admin", "admins")


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("short", "8 characters minimum"),
        ("1234567", "8 characters minimum"),
        ("x" * 257, "256 characters maximum"),
        ("TheOwner", "Must differ from the username"),
    ],
)
def test_a_password_is_refused(password: str, reason: str) -> None:
    with pytest.raises(account.AccountError, match=reason) as caught:
        account.check_password(password, "theowner")
    assert password not in str(caught.value)


def test_a_password_has_no_composition_rules() -> None:
    for password in ("aaaaaaaa", "12345678", "        ", "pässwörd", "x" * 256):
        assert account.check_password(password, "owner") == password


# ── Hashing ───────────────────────────────────────────────────────────────


def test_a_hash_carries_its_cost_and_checks() -> None:
    stored = account.hash_password(PASSWORD)
    scheme, params, salt, digest = stored.split("$")
    assert scheme == "scrypt"
    assert params == f"n={account.COST.n},r=8,p=1"
    assert PASSWORD not in stored
    assert account.password_matches(PASSWORD, stored)
    assert not account.password_matches(PASSWORD + "!", stored)
    # A random salt: the same password hashes differently each time.
    assert account.hash_password(PASSWORD) != stored


def test_a_hash_made_with_another_cost_still_checks_and_asks_to_be_renewed() -> None:
    older = account.hash_password(PASSWORD, account.Cost(n=2**8, r=8, p=1))
    assert account.password_matches(PASSWORD, older)
    assert account.needs_rehash(older)
    assert not account.needs_rehash(account.hash_password(PASSWORD))


@pytest.mark.parametrize("stored", ["", "plain", "md5$x$y$z", "scrypt$n=x$a$b", "scrypt$$$"])
def test_a_stored_value_this_code_cannot_read_matches_nothing(stored: str) -> None:
    assert not account.password_matches(PASSWORD, stored)
    assert account.needs_rehash(stored)


@pytest.mark.real_password_cost
def test_the_real_cost_is_scrypt_n_2_17_r_8_p_1_with_a_16_byte_salt() -> None:
    assert account.Cost(n=2**17, r=8, p=1) == account.COST
    stored = account.hash_password(PASSWORD)
    _scheme, params, salt, digest = stored.split("$")
    assert params == "n=131072,r=8,p=1"
    raw_salt = account._unb64(salt)
    assert len(raw_salt) == 16
    assert len(account._unb64(digest)) == 32
    # The standard library's scrypt, nothing else.
    expected = hashlib.scrypt(
        PASSWORD.encode(), salt=raw_salt, n=2**17, r=8, p=1, maxmem=2**28, dklen=32
    )
    assert account._unb64(digest) == expected
    assert account.password_matches(PASSWORD, stored)


# ── The account ───────────────────────────────────────────────────────────


@pytest.mark.db
async def test_the_account_is_made_once(db_session: AsyncSession) -> None:
    assert not await account.exists(db_session)
    assert await account.get(db_session) is None
    made = await account.create(db_session, "  Owner ", PASSWORD)
    assert made.username == "Owner"
    assert await account.exists(db_session)
    with pytest.raises(account.AccountExistsError):
        await account.create(db_session, "someone", "another password")
    row = (await db_session.scalars(select(Account))).one()
    assert row.id == 1
    assert PASSWORD not in row.password_hash
    assert row.password_hash.startswith("scrypt$")


@pytest.mark.db
async def test_two_at_once_make_one_account(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)

    async def attempt(name: str) -> str:
        async with factory() as session:
            try:
                await account.create(session, name, PASSWORD)
            except account.AccountExistsError:
                return "refused"
            return "made"

    outcomes = await asyncio.gather(*(attempt(f"user{i}") for i in range(4)))
    assert sorted(outcomes) == ["made", "refused", "refused", "refused"]
    async with factory() as session:
        assert len((await session.scalars(select(Account))).all()) == 1


@pytest.mark.db
async def test_the_account_refuses_a_bad_username_or_password(db_session: AsyncSession) -> None:
    with pytest.raises(account.AccountError):
        await account.create(db_session, "", PASSWORD)
    with pytest.raises(account.AccountError):
        await account.create(db_session, "owner", "short")
    with pytest.raises(account.AccountError):
        await account.create(db_session, "password1", "Password1")
    assert not await account.exists(db_session)


@pytest.mark.db
async def test_verify_checks_both_and_ignores_the_usernames_case(db_session: AsyncSession) -> None:
    await account.create(db_session, "Owner", PASSWORD)
    assert await account.verify(db_session, "owner", PASSWORD)
    assert await account.verify(db_session, " OWNER ", PASSWORD)
    assert not await account.verify(db_session, "owner", PASSWORD.upper())
    assert not await account.verify(db_session, "someone", PASSWORD)


@pytest.mark.db
async def test_verify_without_an_account_is_false(db_session: AsyncSession) -> None:
    assert not await account.verify(db_session, "owner", PASSWORD)


@pytest.mark.db
async def test_verify_runs_one_scrypt_whatever_the_answer(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = account._derive

    def counted(password: str, salt: bytes, cost: account.Cost) -> bytes:
        calls.append(cost.n)
        return real(password, salt, cost)

    account._dummy.clear()
    account._dummy_hash()
    monkeypatch.setattr(account, "_derive", counted)
    assert not await account.verify(db_session, "owner", PASSWORD)  # no account
    await account.create(db_session, "owner", PASSWORD)
    calls.clear()
    for username, password in [
        ("someone", PASSWORD),  # another username
        ("owner", "wrong password"),  # another password
        ("owner", PASSWORD),  # right
    ]:
        await account.verify(db_session, username, password)
        assert len(calls) == 1
        calls.clear()


class _Derivations:
    """Counts the derivations running at the same moment, each made to last a while."""

    def __init__(self, real: Callable[[str, bytes, account.Cost], bytes]) -> None:
        self._real = real
        self._lock = threading.Lock()
        self._running = 0
        self.most = 0
        self.total = 0

    def __call__(self, password: str, salt: bytes, cost: account.Cost) -> bytes:
        with self._lock:
            self._running += 1
            self.total += 1
            self.most = max(self.most, self._running)
        try:
            time.sleep(0.02)
            return self._real(password, salt, cost)
        finally:
            with self._lock:
                self._running -= 1


@pytest.fixture
def derivations(monkeypatch: pytest.MonkeyPatch) -> _Derivations:
    counted = _Derivations(account._derive)
    monkeypatch.setattr(account, "_derive", counted)
    return counted


@pytest.mark.db
async def test_never_more_than_two_passwords_are_hashed_at_once(
    db_engine: AsyncEngine, derivations: _Derivations
) -> None:
    factory = create_session_factory(db_engine)

    async def alone(work: Callable[..., object], *args: object) -> None:
        refusals = (account.AccountExistsError, account.WrongPasswordError)
        async with factory() as session:
            with contextlib.suppress(*refusals):
                await work(session, *args)  # type: ignore[misc]

    async def together(*calls: tuple[object, ...]) -> tuple[int, int]:
        derivations.most = derivations.total = 0
        await asyncio.gather(*(alone(*call) for call in calls))  # type: ignore[arg-type]
        return derivations.most, derivations.total

    assert account.HASHES_AT_ONCE == 2
    # No account: every check is against the dummy hash, which the first ones make.
    account._dummy.clear()
    most, total = await together(*[(account.verify, "owner", PASSWORD)] * 8)
    assert most == 2
    assert total > 8
    assert await together(*[(account.create, "owner", PASSWORD)] * 8) == (2, 8)
    # Every match is hashed again: the stored hash has an older cost.
    async with factory() as session:
        row = await session.get(Account, 1)
        assert row is not None
        row.password_hash = account.hash_password(PASSWORD, account.Cost(n=2**8, r=8, p=1))
        await session.commit()
    most, total = await together(*[(account.verify, "owner", PASSWORD)] * 8)
    assert most == 2
    assert total > 8
    assert await together(
        *[(account.verify, "owner", "wrong password")] * 4,
        *[(account.verify, "someone", PASSWORD)] * 4,
        *[(account.change_password, "wrong password", "a new password")] * 4,
    ) == (2, 12)
    assert await together(*[(account.set_password, "a new password")] * 8) == (2, 8)


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """Derivations wait until this is set."""
    release = threading.Event()
    real = account._derive

    def waiting(password: str, salt: bytes, cost: account.Cost) -> bytes:
        assert release.wait(30)
        return real(password, salt, cost)

    monkeypatch.setattr(account, "_derive", waiting)
    return release


async def test_waiting_for_a_hash_leaves_the_default_threads_free(held: threading.Event) -> None:
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(2))
    checks = [
        asyncio.create_task(account._off_loop(account.hash_password, PASSWORD)) for _ in range(10)
    ]
    try:
        await asyncio.sleep(0)
        assert await asyncio.wait_for(asyncio.to_thread(lambda: "free"), 10) == "free"
    finally:
        held.set()
        await asyncio.gather(*checks)


def test_hashes_wait_their_turn_on_any_event_loop(derivations: _Derivations) -> None:
    async def several() -> None:
        await asyncio.gather(
            *(account._off_loop(account.hash_password, PASSWORD) for _ in range(6))
        )

    # A semaphore of asyncio's would belong to the first loop that waited on it.
    for _ in range(3):
        asyncio.run(several())
    assert (derivations.most, derivations.total) == (2, 18)


async def test_past_the_queue_a_password_is_refused_and_a_place_comes_back(
    held: threading.Event,
) -> None:
    places = account.HASHES_AT_ONCE + account.HASHES_WAITING
    checks = [
        asyncio.create_task(account._off_loop(account.hash_password, PASSWORD))
        for _ in range(places)
    ]
    try:
        await asyncio.sleep(0)
        with pytest.raises(account.BusyError):
            await account._off_loop(account.hash_password, PASSWORD)
        # One that gave up waiting leaves its place to another.
        checks.pop().cancel()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        checks.append(asyncio.create_task(account._off_loop(account.hash_password, PASSWORD)))
        await asyncio.sleep(0)
        with pytest.raises(account.BusyError):
            await account._off_loop(account.hash_password, PASSWORD)
    finally:
        held.set()
        done = await asyncio.gather(*checks)
    assert len(done) == places
    assert await account._off_loop(account.hash_password, PASSWORD)


@pytest.mark.db
async def test_no_database_connection_is_held_while_a_hash_waits(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[int] = []
    real = account._derive

    def looking(password: str, salt: bytes, cost: account.Cost) -> bytes:
        held.append(db_engine.pool.checkedout())  # type: ignore[attr-defined]
        return real(password, salt, cost)

    monkeypatch.setattr(account, "_derive", looking)
    async with create_session_factory(db_engine)() as session:
        await account.create(session, "owner", PASSWORD)
        await account.verify(session, "owner", PASSWORD)
        await account.change_password(session, PASSWORD, "a new password")
    assert held == [0, 0, 0, 0]


@pytest.mark.db
async def test_a_match_signs_in_even_when_its_hash_cannot_be_renewed_now(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await account.create(db_session, "owner", PASSWORD)
    row = await db_session.get(Account, 1)
    assert row is not None
    older = account.hash_password(PASSWORD, account.Cost(n=2**8, r=8, p=1))
    row.password_hash = older
    await db_session.commit()
    real = account._off_loop

    async def full_for_a_new_hash(work: Callable[..., object], *args: object) -> object:
        if work is account.hash_password:
            raise account.BusyError
        return await real(work, *args)

    monkeypatch.setattr(account, "_off_loop", full_for_a_new_hash)
    assert await account.verify(db_session, "owner", PASSWORD)
    kept = await db_session.get(Account, 1, populate_existing=True)
    assert kept is not None
    assert kept.password_hash == older


@pytest.mark.db
async def test_a_hash_with_an_older_cost_is_renewed_at_sign_in(db_session: AsyncSession) -> None:
    await account.create(db_session, "owner", PASSWORD)
    row = await db_session.get(Account, 1)
    assert row is not None
    row.password_hash = account.hash_password(PASSWORD, account.Cost(n=2**8, r=8, p=1))
    await db_session.commit()
    assert await account.verify(db_session, "owner", PASSWORD)
    renewed = await db_session.get(Account, 1, populate_existing=True)
    assert renewed is not None
    assert not account.needs_rehash(renewed.password_hash)
    assert await account.verify(db_session, "owner", PASSWORD)


@pytest.mark.db
async def test_changing_the_password_keeps_only_the_callers_session(
    db_session: AsyncSession,
) -> None:
    await account.create(db_session, "owner", PASSWORD)
    mine, _ = await api_access.create_session(db_session)
    other, _ = await api_access.create_session(db_session)
    with pytest.raises(account.WrongPasswordError):
        await account.change_password(db_session, "not it", "a new password", None)
    with pytest.raises(account.AccountError):
        await account.change_password(db_session, PASSWORD, "short", None)
    before = (await account.get(db_session)).password_changed_at  # type: ignore[union-attr]
    signed_out = await account.change_password(
        db_session, PASSWORD, "a new password", keep=api_access.digest(mine)
    )
    assert signed_out == 1
    assert await api_access.session_valid(db_session, mine)
    assert not await api_access.session_valid(db_session, other)
    assert await account.verify(db_session, "owner", "a new password")
    assert not await account.verify(db_session, "owner", PASSWORD)
    after = (await account.get(db_session)).password_changed_at  # type: ignore[union-attr]
    assert after >= before


@pytest.mark.db
async def test_setting_the_password_signs_everyone_out(db_session: AsyncSession) -> None:
    with pytest.raises(account.NoAccountError):
        await account.set_password(db_session, "a new password")
    await account.create(db_session, "owner", PASSWORD)
    await api_access.create_session(db_session)
    await api_access.create_session(db_session)
    assert await account.set_password(db_session, "a new password") == 2
    assert (await db_session.scalars(select(AuthSession))).all() == []
    assert await account.verify(db_session, "owner", "a new password")


@pytest.mark.db
async def test_rename(db_session: AsyncSession) -> None:
    with pytest.raises(account.NoAccountError):
        await account.rename(db_session, "someone")
    await account.create(db_session, "owner", PASSWORD)
    assert (await account.rename(db_session, " Projectionist ")).username == "Projectionist"
    with pytest.raises(account.AccountError):
        await account.rename(db_session, " ")
    assert await account.verify(db_session, "projectionist", PASSWORD)


@pytest.mark.db
async def test_no_password_reaches_the_log(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await account.create(db_session, "owner", PASSWORD)
        await account.verify(db_session, "owner", PASSWORD)
        await account.verify(db_session, "owner", "wrong-password-value")
        await account.change_password(db_session, PASSWORD, "the-next-password")
        await account.set_password(db_session, "the-reset-password")
    for secret in (PASSWORD, "wrong-password-value", "the-next-password", "the-reset-password"):
        assert secret not in caplog.text


# ── First-run setup ───────────────────────────────────────────────────────


@pytest.fixture
def nothing_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RADARR_URL", None)
    monkeypatch.setattr(settings, "RADARR_API_KEY", None)
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", None)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [])


def _connection(kind: str, address: str | None) -> Connection:
    cipher = SecretCipher.from_key_file()
    return Connection(
        kind=kind,
        name=kind.title(),
        address=address,
        secret=cipher.encrypt("a-secret-value"),
        secret_hint="alue",
    )


@pytest.mark.db
@pytest.mark.usefixtures("nothing_from_the_environment")
async def test_setup_needs_four_things_and_finishes_once(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    assert await account.missing_for_setup(db_session) == list(account.REQUIREMENTS)
    with pytest.raises(account.SetupIncompleteError) as caught:
        await account.complete_setup(db_session)
    assert caught.value.missing == ["account", "radarr", "library_folders", "tmdb"]
    assert not await account.setup_complete(db_session)

    await account.create(db_session, "owner", PASSWORD)
    db_session.add(_connection("radarr", "http://radarr.example:7878"))
    await db_session.commit()
    assert await account.missing_for_setup(db_session) == ["library_folders", "tmdb"]
    library = tmp_path / "movies"
    library.mkdir()
    await library_folders.save(db_session, [library_folders.RootMapping("/movies", library)])
    db_session.add(_connection("tmdb", None))
    await db_session.commit()
    assert await account.missing_for_setup(db_session) == []

    first = await account.complete_setup(db_session)
    assert await account.setup_complete(db_session)
    assert await account.setup_completed_at(db_session) == first
    # Again: nothing changes.
    assert await account.complete_setup(db_session) == first
    rows = (
        await db_session.scalars(select(AppSetting).where(AppSetting.key == "setup_completed_at"))
    ).all()
    assert len(rows) == 1


@pytest.mark.db
@pytest.mark.usefixtures("nothing_from_the_environment")
async def test_starting_values_from_the_environment_count(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "RADARR_URL", "http://radarr.example:7878")
    monkeypatch.setattr(settings, "RADARR_API_KEY", SecretStr("a-radarr-key"))
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", SecretStr("a-tmdb-token"))
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [tmp_path])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", ["/movies"])
    assert await account.missing_for_setup(db_session) == ["account"]


@pytest.mark.db
async def test_a_stored_setup_time_that_is_not_a_time_is_not_set(db_session: AsyncSession) -> None:
    db_session.add(AppSetting(key="setup_completed_at", value="not a time"))
    await db_session.commit()
    assert not await account.setup_complete(db_session)


@pytest.mark.db
async def test_the_scrypt_cost_does_not_block_the_event_loop(db_session: AsyncSession) -> None:
    # A tick on the loop keeps running while a hash is made.
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0)

    account.COST = account.Cost(n=2**14, r=8, p=1)
    ticker = asyncio.create_task(tick())
    started = time.perf_counter()
    await account.create(db_session, "owner", PASSWORD)
    ticker.cancel()
    assert time.perf_counter() - started > 0
    assert ticks > 10
