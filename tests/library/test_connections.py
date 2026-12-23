"""Connections to Radarr and TMDB: addresses, tests of a connection, the import from the
environment, the resolver, saves, and the sync's record. No test reaches the network: every
request goes to a stub transport."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.models import Connection
from marquee.fs.paths import PathMapper, RootMapping
from marquee.fs.secrets import SecretCipher
from marquee.library import connections
from marquee.library.connections import (
    AddressError,
    NotSetError,
    UnreadableError,
    folder_states,
    normalize_address,
)

RADARR_KEY = "radarr-key-0123456789-4f2a"
TMDB_TOKEN = "tmdb-token-abcdefghij-9c1e"
ADDRESS = "http://radarr.test:7878"


# ── The form's labels ─────────────────────────────────────────────────────

SETTINGS_TS = (
    Path(__file__).parents[2] / "frontend" / "src" / "lib" / "features" / "settings" / "settings.ts"
)


def test_a_refused_key_is_named_as_the_form_names_its_field() -> None:
    """The labels live here and in the web app: neither changes without the other."""
    source = SETTINGS_TS.read_text(encoding="utf-8")
    table = re.search(r"export const SECRET_LABELS\b[^=]*= \{(.*?)\};", source, re.DOTALL)
    assert table is not None
    assert dict(re.findall(r"(\w+): '([^']*)'", table[1])) == connections.SECRET_LABELS
    extra = re.search(r"export const PERSONAL_KEY_LABEL = '([^']*)';", source)
    assert extra is not None and extra[1] == connections.EXTRA_SECRET_LABEL
    assert set(connections.SECRET_LABELS) == set(connections.KINDS)


# ── Addresses ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("http://radarr.test:7878/", "http://radarr.test:7878"),
        ("  https://Radarr.Test/radarr/  ", "https://radarr.test/radarr"),
        ("http://192.168.1.5:7878", "http://192.168.1.5:7878"),
        ("http://[::1]:7878/", "http://[::1]:7878"),
    ],
)
def test_an_address_is_kept_tidy(typed: str, kept: str) -> None:
    assert normalize_address(typed) == kept


@pytest.mark.parametrize(
    ("typed", "reason"),
    [
        ("", "Address: Required"),
        ("radarr.test:7878", "Address: Must start with http:// or https://"),
        ("ftp://radarr.test", "Address: Must start with http:// or https://"),
        ("file:///etc/passwd", "Address: Must start with http:// or https://"),
        ("http://user:pass@radarr.test", "Address: Must not contain a user name or password"),
        ("http://radarr.test/?apikey=x", "Address: Query and fragment not allowed"),
        ("http://radarr.test:99999", "Address: Invalid"),
        ("http://radarr test", "Address: Spaces and control characters not allowed"),
        ("http://", "Address: Host required"),
        ("http://" + "a" * 2000, "Address: Too long"),
    ],
)
def test_an_address_the_server_will_not_fetch_is_refused(typed: str, reason: str) -> None:
    with pytest.raises(AddressError, match=f"^{reason}$"):
        normalize_address(typed)


# ── Testing Radarr and TMDB ───────────────────────────────────────────────


def _radarr(
    *,
    status: int = 200,
    body: Any = None,
    folders: Any = None,
    fail: Exception | None = None,
    seen: list[httpx.Request] | None = None,
) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if fail is not None:
            raise fail
        if request.url.path.endswith("/rootfolder"):
            return httpx.Response(200, json=folders if folders is not None else [])
        return httpx.Response(
            status, json=body if body is not None else {"appName": "Radarr", "version": "7.0.3"}
        )

    return httpx.MockTransport(handle)


def _mapper(root: Path) -> PathMapper:
    return PathMapper([RootMapping(PurePosixPath("/movies"), root)])


async def test_radarr_connected_reports_its_version_and_folders(tmp_path: Path) -> None:
    (tmp_path / "1080p").mkdir()
    seen: list[httpx.Request] = []
    transport = _radarr(
        folders=[
            {"path": "/movies/1080p"},
            {"path": "/movies/4K"},
            {"path": "/elsewhere/movies"},
        ],
        seen=seen,
    )
    outcome = await connections.try_radarr(
        ADDRESS, RADARR_KEY, mapper=_mapper(tmp_path), transport=transport
    )
    assert (outcome.status, outcome.app_version, outcome.detail) == ("connected", "7.0.3", None)
    assert outcome.folders == [
        {"path": "/movies/1080p", "state": "readable"},
        {"path": "/movies/4K", "state": "not_readable"},
        {"path": "/elsewhere/movies", "state": "not_mapped"},
    ]
    # Reading only: two GETs, the key in the header and never in the address.
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", "/api/v3/system/status"),
        ("GET", "/api/v3/rootfolder"),
    ]
    assert all(r.headers["X-Api-Key"] == RADARR_KEY and RADARR_KEY not in str(r.url) for r in seen)


@pytest.mark.parametrize(
    ("transport", "status", "detail"),
    [
        (_radarr(status=401), "key_refused", "HTTP 401"),
        (_radarr(status=403), "key_refused", "HTTP 403"),
        (_radarr(status=404), "error", "No Radarr API"),
        (_radarr(status=301), "error", "Redirect"),
        (_radarr(status=500), "error", "HTTP 500"),
        (
            _radarr(body={"appName": "Sonarr", "version": "4"}),
            "error",
            r"Unexpected service (Sonarr)",
        ),
        (_radarr(fail=httpx.ConnectError("refused")), "unreachable", "No answer"),
        (_radarr(fail=httpx.ConnectTimeout("slow")), "unreachable", "within 5 s"),
        (_radarr(fail=httpx.RemoteProtocolError("bad")), "unreachable", "No answer"),
    ],
)
async def test_radarr_failures_are_outcomes(
    transport: httpx.MockTransport, status: str, detail: str, tmp_path: Path
) -> None:
    outcome = await connections.try_radarr(
        ADDRESS, RADARR_KEY, mapper=_mapper(tmp_path), transport=transport
    )
    assert outcome.status == status
    assert outcome.detail is not None and detail in outcome.detail
    assert RADARR_KEY not in outcome.detail


async def test_slow_root_folders_leave_radarr_connected(tmp_path: Path) -> None:
    """Radarr answered and took the key; only its folder listing failed."""
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/rootfolder"):
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={"appName": "Radarr", "version": "7.0.3"})

    outcome = await connections.try_radarr(
        ADDRESS, RADARR_KEY, mapper=_mapper(tmp_path), transport=httpx.MockTransport(handle)
    )
    assert (outcome.status, outcome.app_version, outcome.folders) == ("connected", "7.0.3", None)
    assert outcome.detail is not None and "Root folders unreadable" in outcome.detail
    # The listing has a longer limit than the 5 s for reaching Radarr.
    assert seen[1].extensions["timeout"]["read"] == connections.ROOT_FOLDERS_TIMEOUT_S
    assert seen[0].extensions["timeout"]["read"] == connections.TEST_TIMEOUT_S


def test_folder_states_without_a_mapping_are_not_mapped() -> None:
    assert folder_states([{"path": "/a"}, {"nope": 1}, "x"], None) == [
        {"path": "/a", "state": "not_mapped"}
    ]


def _tmdb(status: int = 200, fail: Exception | None = None, seen: list | None = None) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if fail is not None:
            raise fail
        return httpx.Response(status, json={"success": status == 200})

    return httpx.MockTransport(handle)


@pytest.mark.parametrize(
    ("transport", "status"),
    [
        (_tmdb(200), "connected"),
        (_tmdb(401), "key_refused"),
        (_tmdb(503), "error"),
        (_tmdb(fail=httpx.ConnectError("down")), "unreachable"),
        (_tmdb(fail=httpx.ReadTimeout("slow")), "unreachable"),
    ],
)
async def test_tmdb_outcomes(transport: Any, status: str) -> None:
    outcome = await connections.try_tmdb(TMDB_TOKEN, transport=transport)
    assert outcome.status == status


async def test_the_log_names_the_error_behind_no_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    down = httpx.ConnectError(f"refused {TMDB_TOKEN}")
    radarr = await connections.try_radarr(
        ADDRESS, RADARR_KEY, transport=_radarr(fail=httpx.ConnectError(f"refused {RADARR_KEY}"))
    )
    tmdb = await connections.try_tmdb(TMDB_TOKEN, transport=_tmdb(fail=down))
    fanart = await connections.try_fanart("project-key", transport=_tmdb(fail=down))
    assert [radarr.detail, tmdb.detail, fanart.detail] == [
        "No answer at this address",
        "No answer from TMDB",
        "No answer from fanart.tv",
    ]
    for name in ("Radarr", "TMDB", "fanart.tv"):
        assert f"the {name} test failed: ConnectError: refused ***" in caplog.text
    assert TMDB_TOKEN not in caplog.text and RADARR_KEY not in caplog.text


async def test_tmdb_is_asked_once_with_the_bearer_token() -> None:
    seen: list[httpx.Request] = []
    await connections.try_tmdb(TMDB_TOKEN, transport=_tmdb(seen=seen))
    (request,) = seen
    assert str(request.url) == connections.TMDB_CHECK_URL
    assert request.headers["Authorization"] == f"Bearer {TMDB_TOKEN}"


async def test_a_tested_key_is_scrubbed_from_then_on() -> None:
    from marquee.jobs import worker

    await connections.try_tmdb(TMDB_TOKEN, transport=_tmdb(401))
    assert TMDB_TOKEN not in worker.scrub(f"failed with {TMDB_TOKEN}")


# ── The database: import once, resolve, save ──────────────────────────────


@pytest.fixture
def env_values(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def set_values(*, radarr: bool = True, tmdb: bool = True) -> None:
        monkeypatch.setattr(settings, "RADARR_URL", ADDRESS + "/" if radarr else None)
        monkeypatch.setattr(settings, "RADARR_API_KEY", SecretStr(RADARR_KEY) if radarr else None)
        monkeypatch.setattr(
            settings, "TMDB_READ_ACCESS_TOKEN", SecretStr(TMDB_TOKEN) if tmdb else None
        )

    set_values(radarr=False, tmdb=False)
    return set_values


async def _rows(session: AsyncSession) -> list[Connection]:
    return list((await session.scalars(select(Connection).order_by(Connection.id))).all())


@pytest.mark.db
async def test_the_environment_is_imported_once(
    db_session: AsyncSession, env_values: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    env_values()
    caplog.set_level(logging.DEBUG)
    details = await connections.resolve_radarr(db_session)
    assert (details.address, details.api_key) == (ADDRESS, RADARR_KEY)
    assert await connections.resolve_tmdb_token(db_session) == TMDB_TOKEN
    rows = await _rows(db_session)
    assert [(r.kind, r.name, r.address, r.secret_hint) for r in rows] == [
        ("radarr", "Radarr", ADDRESS, "4f2a"),
        ("tmdb", "TMDB", None, "9c1e"),
    ]
    assert all(
        RADARR_KEY.encode() not in r.secret and TMDB_TOKEN.encode() not in r.secret for r in rows
    )
    assert RADARR_KEY not in repr(details)
    assert RADARR_KEY not in caplog.text and TMDB_TOKEN not in caplog.text


@pytest.mark.db
async def test_after_the_import_the_environment_is_not_read(
    db_session: AsyncSession, env_values: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    env_values()
    await connections.resolve_radarr(db_session)
    monkeypatch.setattr(settings, "RADARR_URL", "http://changed.test")
    monkeypatch.setattr(settings, "RADARR_API_KEY", SecretStr("a-changed-key-in-env"))
    details = await connections.resolve_radarr(db_session)
    assert (details.address, details.api_key) == (ADDRESS, RADARR_KEY)
    assert len(await _rows(db_session)) == 1  # only Radarr was resolved


@pytest.mark.db
async def test_a_row_without_environment_values_is_read(
    db_session: AsyncSession, env_values: Callable[..., None]
) -> None:
    db_session.add(
        Connection(
            kind="radarr",
            name="Radarr",
            address=ADDRESS,
            secret=SecretCipher.from_key_file().encrypt(RADARR_KEY),
            secret_hint="4f2a",
        )
    )
    await db_session.commit()
    assert (await connections.resolve_radarr(db_session)).api_key == RADARR_KEY


@pytest.mark.db
async def test_neither_a_row_nor_environment_values_is_not_set(
    db_session: AsyncSession, env_values: Callable[..., None]
) -> None:
    with pytest.raises(NotSetError):
        await connections.resolve_radarr(db_session)
    assert await connections.resolve_tmdb_token(db_session) is None
    assert await _rows(db_session) == []


@pytest.mark.db
async def test_two_processes_importing_at_once_make_one_row(
    db_engine: AsyncEngine, env_values: Callable[..., None]
) -> None:
    from marquee.db.engine import create_session_factory

    env_values()
    sessions = create_session_factory(db_engine)

    async def resolve() -> str:
        async with sessions() as session:
            return (await connections.resolve_radarr(session)).api_key

    assert await asyncio.gather(*(resolve() for _ in range(6))) == [RADARR_KEY] * 6
    async with sessions() as session:
        assert [r.kind for r in await _rows(session)] == ["radarr"]


@pytest.mark.db
async def test_an_unreadable_secret_is_not_a_crash(
    db_session: AsyncSession, env_values: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    env_values()
    await connections.resolve_radarr(db_session)
    settings.connections_key_path.unlink()  # the key file is lost; a new one is made
    with pytest.raises(
        UnreadableError, match="Radarr API key unreadable. Enter it again in Settings, Connections."
    ):
        await connections.resolve_radarr(db_session)
    (row,) = [r for r in await _rows(db_session) if r.kind == "radarr"]
    assert not connections.readable(row)
    checked = await connections.check(db_session, row)
    assert (checked.status, checked.detail) == ("error", "Enter the key again.")

    async def connected(
        kind: str, address: str | None, secret: str, *, mapper: object = None, **_: object
    ) -> connections.Outcome:
        return connections.Outcome("connected", None, "7.0.3", [])

    monkeypatch.setattr(connections, "try_connection", connected)
    typed = connections.draft("radarr", name=None, address=ADDRESS, secret="a-new-key-123456")
    saved, _ = await connections.update(db_session, row, typed)
    assert saved is not None
    assert (await connections.resolve_radarr(db_session)).api_key == "a-new-key-123456"


@pytest.mark.db
async def test_a_save_tests_first_and_refuses_a_failure(
    db_session: AsyncSession, env_values: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes = [connections.Outcome("key_refused", "Radarr refused the API key (HTTP 401)")]
    tested: list[tuple] = []

    async def fake(
        kind: str, address: str | None, secret: str, *, mapper: object = None, **_: object
    ) -> connections.Outcome:
        tested.append((kind, address, secret))
        return outcomes[-1]

    monkeypatch.setattr(connections, "try_connection", fake)
    typed = connections.draft("radarr", name=" Home ", address=ADDRESS + "/", secret=RADARR_KEY)
    row, outcome = await connections.create(db_session, typed)
    assert row is None and outcome.status == "key_refused"
    assert await _rows(db_session) == []

    outcomes.append(
        connections.Outcome("connected", None, "7.0.3", [{"path": "/m", "state": "readable"}])
    )
    row, _ = await connections.create(db_session, typed)
    assert row is not None
    assert (row.name, row.address, row.status, row.app_version) == (
        "Home",
        ADDRESS,
        "connected",
        "7.0.3",
    )
    assert row.folders == [{"path": "/m", "state": "readable"}]
    with pytest.raises(connections.LimitError):
        await connections.create(db_session, typed)

    # An update with no key keeps the stored one, and tests with it, at the same origin.
    moved = ADDRESS + "/radarr"
    renamed = connections.draft("radarr", name="Den", address=moved, secret=None)
    saved, _ = await connections.update(db_session, row, renamed)
    assert saved is not None and saved.address == moved and saved.secret_hint == "4f2a"
    assert tested[-1] == ("radarr", moved, RADARR_KEY)

    # At another scheme, host, or port the stored key is not sent: it must be typed again.
    asked = len(tested)
    elsewhere = connections.draft("radarr", name=None, address="http://attacker.test", secret=None)
    with pytest.raises(connections.AddressChangedError, match="Address changed"):
        await connections.update(db_session, saved, elsewhere)
    assert len(tested) == asked
    assert (await _rows(db_session))[0].address == moved


@pytest.mark.parametrize(
    ("stored", "typed", "same"),
    [
        ("http://radarr.test:7878", "http://radarr.test:7878/radarr", True),
        ("http://radarr.test", "http://radarr.test:80", True),
        ("https://radarr.test", "https://RADARR.test:443/", True),
        ("http://radarr.test:7878", "http://evil.test:7878", False),
        ("http://radarr.test:7878", "http://radarr.test:7879", False),
        ("http://radarr.test:7878", "https://radarr.test:7878", False),
        ("http://radarr.test", "http://radarr.test.evil.test", False),
    ],
)
def test_same_origin_is_scheme_host_and_port(stored: str, typed: str, same: bool) -> None:
    assert connections.same_origin(stored, typed) is same


# ── The sync writes the check fields ──────────────────────────────────────


@pytest.fixture
def sync_setup(
    database_url: str,
    db_engine: AsyncEngine,
    env_values: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Callable[[httpx.MockTransport], None]:
    from marquee.db import engine as engine_module
    from marquee.integrations import arr

    env_values()
    (tmp_path / "1080p").mkdir()
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [tmp_path])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/movies")])
    real_engine = engine_module.create_engine
    monkeypatch.setattr(engine_module, "create_engine", lambda url=None: real_engine(database_url))
    real_client = arr.RadarrClient

    def use(transport: httpx.MockTransport) -> None:
        monkeypatch.setattr(
            arr,
            "RadarrClient",
            lambda address, key, **_: real_client(address, key, transport=transport),
        )

    return use


async def _radarr_row(db_engine: AsyncEngine) -> Connection:
    from marquee.db.engine import create_session_factory

    async with create_session_factory(db_engine)() as session:
        return (await session.scalars(select(Connection).where(Connection.kind == "radarr"))).one()


@pytest.mark.db
async def test_a_sync_records_radarr_connected(
    sync_setup: Callable[[httpx.MockTransport], None],
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.library import sync

    sync_setup(_radarr(folders=[{"path": "/movies/1080p"}]))

    async def fake_sync(**kwargs: Any) -> sync.SyncReport:
        return sync.SyncReport(dry_run=False)

    monkeypatch.setattr(sync, "sync_library", fake_sync)
    await sync.sync_from_settings()
    row = await _radarr_row(db_engine)
    assert (row.status, row.app_version, row.checked_at is not None) == ("connected", "7.0.3", True)
    assert row.folders == [{"path": "/movies/1080p", "state": "readable"}]


@pytest.mark.db
async def test_a_sync_with_a_refused_key_records_it_and_shows_no_key(
    sync_setup: Callable[[httpx.MockTransport], None],
    db_engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from marquee.jobs import worker
    from marquee.library import sync

    caplog.set_level(logging.DEBUG)
    sync_setup(_radarr(status=401))
    with pytest.raises(sync.SyncError) as failure:
        await sync.sync_from_settings()
    row = await _radarr_row(db_engine)
    assert row.status == "key_refused"
    # What a job row would hold, and what the log holds, carry no key.
    assert RADARR_KEY not in worker.scrub(f"{failure.value} {RADARR_KEY}")
    assert RADARR_KEY not in str(failure.value) and RADARR_KEY not in (row.detail or "")
    assert RADARR_KEY not in caplog.text


@pytest.mark.db
async def test_a_sync_that_loses_radarr_records_unreachable(
    sync_setup: Callable[[httpx.MockTransport], None],
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.integrations.arr.exceptions import ArrConnectionError
    from marquee.library import sync

    sync_setup(_radarr(folders=[]))

    async def lost(**kwargs: Any) -> sync.SyncReport:
        try:
            raise ArrConnectionError("Radarr request timed out.")
        except ArrConnectionError as exc:
            raise sync.SyncUnavailableError("Radarr did not answer") from exc

    monkeypatch.setattr(sync, "sync_library", lost)
    with pytest.raises(sync.SyncUnavailableError):
        await sync.sync_from_settings()
    assert (await _radarr_row(db_engine)).status == "unreachable"


@pytest.mark.db
@pytest.mark.parametrize(
    ("fail", "says"),
    [
        (httpx.ReadTimeout("slow"), "Radarr request timed out"),
        (httpx.ConnectError("refused"), f"Radarr unreachable at {ADDRESS}"),
    ],
)
async def test_a_sync_tells_a_timeout_from_no_answer(
    sync_setup: Callable[[httpx.MockTransport], None], fail: Exception, says: str
) -> None:
    from marquee.library import sync

    sync_setup(_radarr(fail=fail))
    with pytest.raises(sync.SyncUnavailableError) as failure:
        await sync.sync_from_settings()
    assert str(failure.value) == says


@pytest.mark.db
async def test_a_sync_without_radarr_says_where_to_set_it(
    sync_setup: Callable[[httpx.MockTransport], None], env_values: Callable[..., None]
) -> None:
    from marquee.library import sync

    env_values(radarr=False)
    with pytest.raises(sync.SyncError, match="Enter its details in Settings, Connections."):
        await sync.sync_from_settings()


@pytest.mark.db
async def test_light_check_rejects_non_radarr_service(
    db_session: AsyncSession, env_values: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    env_values()
    await connections.resolve_radarr(db_session)
    (row,) = await _rows(db_session)

    class _FakeRadarr:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def get_system_status(self) -> dict[str, Any]:
            return {"appName": "Sonarr", "version": "4.0"}

    monkeypatch.setattr(connections, "RadarrClient", _FakeRadarr)
    outcome = await connections.light_check(db_session, row)
    assert outcome.status == "error"
    assert outcome.detail is not None and outcome.detail == "Unexpected service (Sonarr)"


# ── Radarr's certificate switch, and the outbound proxy ───────────────────


def _radarr_site(site: Any) -> None:
    site.answers["/api/v3/system/status"] = (
        200,
        {"Content-Type": "application/json"},
        b'{"appName": "Radarr", "version": "7.0.3"}',
    )
    site.answers["/api/v3/rootfolder"] = (200, {"Content-Type": "application/json"}, b"[]")


async def test_certificate_validation_off_accepts_a_radarr_certificate_of_its_own(
    tls_site: Any,
) -> None:
    _radarr_site(tls_site)
    address = f"https://127.0.0.1:{tls_site.port}"
    refused = await connections.try_radarr(address, RADARR_KEY)
    assert refused.status != "connected"
    assert tls_site.requests == []
    accepted = await connections.try_radarr(address, RADARR_KEY, verify=False)
    assert (accepted.status, accepted.app_version) == ("connected", "7.0.3")


async def test_radarr_goes_through_the_proxy_unless_it_is_local(
    fake_proxy: Any, tls_site: Any
) -> None:
    from marquee.integrations.http_proxy import ProxySettings

    _radarr_site(tls_site)
    fake_proxy.routes["radarr.example.com"] = ("127.0.0.1", tls_site.port)
    proxy = ProxySettings(kind="http", host="127.0.0.1", port=fake_proxy.port)
    outcome = await connections.try_radarr(
        "https://radarr.example.com", RADARR_KEY, proxy=proxy, verify=False
    )
    assert outcome.status == "connected"
    # Its status, then its root folders: one tunnel each, as the site closes each.
    assert fake_proxy.targets == ["radarr.example.com:443"] * 2
    # A Radarr on this machine or the local network skips it.
    local = await connections.try_radarr(
        f"https://127.0.0.1:{tls_site.port}", RADARR_KEY, proxy=proxy, verify=False
    )
    assert local.status == "connected"
    assert len(fake_proxy.seen) == 2


def test_only_an_https_radarr_can_stop_checking_its_certificate() -> None:
    https = connections.draft(
        "radarr", name=None, address="https://radarr.test", secret=None, verify_tls=False
    )
    http = connections.draft("radarr", name=None, address=ADDRESS, secret=None, verify_tls=False)
    tmdb = connections.draft("tmdb", name=None, address=None, secret=None, verify_tls=False)
    assert connections.verify_of(https, None) is False
    assert connections.verify_of(http, None) is True
    assert connections.verify_of(tmdb, None) is True
    kept = connections.draft("radarr", name=None, address="https://radarr.test", secret=None)
    assert connections.verify_of(kept, None) is True
    assert connections.verify_of(kept, Connection(kind="radarr", verify_tls=False)) is False
