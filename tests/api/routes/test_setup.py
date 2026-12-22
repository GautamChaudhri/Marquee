"""First-run setup's routes: the system check, the account, the state, and finishing."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api import setup_checks
from marquee.api.app import create_app
from marquee.api.auth import KeyCache
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Account, AppSetting, Connection
from marquee.fs.secrets import SecretCipher
from marquee.library import app_settings, folder_report, library_folders, processor
from marquee.ml.backends import Detection

pytestmark = pytest.mark.db

BODY = {"username": "owner", "password": "a long password"}


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def _from(
    database_url: str, api_key: str, limiter: WrongKeyLimiter
) -> AsyncIterator[AsyncClient]:
    app = create_app(
        database_url=database_url, wrong_keys=limiter, api_keys=KeyCache(fixed=api_key)
    )
    transport = ASGITransport(app=app, client=("172.18.0.5", 40000))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


async def _mark_set_up(db_engine: AsyncEngine) -> None:
    """What migration 0023 does for an installation that already holds movies."""
    async with create_session_factory(db_engine)() as session:
        session.add(AppSetting(key="setup_completed_at", value=datetime.now(UTC).isoformat()))
        await session.commit()


# ── The system check ──────────────────────────────────────────────────────


async def test_the_check_answers_without_a_credential_until_the_account_exists(
    client: AsyncClient, api_key: str
) -> None:
    response = await client.get("/api/setup/checks")
    assert response.status_code == 200
    body = response.json()
    assert [check["name"] for check in body["checks"]] == [
        "Database",
        "Worker",
        "Model files",
        "Processor",
        "Library mount",
    ]
    states = {check["name"]: check for check in body["checks"]}
    assert states["Database"] == {
        "name": "Database",
        "state": "passed",
        "line": "Connected",
        "blocking": True,
    }
    # No worker runs in the tests: setup cannot begin.
    assert states["Worker"]["state"] == "failed"
    assert states["Worker"]["blocking"] is True
    assert body["ready"] is False
    assert states["Library mount"]["state"] == "warning"
    assert states["Library mount"]["blocking"] is False

    made = await client.post("/api/setup/account", json=BODY)
    assert made.status_code == 201
    assert (await client.get("/api/setup/checks")).status_code == 401
    assert (
        await client.get("/api/setup/checks", headers={"X-Api-Key": api_key})
    ).status_code == 200
    token = made.json()["token"]
    assert (await client.get("/api/setup/checks", headers=_bearer(token))).status_code == 200


async def test_model_files_missing_ask_for_a_restart(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "CLIP_MODEL_PATH", str(tmp_path / "none.onnx"))
    checks = (await client.get("/api/setup/checks")).json()["checks"]
    models = next(check for check in checks if check["name"] == "Model files")
    assert models == {
        "name": "Model files",
        "state": "warning",
        "line": "Missing. Restart the Marquee container.",
        "blocking": False,
    }
    assert str(tmp_path) not in str(checks)


async def test_the_processor_row_follows_the_setting_and_the_workers_detection(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    async def row() -> tuple[str, str]:
        checks = (await client.get("/api/setup/checks")).json()["checks"]
        found = next(check for check in checks if check["name"] == "Processor")
        assert found["blocking"] is False
        return found["state"], found["line"]

    cpu = Detection(usable=True, device_name="A CPU", reason="always usable")
    gpu = Detection(usable=True, device_name="GeForce RTX 3070", reason="found")
    no_gpu = Detection(usable=False, device_name=None, reason="no NVIDIA GPU visible")
    sessions = create_session_factory(db_engine)

    assert await row() == ("warning", "Unknown until the worker starts.")
    async with sessions() as session:
        await processor.record_detection(session, {"nvidia": gpu, "cpu": cpu})
    assert await row() == ("passed", "NVIDIA GPU (GeForce RTX 3070)")
    async with sessions() as session:
        await processor.record_detection(session, {"nvidia": no_gpu, "cpu": cpu})
    assert await row() == ("passed", "CPU")
    async with sessions() as session:
        await app_settings.save(session, {processor.KEY: "nvidia"})
    assert await row() == ("warning", "Not usable: no NVIDIA GPU visible")


async def test_the_library_row_looks_at_the_folders_without_naming_them(
    client: AsyncClient, db_engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    library = tmp_path / "movies"
    library.mkdir()
    async with create_session_factory(db_engine)() as session:
        await library_folders.save(session, [library_folders.RootMapping("/movies", library)])
    checks = (await client.get("/api/setup/checks")).text
    assert '"name":"Library mount","state":"passed","line":"Readable and writable"' in checks
    assert str(library) not in checks
    library.rmdir()
    checks = (await client.get("/api/setup/checks")).json()["checks"]
    mount = next(check for check in checks if check["name"] == "Library mount")
    assert mount["state"] == "warning"
    assert mount["line"] == "Not readable from this container."


async def test_the_library_row_warns_that_posters_cannot_be_written(
    client: AsyncClient, db_engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def row() -> tuple[str, str, bool]:
        checks = (await client.get("/api/setup/checks")).json()["checks"]
        mount = next(check for check in checks if check["name"] == "Library mount")
        return mount["state"], mount["line"], mount["blocking"]

    async def roots(session: object) -> tuple[list[str], None]:
        return ["/movies/4K", "/movies/1080p"], None

    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(folder_report, "radarr_root_folders", roots)
    library = tmp_path / "movies"
    library.mkdir()
    async with create_session_factory(db_engine)() as session:
        await library_folders.save(session, [library_folders.RootMapping("/movies", library)])
    # The mapped folder is there and readable, and neither root folder is in it.
    assert await row() == ("warning", "Radarr's root folders found: 0 of 2.", False)
    (library / "4K").mkdir()
    (library / "1080p").mkdir(mode=0o555)
    try:
        assert await row() == ("warning", "Read-only. Posters cannot be written.", False)
    finally:
        (library / "1080p").chmod(0o755)
    assert await row() == ("passed", "Readable and writable", False)


async def test_before_the_folders_are_set_a_read_only_mount_is_said(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def line() -> str:
        checks = (await client.get("/api/setup/checks")).json()["checks"]
        return str(next(c for c in checks if c["name"] == "Library mount")["line"])

    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", "production")
    monkeypatch.setattr(setup_checks, "MOUNTED_LIBRARY", tmp_path)
    assert await line() == "Not set. Step 2 sets the library folders."
    tmp_path.chmod(0o555)
    try:
        assert await line() == (
            "Read-only. Posters cannot be written. Not set. Step 2 sets the library folders."
        )
    finally:
        tmp_path.chmod(0o755)


# ── The account ───────────────────────────────────────────────────────────


async def test_the_first_visitor_makes_the_account_and_is_signed_in(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    response = await client.post("/api/setup/account", json=BODY)
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"token", "expires_at"}
    token = response.json()["token"]
    assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 200
    assert (await client.get("/api/account", headers=_bearer(token))).json()["username"] == "owner"
    # The door closes for good.
    again = await client.post("/api/setup/account", json={**BODY, "username": "someone"})
    assert again.status_code == 409
    assert again.json() == {"detail": "An account exists already."}
    again = await client.post("/api/setup/account", json=BODY, headers=_bearer(token))
    assert again.status_code == 409
    async with create_session_factory(db_engine)() as session:
        assert len((await session.scalars(select(Account))).all()) == 1


async def test_a_refused_password_says_why_and_is_not_repeated(client: AsyncClient) -> None:
    for password, reason in [
        ("short", "Password: 8 characters minimum."),
        ("owner", "Password: 8 characters minimum."),
        ("OwnerOwner", "Password: must differ from the username."),
    ]:
        body = {"username": "OwnerOwner" if password == "OwnerOwner" else "owner"}
        response = await client.post("/api/setup/account", json={**body, "password": password})
        assert response.status_code == 422
        assert response.json() == {"detail": reason}
    blank = await client.post("/api/setup/account", json={"username": " ", "password": "x" * 9})
    assert blank.json() == {"detail": "Username: required."}
    long_password = "p" * 3000
    response = await client.post(
        "/api/setup/account", json={"username": "owner", "password": long_password}
    )
    assert response.status_code == 422
    assert long_password not in response.text


async def test_two_visitors_at_once_make_one_account(client: AsyncClient) -> None:
    answers = await asyncio.gather(
        *(
            client.post("/api/setup/account", json={**BODY, "username": f"user{i}"})
            for i in range(3)
        )
    )
    assert sorted(answer.status_code for answer in answers) == [201, 409, 409]


async def test_an_updated_installation_needs_the_key_or_a_session(
    client: AsyncClient, api_key: str, db_engine: AsyncEngine
) -> None:
    await _mark_set_up(db_engine)
    refused = await client.post("/api/setup/account", json=BODY)
    assert refused.status_code == 401
    assert refused.json() == {
        "detail": "This installation was set up before accounts existed. Enter the API key."
    }
    wrong = await client.post("/api/setup/account", json=BODY, headers={"X-Api-Key": "nope"})
    assert wrong.status_code == 401
    made = await client.post("/api/setup/account", json=BODY, headers={"X-Api-Key": api_key})
    assert made.status_code == 201


async def test_an_updated_installation_accepts_a_session_from_before_accounts(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    from marquee.library import api_access

    await _mark_set_up(db_engine)
    async with create_session_factory(db_engine)() as session:
        old_token, _ = await api_access.create_session(session)
    made = await client.post("/api/setup/account", json=BODY, headers=_bearer(old_token))
    assert made.status_code == 201


async def test_refused_attempts_at_the_account_count(
    api_key: str, database_url: str, db_engine: AsyncEngine
) -> None:
    limiter = WrongKeyLimiter(clock=_Clock())
    async for client in _from(database_url, api_key, limiter):
        assert (await client.post("/api/setup/account", json=BODY)).status_code == 201
        for _ in range(10):
            assert (await client.post("/api/setup/account", json=BODY)).status_code == 409
        assert (await client.post("/api/setup/account", json=BODY)).status_code == 429


# ── The state, and finishing ──────────────────────────────────────────────


@pytest.fixture
def nothing_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RADARR_URL", None)
    monkeypatch.setattr(settings, "RADARR_API_KEY", None)
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", None)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])


@pytest.mark.usefixtures("nothing_from_the_environment")
async def test_finishing_needs_the_four_and_happens_once(
    client: AsyncClient, db_engine: AsyncEngine, tmp_path: Path
) -> None:
    assert (await client.get("/api/setup/state")).status_code == 401
    assert (await client.post("/api/setup/complete")).status_code == 401
    token = (await client.post("/api/setup/account", json=BODY)).json()["token"]
    headers = _bearer(token)
    state = (await client.get("/api/setup/state", headers=headers)).json()
    assert state == {
        "complete": False,
        "completed_at": None,
        "missing": ["radarr", "library_folders", "tmdb"],
    }
    refused = await client.post("/api/setup/complete", headers=headers)
    assert refused.status_code == 409
    assert refused.json() == {
        "detail": "Missing: Radarr connection, library folders, TMDB connection."
    }
    cipher = SecretCipher.from_key_file()
    library = tmp_path / "movies"
    library.mkdir()
    async with create_session_factory(db_engine)() as session:
        for kind, address in (("radarr", "http://radarr.example:7878"), ("tmdb", None)):
            session.add(
                Connection(
                    kind=kind,
                    name=kind.title(),
                    address=address,
                    secret=cipher.encrypt("a-secret"),
                    secret_hint="cret",
                )
            )
        await session.commit()
        await library_folders.save(session, [library_folders.RootMapping("/movies", library)])
    done = await client.post("/api/setup/complete", headers=headers)
    assert done.status_code == 200
    first = done.json()
    assert first["complete"] is True
    assert first["missing"] == []
    again = await client.post("/api/setup/complete", headers=headers)
    assert again.json()["completed_at"] == first["completed_at"]
    assert (await client.get("/api/auth/state")).json()["setup_complete"] is True
