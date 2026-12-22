"""The Settings page's routes: the editable settings, "Run now", the dumps, the retention
preview, and the thumbnail clear. No answer holds a local path."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api import system
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, Job, JobSchedule
from marquee.maintenance import dumps

pytestmark = pytest.mark.db

NOON = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    movies = tmp_path / "movies"
    movies.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", folder)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [movies])
    system.storage_cache.drop()
    return folder


async def _stored(db_engine: AsyncEngine) -> dict[str, object]:
    async with create_session_factory(db_engine)() as session:
        return {row.key: row.value for row in await session.scalars(select(AppSetting))}


async def test_get_answers_the_values_in_effect_and_the_schedules(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, db_engine: AsyncEngine
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "missing")
    monkeypatch.setattr(settings, "RETENTION_INTERVAL_HOURS", 0)
    async with create_session_factory(db_engine)() as session:
        session.add(JobSchedule(name="library_sync", next_due_at=NOON))
        session.add(JobSchedule(name="retention", next_due_at=NOON))
        session.add(Job(kind="db_backup", job_class="maintenance", state="succeeded"))
        await session.commit()

    response = await client.get("/api/settings")

    assert response.status_code == 200
    body = response.json()
    assert body["values"]["deploy_policy"] == "missing"
    assert body["values"]["retention_interval_hours"] == 0
    by_name = {item["name"]: item for item in body["schedules"]}
    assert list(by_name) == ["library_sync", "poster_recovery", "db_backup", "retention"]
    assert by_name["library_sync"]["next_due_at"] is not None
    assert by_name["library_sync"]["last_job"] is None
    assert by_name["poster_recovery"]["setting"] == "poster_recovery_interval_hours"
    assert by_name["retention"]["next_due_at"] is None  # off: no next time
    assert by_name["db_backup"]["last_job"]["state"] == "succeeded"
    assert by_name["db_backup"]["setting"] == "db_backup_interval_hours"


async def test_put_saves_a_subset_and_answers_what_get_answers(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    response = await client.put(
        "/api/settings", json={"deploy_policy": "all", "retention_days": 30}
    )
    assert response.status_code == 200
    assert response.json()["values"]["deploy_policy"] == "all"
    assert response.json() == (await client.get("/api/settings")).json()
    assert await _stored(db_engine) == {"deploy_policy": "all", "retention_days": 30}


@pytest.mark.parametrize(
    "body",
    [
        {"db_backup_keep": 0},
        {"retention_days": 30, "sync_interval_minutes": 99999},
        {"poster_recovery_interval_hours": 721},
        {"poster_recovery_interval_hours": -1},
        {"deploy_policy": "sometimes"},
        {"run_new_movies": "yes"},
        {"sync_interval_minutes": True},
        {"retention_days": None},
        {"gpu_idle_time": 60},
        {"gpu_idle_seconds": 86401},
        {"gpu_child_max_rss_mb": -1},
        {"log_level": "INFO"},
        {"run_diagnostics": 1},
    ],
)
async def test_a_bad_value_refuses_the_whole_save(
    client: AsyncClient, db_engine: AsyncEngine, body: dict[str, object]
) -> None:
    response = await client.put("/api/settings", json=body)
    assert response.status_code == 422
    assert "99999" not in response.text and "sometimes" not in response.text
    assert await _stored(db_engine) == {}


async def test_run_now_queues_once_and_does_not_move_the_due_time(
    client: AsyncClient, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RETENTION_INTERVAL_HOURS", 0)
    async with create_session_factory(db_engine)() as session:
        session.add(JobSchedule(name="retention", next_due_at=NOON))
        await session.commit()

    first = await client.post("/api/schedules/retention/run")
    again = await client.post("/api/schedules/retention/run")

    assert first.status_code == 202 and again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    assert first.json()["kind"] == "retention"
    async with create_session_factory(db_engine)() as session:
        due = await session.scalar(
            select(JobSchedule.next_due_at).where(JobSchedule.name == "retention")
        )
    assert due == NOON

    recovery_first = await client.post("/api/schedules/poster_recovery/run")
    recovery_again = await client.post("/api/schedules/poster_recovery/run")
    assert recovery_first.status_code == 202 and recovery_again.status_code == 200
    assert recovery_first.json()["id"] == recovery_again.json()["id"]
    assert recovery_first.json()["kind"] == "poster_recovery"


async def test_back_up_now_asks_for_a_manual_dump(client: AsyncClient) -> None:
    queued = await client.post("/api/schedules/db_backup/run")
    assert queued.status_code == 202
    assert queued.json()["payload"] == {"kind": "manual"}


async def test_run_now_of_an_unknown_schedule_is_404(client: AsyncClient) -> None:
    assert (await client.post("/api/schedules/nope/run")).status_code == 404


async def test_the_backups_list_holds_names_never_paths(client: AsyncClient, data: Path) -> None:
    folder = settings.db_backups_dir
    folder.mkdir(parents=True)
    (folder / dumps.dump_name("scheduled", NOON, "0010")).write_bytes(b"x" * 10)
    (folder / dumps.dump_name("manual", datetime(2026, 12, 1, tzinfo=UTC), "0009")).write_bytes(
        b"y"
    )
    (folder / "notes.txt").write_bytes(b"not a dump")

    response = await client.get("/api/backups")

    assert response.status_code == 200
    found = response.json()["dumps"]
    assert [(d["name"], d["kind"], d["size_bytes"], d["revision"]) for d in found] == [
        ("marquee-20261215T120000Z-0010.dump", "scheduled", 10, "0010"),
        ("manual-20261201T000000Z-0009.dump", "manual", 1, "0009"),
    ]
    assert str(data) not in response.text


async def test_the_retention_preview_gives_counts_and_no_path(
    client: AsyncClient, data: Path
) -> None:
    thumbs = data / "cache" / "thumbs"
    thumbs.mkdir(parents=True)
    old = thumbs / ("a" * 64 + "-320.jpg")
    old.write_bytes(b"12345")
    os.utime(old, (0, 0))

    response = await client.get("/api/retention/preview")

    assert response.status_code == 200
    body = response.json()
    by_rule = {item["rule"]: item for item in body["rules"]}
    assert by_rule["thumbnails"] == {"rule": "thumbnails", "count": 1, "bytes": 5, "rows": 0}
    assert body["count"] == 1 and body["bytes"] == 5 and body["days"] == settings.RETENTION_DAYS
    assert "thumbs" not in response.text and str(data) not in response.text
    assert old.exists()  # a preview deletes nothing


async def test_a_refused_retention_preview_is_409(
    client: AsyncClient, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [data.parent])
    response = await client.get("/api/retention/preview")
    assert response.status_code == 409


async def test_clearing_thumbnails_stays_inside_the_thumbnail_folder(
    client: AsyncClient, data: Path, tmp_path: Path
) -> None:
    thumbs = data / "cache" / "thumbs"
    thumbs.mkdir(parents=True)
    for name in ("a-160.jpg", "b-320.jpg"):
        (thumbs / name).write_bytes(b"123")
    (thumbs / "inner").mkdir()
    (thumbs / "inner" / "kept.jpg").write_bytes(b"x")
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"mine")
    (thumbs / "link.jpg").symlink_to(outside)
    neighbour = data / "cache" / "embeddings" / "e.npy"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_bytes(b"keep")
    before = (await client.get("/api/system")).json()["storage"]["thumbnails"]

    response = await client.post("/api/storage/thumbnails/clear")

    assert response.status_code == 200
    assert response.json() == {"count": 2, "bytes": 6}
    assert sorted(p.name for p in thumbs.iterdir()) == ["inner", "link.jpg"]
    assert outside.read_bytes() == b"mine" and neighbour.exists()
    after = (await client.get("/api/system")).json()["storage"]["thumbnails"]
    assert before > after


async def test_the_system_summary_follows_saved_values(client: AsyncClient) -> None:
    await client.put(
        "/api/settings",
        json={"deploy_policy": "missing", "db_backup_keep": 3, "retention_days": 45},
    )
    body = (await client.get("/api/system")).json()
    assert body["settings"]["deploy_policy"] == "missing"
    assert body["backups"]["keep"] == 3
    assert body["retention"]["days"] == 45


async def test_the_poster_file_name_is_saved_like_the_others(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    assert (await client.get("/api/settings")).json()["values"]["poster_file_name"] == "poster"
    response = await client.put("/api/settings", json={"poster_file_name": "{filename}-poster"})
    assert response.status_code == 200
    assert response.json()["values"]["poster_file_name"] == "{filename}-poster"
    assert await _stored(db_engine) == {"poster_file_name": "{filename}-poster"}


@pytest.mark.parametrize(
    ("pattern", "says"),
    [
        ("poster.jpg", "Leave out the extension; .jpg is added."),
        ("a:b", "Not allowed in a file name: :"),
        ("{filename}{filename}", "{filename} may appear once."),
        ("", "Enter a name."),
        ("x" * 101, "at most 100 characters"),
    ],
)
async def test_a_refused_poster_file_name_says_why(
    client: AsyncClient, db_engine: AsyncEngine, pattern: str, says: str
) -> None:
    response = await client.put("/api/settings", json={"poster_file_name": pattern})
    assert response.status_code == 422
    assert says in response.text
    assert await _stored(db_engine) == {}


async def test_the_poster_name_route_gives_an_example_and_the_recorded_count(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    from marquee.db.models import Artwork, Movie

    empty = (await client.get("/api/settings/poster-name")).json()
    assert empty == {"example_movie_file": None, "posters_recorded": 0}
    now = datetime.now(UTC)
    async with create_session_factory(db_engine)() as session:
        for n, (title, file) in enumerate(
            [("Heat", "Sub/Heat (1995) [Bluray-1080p].mkv"), ("Alien", None)], start=1
        ):
            movie = Movie(
                radarr_id=n,
                title=title,
                sort_title=title.lower(),
                radarr_path=f"/radarr/{title}",
                has_file=file is not None,
                file_relative_path=file,
                last_seen_at=now,
            )
            session.add(movie)
            await session.flush()
            session.add(
                Artwork(
                    movie_id=movie.id,
                    artwork_kind="poster",
                    file_name="poster.jpg",
                    sha256="0" * 64,
                    size_bytes=1,
                    file_modified_at=now,
                    origin="library",
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
        await session.commit()

    response = await client.get("/api/settings/poster-name")
    assert response.json() == {
        "example_movie_file": "Heat (1995) [Bluray-1080p].mkv",
        "posters_recorded": 2,
    }


async def test_the_poster_source_switches_and_mediux_s_check(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.library import notifications

    info = await client.get("/api/settings/poster-sources")
    assert info.status_code == 200
    assert info.json() == {
        "fanart_enabled": True,
        "mediux_enabled": True,
        "mediux": {"status": "unchecked", "detail": None, "checked_at": None},
    }
    saved = await client.put("/api/settings", json={"provider_fanart_enabled": False})
    assert saved.json()["values"]["provider_fanart_enabled"] is False
    assert (await client.get("/api/settings/poster-sources")).json()["fanart_enabled"] is False

    async def down(proxy: object = None) -> tuple[str, str | None]:
        return "unreachable", "No answer from Mediux within 5 s"

    monkeypatch.setattr(notifications, "check_mediux", down)
    checked = await client.post("/api/settings/poster-sources/mediux/check")
    assert checked.status_code == 200
    body = checked.json()["mediux"]
    assert (body["status"], body["detail"]) == ("unreachable", "No answer from Mediux within 5 s")
    assert body["checked_at"] is not None


async def test_the_general_tab_values_are_saved_like_the_others(
    client: AsyncClient, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "LOG_LEVEL", "WARNING")
    monkeypatch.setattr(settings, "GPU_IDLE_SECONDS", 300)
    before = (await client.get("/api/settings")).json()["values"]
    assert before["log_level"] == "warning" and before["gpu_idle_seconds"] == 300
    assert before["run_diagnostics"] is False and before["gpu_child_max_rss_mb"] == 4096
    body = {"log_level": "debug", "run_diagnostics": True, "gpu_idle_seconds": 0}
    response = await client.put("/api/settings", json=body)
    assert response.status_code == 200
    values = response.json()["values"]
    assert {key: values[key] for key in body} == body
    assert await _stored(db_engine) == body


async def test_a_saved_log_level_applies_to_the_served_api_at_once(
    api_key: str, database_url: str, db_engine: AsyncEngine
) -> None:
    """The served API (``manage_logging``) sets its level at start and on a save; the
    in-process test client leaves the test's logging alone."""
    import logging

    from httpx import ASGITransport

    from marquee.api.app import create_app

    root = logging.getLogger()
    before = (root.level, [handler.level for handler in root.handlers])
    async with create_session_factory(db_engine)() as session:
        session.add(AppSetting(key="log_level", value="error"))
        await session.commit()
    app = create_app(database_url=database_url, manage_logging=True)
    try:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as served,
        ):
            assert root.level == logging.ERROR
            served.headers["X-Api-Key"] = api_key
            response = await served.put("/api/settings", json={"log_level": "debug"})
            assert response.status_code == 200
            assert root.level == logging.DEBUG
    finally:
        root.setLevel(before[0])
        for handler, level in zip(root.handlers, before[1], strict=False):
            handler.setLevel(level)


PROXY = {"proxy_enabled": True, "proxy_host": "proxy.example.com", "proxy_port": 3128}


async def test_the_proxy_is_saved_and_its_password_is_never_answered(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    before = (await client.get("/api/settings")).json()
    assert before["proxy_password"] == {"set": False, "hint": ""}
    assert before["values"]["proxy_enabled"] is False
    response = await client.put(
        "/api/settings",
        json={**PROXY, "proxy_ignored": "*.Corp.Example", "proxy_password": "proxy-pass-7781"},
    )
    assert response.status_code == 200
    assert "proxy-pass-7781" not in response.text
    body = response.json()
    assert body["proxy_password"] == {"set": True, "hint": "7781"}
    assert body["values"]["proxy_ignored"] == "*.corp.example"
    assert body == (await client.get("/api/settings")).json()
    stored = await _stored(db_engine)
    assert "proxy-pass-7781" not in str(stored)
    # Nothing protects the page while developer mode is on: not even the password's end.
    await client.put("/api/settings", json={"developer_mode": True})
    try:
        hidden = (await client.get("/api/settings")).json()["proxy_password"]
        assert hidden == {"set": True, "hint": ""}
    finally:
        await client.put("/api/settings", json={"developer_mode": False})


async def test_a_moved_proxy_needs_its_password_again(client: AsyncClient) -> None:
    await client.put("/api/settings", json={**PROXY, "proxy_password": "proxy-pass-7781"})
    moved = await client.put("/api/settings", json={"proxy_host": "other.example.com"})
    assert moved.status_code == 422
    assert "enter the password again" in moved.json()["detail"]
    cleared = await client.put(
        "/api/settings", json={"proxy_host": "other.example.com", "proxy_password": ""}
    )
    assert cleared.json()["proxy_password"] == {"set": False, "hint": ""}


@pytest.mark.parametrize(
    "body",
    [
        {"proxy_enabled": True},
        {"proxy_host": "http://proxy.example.com"},
        {"proxy_port": 0},
        {"proxy_kind": "socks5"},
        {"proxy_ignored": "*."},
        {"proxy_username": "a:b"},
    ],
)
async def test_a_value_that_is_not_a_proxy_s_is_refused(
    client: AsyncClient, body: dict[str, object]
) -> None:
    assert (await client.put("/api/settings", json=body)).status_code == 422


async def test_the_proxy_test_says_only_whether_tmdb_answered(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.integrations import http_proxy

    answers: list[str | None] = [None, "The proxy could not be reached"]
    tried: list[http_proxy.ProxySettings] = []

    async def fake(proxy: http_proxy.ProxySettings) -> str | None:
        tried.append(proxy)
        return answers[len(tried) - 1]

    monkeypatch.setattr(http_proxy, "try_proxy", fake)
    typed = {"kind": "http", "host": "proxy.example.com", "port": 3128, "password": "p-12345"}
    first = await client.post("/api/settings/proxy/test", json=typed)
    assert first.json() == {"ok": True, "detail": None}
    second = await client.post("/api/settings/proxy/test", json=typed)
    assert second.json() == {"ok": False, "detail": "The proxy could not be reached"}
    assert tried[0].password == "p-12345"
    # Nothing was saved by a test.
    assert (await client.get("/api/settings")).json()["values"]["proxy_host"] == ""
    bad = await client.post("/api/settings/proxy/test", json={**typed, "host": "a b"})
    assert bad.status_code == 422
    extra = await client.post("/api/settings/proxy/test", json={**typed, "x": 1})
    assert extra.status_code == 422


async def test_the_interface_preferences_are_saved_like_the_others(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    before = (await client.get("/api/settings")).json()["values"]
    assert (before["theme"], before["time_format"], before["date_format"]) == ("dark", "12", "mdy")
    body = {"theme": "auto", "time_format": "24", "date_format": "ymd"}
    response = await client.put("/api/settings", json=body)
    assert response.status_code == 200
    assert await _stored(db_engine) == body
    refused = await client.put("/api/settings", json={"theme": "sepia", "time_format": "24"})
    assert refused.status_code == 422
