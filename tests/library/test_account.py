"""The administrator account: names, passwords, hashing, and first-run setup."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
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
        ("", "required"),
        ("   ", "required"),
        ("x" * 65, "64 characters maximum"),
        ("ad\tmin", "control characters"),
        ("ad\nmin", "control characters"),
        ("ad\u200bmin", "control characters"),
        ("ad\u2028min", "control characters"),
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
        ("TheOwner", "must differ from the username"),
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
