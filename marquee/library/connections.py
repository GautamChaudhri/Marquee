"""Connections to outside services: where their details live, how they are tested, saved,
and read.

Radarr's address and API key, TMDB's read access token, and fanart.tv's project key (and
its optional personal key) are kept in the ``connections`` table, the secrets encrypted
(:mod:`marquee.fs.secrets`). fanart.tv has no environment variable: it is entered on the
Settings page only. The environment's
``RADARR_URL``, ``RADARR_API_KEY``, and ``TMDB_READ_ACCESS_TOKEN`` are starting values
only: the first resolve of a kind with no row copies them in (:func:`ensure_imported`), and
from then on the row is what is read. Every reader goes through :func:`resolve_radarr` or
:func:`resolve_tmdb_token`.

A test of a connection (:func:`try_radarr`, :func:`try_tmdb`; named so pytest does not
collect them) makes one or two read-only
requests and says how it went: ``connected``, ``unreachable``, ``key_refused``, or
``error``. For Radarr it also checks each root folder against the path mapping, by looking
only (a folder is never written to). A save tests again and refuses what does not pass.

Every secret this module handles, stored or typed, is handed to
:func:`marquee.config.remember_secret`, so every scrubber in the process blanks it.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import remember_secret, settings
from marquee.db.models.connection import (
    KIND_FANART,
    KIND_RADARR,
    KIND_TMDB,
    KINDS,
    STATUS_CONNECTED,
    STATUS_ERROR,
    STATUS_KEY_REFUSED,
    STATUS_UNREACHABLE,
    Connection,
)
from marquee.fs.paths import PathMapper, PathMappingError
from marquee.fs.secrets import SecretCipher, SecretUnreadableError, hint_of
from marquee.integrations import http_proxy
from marquee.integrations.arr import (
    ArrAuthenticationError,
    ArrConnectionError,
    ArrNotFoundError,
    ArrResponseError,
    RadarrClient,
)
from marquee.integrations.http_proxy import ProxySettings
from marquee.library import library_folders, proxy_settings

logger = logging.getLogger(__name__)

# How many connections of a kind the code allows. The table allows more; raising one of
# these (and the page's "Later" line) is how a second Radarr would start.
MAX_PER_KIND: dict[str, int] = {KIND_RADARR: 1, KIND_TMDB: 1, KIND_FANART: 1}
DEFAULT_NAMES: dict[str, str] = {KIND_RADARR: "Radarr", KIND_TMDB: "TMDB", KIND_FANART: "fanart.tv"}
NAME_MAX = 60
SECRET_MAX = 512
ADDRESS_MAX = 2000
TEST_TIMEOUT_S = 5.0
ROOT_FOLDERS_TIMEOUT_S = 30.0
FOLDER_TIMEOUT_S = 10.0
TMDB_CHECK_URL = "https://api.themoviedb.org/3/authentication"
FANART_CHECK_TMDB_ID = 603
"""The movie fanart.tv's key test asks for (The Matrix: fanart.tv knows it)."""
# pg_advisory_xact_lock keys for the one-time import, one per kind.
_IMPORT_LOCK_BASE = 0x4D51_0900

UNREADABLE_DETAIL = "Enter the key again."
"""Beside "Key unreadable" on a connection's card."""
NO_ANSWER_IN_TIME = "No answer within 5 s"
"""What a timed-out request to Radarr says; the sync tells it from no answer at all."""
_SECRET_NAMES = {
    KIND_RADARR: "Radarr API key",
    KIND_TMDB: "TMDB token",
    KIND_FANART: "fanart.tv key",
}

SECRET_LABELS: dict[str, str] = {
    KIND_RADARR: "API key",
    KIND_TMDB: "Read access token",
    KIND_FANART: "Project key",
}
"""What the connection form calls each service's key; a refusal names the field by it. The web
app's ``SECRET_LABELS`` (``features/settings/settings.ts``) says the same, held by a test."""
EXTRA_SECRET_LABEL = "Personal key"
"""The form's label of fanart.tv's optional second key (``PERSONAL_KEY_LABEL`` there)."""

FOLDER_READABLE = "readable"
FOLDER_NOT_READABLE = "not_readable"
FOLDER_NOT_MAPPED = "not_mapped"


class ConnectionDetailsError(Exception):
    """A connection's details cannot be used; the message says why, in words."""

    plain_message = True


class AddressError(ConnectionDetailsError):
    """An address the server will not fetch."""


class NotSetError(ConnectionDetailsError):
    """No details are stored for the kind, and the environment holds none to import."""


class UnreadableError(ConnectionDetailsError):
    """The stored secret cannot be decrypted (the key file was lost or replaced)."""


class AddressChangedError(ConnectionDetailsError):
    """The typed address is not where the stored key was set for, and no key was typed."""


class LimitError(ConnectionDetailsError):
    """The kind already has as many connections as the code allows."""


# ── Addresses ─────────────────────────────────────────────────────────────


def normalize_address(text: str) -> str:
    """An address the server may fetch, or :class:`AddressError` with a plain reason.

    ``http`` or ``https`` with a host, no user or password, no query or fragment; the
    trailing slash is dropped.
    """
    value = text.strip()
    if not value:
        raise AddressError("Address: Required")
    if len(value) > ADDRESS_MAX:
        raise AddressError("Address: Too long")
    if any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise AddressError("Address: Spaces and control characters not allowed")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise AddressError("Address: Invalid") from exc
    if parts.scheme not in {"http", "https"}:
        raise AddressError("Address: Must start with http:// or https://")
    if not parts.hostname:
        raise AddressError("Address: Host required")
    if parts.username is not None or parts.password is not None:
        raise AddressError("Address: Must not contain a user name or password")
    if parts.query or parts.fragment:
        raise AddressError("Address: Query and fragment not allowed")
    netloc = parts.hostname if port is None else f"{parts.hostname}:{port}"
    if ":" in parts.hostname:  # an IPv6 literal keeps its brackets
        netloc = f"[{parts.hostname}]" + ("" if port is None else f":{port}")
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(address: str) -> tuple[str, str, int]:
    parts = urlsplit(address)
    scheme = parts.scheme.lower()
    port = parts.port if parts.port is not None else _DEFAULT_PORTS.get(scheme, 0)
    return scheme, (parts.hostname or "").lower(), port


def same_origin(first: str, second: str) -> bool:
    """Whether two addresses have the same scheme, host, and port (the path may differ)."""
    try:
        return _origin(first) == _origin(second)
    except ValueError:
        return False


ADDRESS_CHANGED = "Address changed. Enter the API key again."


def check_reuse(stored: str | None, typed: str | None) -> None:
    """A stored key goes only to the scheme, host, and port it was saved for: otherwise anyone
    with a session could send it to an address of theirs and read it. A path may change."""
    if stored is None and typed is None:
        return  # TMDB: no address
    if stored is None or typed is None or not same_origin(stored, typed):
        raise AddressChangedError(ADDRESS_CHANGED)


def check_name(kind: str, text: str | None) -> str:
    name = (text or "").strip() or DEFAULT_NAMES[kind]
    if len(name) > NAME_MAX:
        raise ConnectionDetailsError(f"Name: {NAME_MAX} characters maximum")
    return name


def _secret_required(label: str) -> ConnectionDetailsError:
    return ConnectionDetailsError(f"{label}: Required")


def check_secret(text: str, label: str) -> str:
    """The key as typed in the field ``label``, or an error that names that field."""
    value = text.strip()
    if not value:
        raise _secret_required(label)
    if len(value) > SECRET_MAX or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise ConnectionDetailsError(f"{label}: Invalid")
    remember_secret(value)
    return value


# ── Outcomes ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Outcome:
    """How a test of a connection went. Never holds a secret."""

    status: str
    detail: str | None = None
    app_version: str | None = None
    folders: list[dict[str, str]] | None = None

    @property
    def ok(self) -> bool:
        return self.status == STATUS_CONNECTED


def _scrub(text: str) -> str:
    for value in settings.secret_values():
        text = text.replace(value, "***")
    return text[:300]


def folder_states(root_folders: Any, mapper: PathMapper | None) -> list[dict[str, str]]:
    """Each of Radarr's root folders (Radarr's path) and its state here, by looking only.

    Blocking: it stats folders on what is usually a network share; call it off the loop.
    """
    states: list[dict[str, str]] = []
    if not isinstance(root_folders, list):
        return states
    for entry in root_folders:
        remote = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(remote, str) or not remote:
            continue
        state = FOLDER_NOT_MAPPED
        if mapper is not None:
            try:
                local = mapper.to_local(remote)
            except PathMappingError:
                local = None
            if local is not None:
                readable = local.is_dir() and os.access(local, os.R_OK | os.X_OK)
                state = FOLDER_READABLE if readable else FOLDER_NOT_READABLE
        states.append({"path": remote, "state": state})
    return states


async def _checked_folders(root_folders: Any, mapper: PathMapper | None) -> list[dict[str, str]]:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(folder_states, root_folders, mapper), FOLDER_TIMEOUT_S
        )
    except TimeoutError:
        # The share did not answer in time: every folder is "not readable" for now.
        paths = [
            entry["path"]
            for entry in (root_folders if isinstance(root_folders, list) else [])
            if isinstance(entry, dict) and isinstance(entry.get("path"), str)
        ]
        return [{"path": path, "state": FOLDER_NOT_READABLE} for path in paths]


def log_failure(name: str, exc: BaseException) -> None:
    """Log what a failed test does not say on the page: the error's type and words, or those
    of the network error behind a client's own."""
    behind = exc.__cause__ or exc.__context__
    cause = behind if isinstance(behind, httpx.HTTPError) else exc
    text = f"{type(cause).__name__}: {cause}"
    logger.warning("CONNECTIONS | the %s test failed: %s", name, _scrub(text))


def radarr_failure(exc: BaseException) -> Outcome:
    """The outcome a failed request to Radarr means."""
    if isinstance(exc, ArrAuthenticationError):
        return Outcome(STATUS_KEY_REFUSED, "Radarr refused the API key (HTTP 401)")
    if isinstance(exc, ArrResponseError):
        code = exc.status_code
        if code == 403:
            return Outcome(STATUS_KEY_REFUSED, "Radarr refused the API key (HTTP 403)")
        if code is not None and 300 <= code < 400:
            return Outcome(
                STATUS_ERROR,
                f"Redirect (HTTP {code}). Enter Radarr's direct URL.",
            )
        return Outcome(STATUS_ERROR, f"Radarr answered HTTP {code}")
    if isinstance(exc, ArrNotFoundError):
        return Outcome(STATUS_ERROR, "No Radarr API at this address (HTTP 404)")
    if isinstance(exc, ArrConnectionError):
        text = str(exc)
        if "timed out" in text:
            return Outcome(STATUS_UNREACHABLE, NO_ANSWER_IN_TIME)
        log_failure("Radarr", exc)
        return Outcome(STATUS_UNREACHABLE, "No answer at this address")
    if isinstance(exc, httpx.HTTPError):
        log_failure("Radarr", exc)
        return Outcome(STATUS_UNREACHABLE, "No answer at this address")
    if isinstance(exc, ValueError):
        return Outcome(STATUS_ERROR, "Unexpected response (not Radarr)")
    log_failure("Radarr", exc)
    return Outcome(STATUS_ERROR, "Unexpected error")


def _check_radarr_status(status: Any) -> Outcome | str | None:
    """Validate Radarr's system status payload: returns its version string (or None) when
    valid, or a failure :class:`Outcome`."""
    if not isinstance(status, dict):
        return Outcome(STATUS_ERROR, "Unexpected response (not Radarr)")
    app = status.get("appName")
    if isinstance(app, str) and app and app.lower() != "radarr":
        return Outcome(STATUS_ERROR, _scrub(f"Unexpected service ({app[:40]})"))
    version = status.get("version")
    return version[:40] if isinstance(version, str) else None


async def probe_radarr(client: RadarrClient, mapper: PathMapper | None) -> Outcome:
    """Radarr's status, then its root folders and their state here, through a connected
    client. Failures become an outcome; nothing is raised."""
    try:
        checked = _check_radarr_status(await client.get_system_status())
        if isinstance(checked, Outcome):
            return checked
        version = checked
    except Exception as exc:  # noqa: BLE001 - every failure is an outcome
        return radarr_failure(exc)
    # Radarr answered and took the key: it is connected whatever its root folders say. The
    # listing can be slow (Radarr measures each folder), so it has a longer limit of its own.
    try:
        root_folders = await client.get_root_folders(timeout=ROOT_FOLDERS_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - every failure is an outcome
        reason = radarr_failure(exc).detail or "no answer"
        return Outcome(STATUS_CONNECTED, f"Root folders unreadable: {reason}", version, None)
    folders = await _checked_folders(root_folders, mapper)
    return Outcome(STATUS_CONNECTED, None, version, folders)


async def try_radarr(
    address: str,
    api_key: str,
    *,
    mapper: PathMapper | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    proxy: ProxySettings | None = None,
    verify: bool = True,
) -> Outcome:
    """Test Radarr at ``address`` with ``api_key``: its status, then its root folders.
    ``verify`` false accepts any certificate (Radarr's own switch)."""
    remember_secret(api_key)
    client = RadarrClient(
        address,
        api_key,
        timeout=httpx.Timeout(TEST_TIMEOUT_S),
        transport=transport or http_proxy.transport(proxy, verify=verify),
    )
    await client.connect()
    try:
        return await probe_radarr(client, mapper)
    finally:
        await client.disconnect()


async def try_tmdb(
    token: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    proxy: ProxySettings | None = None,
) -> Outcome:
    """Test TMDB's read access token with one authenticated request."""
    remember_secret(token)
    try:
        async with httpx.AsyncClient(
            timeout=TEST_TIMEOUT_S,
            follow_redirects=False,
            transport=transport or http_proxy.transport(proxy),
        ) as client:
            response = await client.get(
                TMDB_CHECK_URL,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
    except httpx.TimeoutException:
        return Outcome(STATUS_UNREACHABLE, "No answer from TMDB within 5 s")
    except httpx.HTTPError as exc:
        log_failure("TMDB", exc)
        return Outcome(STATUS_UNREACHABLE, "No answer from TMDB")
    if response.status_code in (401, 403):
        return Outcome(STATUS_KEY_REFUSED, f"TMDB refused the token (HTTP {response.status_code})")
    if response.status_code != 200:
        return Outcome(STATUS_ERROR, f"TMDB answered HTTP {response.status_code}")
    return Outcome(STATUS_CONNECTED)


async def try_fanart(
    project_key: str,
    personal_key: str | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    proxy: ProxySettings | None = None,
) -> Outcome:
    """Test fanart.tv's keys with one request for a movie it knows."""
    from marquee.integrations.fanart import FanartClient, FanartKeyError  # noqa: PLC0415
    from marquee.integrations.sources.base import SourceFailedError  # noqa: PLC0415

    remember_secret(project_key)
    if personal_key:
        remember_secret(personal_key)
    client = FanartClient(
        project_key,
        personal_key,
        timeout=TEST_TIMEOUT_S,
        transport=transport or http_proxy.transport(proxy),
        retries=0,
    )
    try:
        await client.list_posters(FANART_CHECK_TMDB_ID)
    except FanartKeyError as exc:
        return Outcome(STATUS_KEY_REFUSED, _scrub(str(exc)))
    except httpx.TimeoutException:
        return Outcome(STATUS_UNREACHABLE, "No answer from fanart.tv within 5 s")
    except httpx.HTTPError as exc:
        log_failure("fanart.tv", exc)
        return Outcome(STATUS_UNREACHABLE, "No answer from fanart.tv")
    except SourceFailedError as exc:
        return Outcome(STATUS_ERROR, _scrub(str(exc)))
    finally:
        await client.close()
    return Outcome(STATUS_CONNECTED)


async def try_connection(
    kind: str,
    address: str | None,
    secret: str,
    *extra: str | None,
    mapper: PathMapper | None = None,
    proxy: ProxySettings | None = None,
    verify: bool = True,
) -> Outcome:
    """Test ``kind`` with these values. Routes reach the outside world only through here.
    ``mapper`` (Radarr only) is the library folders that apply, to judge its root folders;
    ``proxy`` is the outbound proxy in use; ``verify`` false (Radarr only) accepts any
    certificate."""
    if kind == KIND_RADARR:
        assert address is not None
        return await try_radarr(address, secret, mapper=mapper, proxy=proxy, verify=verify)
    if kind == KIND_FANART:
        return await try_fanart(secret, extra[0] if extra else None, proxy=proxy)
    return await try_tmdb(secret, proxy=proxy)


async def _folders_for(session: AsyncSession, kind: str) -> PathMapper | None:
    """The library folders that apply, for a test of Radarr (its root folders are judged
    against them); ``None`` for another kind or when none are set."""
    return await library_folders.mapper_or_none(session) if kind == KIND_RADARR else None


def _extra_arg(kind: str, extra: str | None) -> tuple[str | None, ...]:
    """fanart.tv's personal key, as :func:`try_connection` takes it (other kinds have none)."""
    return (extra,) if kind == KIND_FANART else ()


# ── Rows ──────────────────────────────────────────────────────────────────


def _cipher() -> SecretCipher:
    return SecretCipher.from_key_file()


def _unreadable(kind: str) -> str:
    return f"{_SECRET_NAMES[kind]} unreadable. Enter it again in Settings, Connections."


def reveal(row: Connection) -> str:
    """The row's secret in plain text, remembered for scrubbing; :class:`UnreadableError`
    when it cannot be decrypted."""
    try:
        value = _cipher().decrypt(row.secret)
    except SecretUnreadableError as exc:
        raise UnreadableError(_unreadable(row.kind)) from exc
    remember_secret(value)
    return value


def reveal_extra(row: Connection) -> str | None:
    """The row's second secret (fanart.tv's personal key) in plain text, or None."""
    if row.extra_secret is None:
        return None
    try:
        value = _cipher().decrypt(row.extra_secret)
    except SecretUnreadableError as exc:
        raise UnreadableError(_unreadable(row.kind)) from exc
    remember_secret(value)
    return value


def readable(row: Connection) -> bool:
    try:
        reveal(row)
    except UnreadableError:
        return False
    return True


async def rows_of(session: AsyncSession, kind: str) -> list[Connection]:
    return list(
        (
            await session.scalars(
                select(Connection).where(Connection.kind == kind).order_by(Connection.id)
            )
        ).all()
    )


def _env_values(kind: str) -> tuple[str | None, str] | None:
    """The environment's starting values for ``kind``: (address, secret), or None."""
    if kind == KIND_FANART:
        return None
    if kind == KIND_RADARR:
        url, key = settings.RADARR_URL, settings.RADARR_API_KEY
        if not url or key is None or not key.get_secret_value().strip():
            return None
        try:
            address = normalize_address(url)
        except AddressError:
            logger.warning(
                "CONNECTIONS | RADARR_URL is not an address Marquee fetches; not imported"
            )
            return None
        return address, key.get_secret_value().strip()
    token = settings.TMDB_READ_ACCESS_TOKEN
    if token is None or not token.get_secret_value().strip():
        return None
    return None, token.get_secret_value().strip()


def env_lines_set(kind: str) -> bool:
    """Whether the environment holds any of ``kind``'s starting values (never which)."""
    if kind == KIND_FANART:
        return False
    if kind == KIND_RADARR:
        return bool(settings.RADARR_URL) or settings.RADARR_API_KEY is not None
    return settings.TMDB_READ_ACCESS_TOKEN is not None


async def ensure_imported(session: AsyncSession, kind: str) -> Connection | None:
    """``kind``'s first row, imported once from the environment when there is none.

    Two processes may do this at once (the API and the worker starting together): the
    import takes an advisory lock and looks again, so exactly one row is made. It commits.
    """
    rows = await rows_of(session, kind)
    if rows:
        return rows[0]
    values = _env_values(kind)
    if values is None:
        return None
    await session.execute(select(func.pg_advisory_xact_lock(_IMPORT_LOCK_BASE + KINDS.index(kind))))
    rows = await rows_of(session, kind)
    if rows:
        await session.commit()
        return rows[0]
    address, secret = values
    remember_secret(secret)
    row = Connection(
        kind=kind,
        name=DEFAULT_NAMES[kind],
        address=address,
        secret=_cipher().encrypt(secret),
        secret_hint=hint_of(secret),
    )
    session.add(row)
    await session.commit()
    logger.info(
        "CONNECTIONS | %s imported from the environment; it is read from the database now", kind
    )
    return row


async def ensure_all_imported(session: AsyncSession) -> None:
    for kind in KINDS:
        await ensure_imported(session, kind)


@dataclass(frozen=True)
class RadarrDetails:
    id: int
    address: str
    api_key: str = field(repr=False)
    verify_tls: bool = True
    """False: any certificate is accepted from this Radarr (its card's switch)."""


async def resolve_radarr(session: AsyncSession) -> RadarrDetails:
    """Radarr's address and key: the one place every reader gets them.

    :class:`NotSetError` when there are none; :class:`UnreadableError` when the key cannot
    be decrypted.
    """
    row = await ensure_imported(session, KIND_RADARR)
    if row is None or not row.address:
        raise NotSetError("Radarr is not set. Enter its details in Settings, Connections.")
    return RadarrDetails(row.id, row.address, reveal(row), row.verify_tls)


async def resolve_tmdb_token(session: AsyncSession) -> str | None:
    """TMDB's read access token, or None when it is not set.

    :class:`UnreadableError` when it cannot be decrypted.
    """
    row = await ensure_imported(session, KIND_TMDB)
    return None if row is None else reveal(row)


@dataclass(frozen=True)
class FanartKeys:
    project_key: str = field(repr=False)
    personal_key: str | None = field(default=None, repr=False)


async def resolve_fanart_keys(session: AsyncSession) -> FanartKeys | None:
    """fanart.tv's keys, or None when they are not set.

    :class:`UnreadableError` when one cannot be decrypted.
    """
    rows = await rows_of(session, KIND_FANART)
    if not rows:
        return None
    return FanartKeys(reveal(rows[0]), reveal_extra(rows[0]))


async def resolve_with_own_engine() -> tuple[RadarrDetails | None, str | None]:
    """Radarr's details and TMDB's token with an engine of its own, for a command (the
    doctor). A kind that is not set, or cannot be read, is None."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            try:
                radarr: RadarrDetails | None = await resolve_radarr(session)
            except ConnectionDetailsError:
                radarr = None
            try:
                token = await resolve_tmdb_token(session)
            except ConnectionDetailsError:
                token = None
    finally:
        await engine.dispose()
    return radarr, token


def record(row: Connection, outcome: Outcome, *, now: datetime | None = None) -> None:
    """Write the outcome into the row's check fields (the caller commits)."""
    row.checked_at = now or datetime.now(UTC)
    row.status = outcome.status
    row.detail = _scrub(outcome.detail) if outcome.detail else None
    if outcome.app_version is not None or outcome.ok:
        row.app_version = outcome.app_version
    if row.kind == KIND_RADARR and outcome.folders is not None:
        row.folders = outcome.folders


async def record_by_id(session: AsyncSession, row_id: int, outcome: Outcome) -> None:
    """Write ``outcome`` into row ``row_id``'s check fields and commit; a gone row is left."""
    row = await session.get(Connection, row_id)
    if row is None:
        return
    record(row, outcome)
    await session.commit()


# ── What the page does ────────────────────────────────────────────────────


async def check(session: AsyncSession, row: Connection) -> Connection:
    """Test the stored row as it is and write its check fields."""
    try:
        secret = reveal(row)
    except UnreadableError:
        record(row, Outcome(STATUS_ERROR, UNREADABLE_DETAIL))
        await session.commit()
        return row
    try:
        extra = reveal_extra(row)
    except UnreadableError:
        record(row, Outcome(STATUS_ERROR, UNREADABLE_DETAIL))
        await session.commit()
        return row
    outcome = await try_connection(
        row.kind,
        row.address,
        secret,
        *_extra_arg(row.kind, extra),
        mapper=await _folders_for(session, row.kind),
        proxy=await proxy_settings.current(session),
        verify=row.verify_tls,
    )
    record(row, outcome)
    await session.commit()
    return row


async def light_check(session: AsyncSession, row: Connection) -> Outcome:
    """The lightest check of a stored row: Radarr's status alone (its root folders are not
    read, so the stored folder list stays as the last full check left it), or TMDB's one
    authenticated request, or fanart.tv's one request for a movie. Writes the check fields
    like :func:`check` and commits."""
    proxy = await proxy_settings.current(session)
    try:
        secret = reveal(row)
        extra = reveal_extra(row)
    except UnreadableError:
        outcome = Outcome(STATUS_ERROR, UNREADABLE_DETAIL)
    else:
        if row.kind == KIND_FANART:
            outcome = await try_fanart(secret, extra, proxy=proxy)
        elif row.kind == KIND_RADARR:
            assert row.address is not None
            remember_secret(secret)
            client = RadarrClient(
                row.address,
                secret,
                timeout=httpx.Timeout(TEST_TIMEOUT_S),
                transport=http_proxy.transport(proxy, verify=row.verify_tls),
            )
            await client.connect()
            try:
                checked = _check_radarr_status(await client.get_system_status())
                outcome = (
                    checked
                    if isinstance(checked, Outcome)
                    else Outcome(STATUS_CONNECTED, None, checked)
                )
            except Exception as exc:  # noqa: BLE001 - every failure is an outcome
                outcome = radarr_failure(exc)
            finally:
                await client.disconnect()
        else:
            outcome = await try_tmdb(secret, proxy=proxy)
    record(row, outcome)
    await session.commit()
    return outcome


@dataclass(frozen=True)
class Draft:
    """What the page sent: the values to test or save. ``secret`` None keeps the stored."""

    kind: str
    name: str
    address: str | None
    secret: str | None = field(repr=False)
    extra_secret: str | None = field(default=None, repr=False)
    """fanart.tv's personal key: None keeps the stored one, ``""`` removes it."""
    verify_tls: bool | None = None
    """Radarr's certificate validation: None keeps the stored value (on for a new one).
    :func:`verify_of` gives what applies."""


def draft(
    kind: str,
    *,
    name: str | None,
    address: str | None,
    secret: str | None,
    extra_secret: str | None = None,
    verify_tls: bool | None = None,
) -> Draft:
    """The typed values checked, or :class:`ConnectionDetailsError` with a plain reason."""
    if kind not in KINDS:
        raise ConnectionDetailsError("Unknown connection type")
    clean_address = normalize_address(address or "") if kind == KIND_RADARR else None
    clean_secret: str | None = None
    if secret is not None and secret != "":
        clean_secret = check_secret(secret, SECRET_LABELS[kind])
    clean_extra: str | None = None
    if kind == KIND_FANART and extra_secret is not None:
        clean_extra = check_secret(extra_secret, EXTRA_SECRET_LABEL) if extra_secret.strip() else ""
    return Draft(kind, check_name(kind, name), clean_address, clean_secret, clean_extra, verify_tls)


def verify_of(typed: Draft, row: Connection | None) -> bool:
    """Whether the certificate is checked: always, but for a Radarr at an ``https`` address
    whose switch is off (typed, else as stored on ``row``)."""
    if typed.kind != KIND_RADARR or not (typed.address or "").startswith("https://"):
        return True
    if typed.verify_tls is not None:
        return typed.verify_tls
    return row.verify_tls if row is not None else True


async def _extra_for(session: AsyncSession, typed: Draft, row_id: int | None) -> str | None:
    """The personal key to test with: the typed one, none when cleared, else the stored."""
    if typed.kind != KIND_FANART or typed.extra_secret == "":
        return None
    if typed.extra_secret is not None:
        return typed.extra_secret
    if row_id is None:
        return None
    row = await session.get(Connection, row_id)
    return reveal_extra(row) if row is not None and row.kind == typed.kind else None


async def secret_for(session: AsyncSession, typed: Draft, row_id: int | None) -> str:
    """The typed secret, or the stored one of row ``row_id`` when none was typed."""
    if typed.secret is not None:
        return typed.secret
    if row_id is None:
        raise _secret_required(SECRET_LABELS[typed.kind])
    row = await session.get(Connection, row_id)
    if row is None or row.kind != typed.kind:
        raise LookupError(row_id)
    check_reuse(row.address, typed.address)
    return reveal(row)


async def try_draft(session: AsyncSession, typed: Draft, row_id: int | None) -> Outcome:
    secret = await secret_for(session, typed, row_id)
    extra = await _extra_for(session, typed, row_id)
    row = await session.get(Connection, row_id) if row_id is not None else None
    return await try_connection(
        typed.kind,
        typed.address,
        secret,
        *_extra_arg(typed.kind, extra),
        mapper=await _folders_for(session, typed.kind),
        proxy=await proxy_settings.current(session),
        verify=verify_of(typed, row if row is not None and row.kind == typed.kind else None),
    )


async def create(session: AsyncSession, typed: Draft) -> tuple[Connection | None, Outcome]:
    """Save a new connection after a test passes. Returns (row, outcome); row is None when
    the test failed and nothing was saved. :class:`LimitError` past the kind's limit."""
    if typed.secret is None:
        raise _secret_required(SECRET_LABELS[typed.kind])
    count = await session.scalar(
        select(func.count()).select_from(Connection).where(Connection.kind == typed.kind)
    )
    if (count or 0) >= MAX_PER_KIND[typed.kind]:
        raise LimitError(
            f"{DEFAULT_NAMES[typed.kind]} connections: {MAX_PER_KIND[typed.kind]} maximum"
        )
    extra = typed.extra_secret or None
    outcome = await try_connection(
        typed.kind,
        typed.address,
        typed.secret,
        *_extra_arg(typed.kind, extra),
        mapper=await _folders_for(session, typed.kind),
        proxy=await proxy_settings.current(session),
        verify=verify_of(typed, None),
    )
    if not outcome.ok:
        return None, outcome
    row = Connection(
        kind=typed.kind,
        name=typed.name,
        address=typed.address,
        secret=_cipher().encrypt(typed.secret),
        secret_hint=hint_of(typed.secret),
        extra_secret=_cipher().encrypt(extra) if extra else None,
        extra_secret_hint=hint_of(extra) if extra else "",
        verify_tls=verify_of(typed, None),
    )
    record(row, outcome)
    session.add(row)
    await session.commit()
    logger.info("CONNECTIONS | %s %d saved", row.kind, row.id)
    return row, outcome


async def update(
    session: AsyncSession, row: Connection, typed: Draft
) -> tuple[Connection | None, Outcome]:
    """Save new values over ``row`` after a test passes; no secret typed keeps the stored,
    and only for the same scheme, host, and port (:func:`check_reuse`)."""
    if typed.secret is None:
        check_reuse(row.address, typed.address)
    secret = typed.secret if typed.secret is not None else reveal(row)
    extra = reveal_extra(row) if typed.extra_secret is None else typed.extra_secret or None
    verify = verify_of(typed, row)
    outcome = await try_connection(
        typed.kind,
        typed.address,
        secret,
        *_extra_arg(typed.kind, extra),
        mapper=await _folders_for(session, typed.kind),
        proxy=await proxy_settings.current(session),
        verify=verify,
    )
    if not outcome.ok:
        return None, outcome
    row.name = typed.name
    row.address = typed.address
    row.verify_tls = verify
    if typed.secret is not None:
        row.secret = _cipher().encrypt(typed.secret)
        row.secret_hint = hint_of(typed.secret)
    if typed.extra_secret is not None:
        row.extra_secret = _cipher().encrypt(extra) if extra else None
        row.extra_secret_hint = hint_of(extra) if extra else ""
    record(row, outcome)
    await session.commit()
    logger.info("CONNECTIONS | %s %d saved", row.kind, row.id)
    return row, outcome
