"""The settings store: a saved value wins, nothing saved falls back to the environment, and
a save is all or nothing. Against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

import ast
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, JobSchedule
from marquee.library import app_settings

PACKAGE = Path(app_settings.__file__).resolve().parents[1]
ENV_NAMES = {spec.env for spec in app_settings.SPECS.values()}


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


async def _rows(session: AsyncSession) -> dict[str, object]:
    found = {row.key: row.value for row in await session.scalars(select(AppSetting))}
    await session.commit()
    return found


async def _due(session: AsyncSession, name: str) -> datetime | None:
    found = await session.scalar(
        select(JobSchedule.next_due_at).where(JobSchedule.name == name),
        execution_options={"populate_existing": True},
    )
    await session.commit()
    return found


@pytest.mark.parametrize(
    ("key", "value", "says"),
    [
        (
            "proxy_ignored",
            "radarr.test:80",
            "Bypass for other addresses: radarr.test:80: Host only · Port: Separate field",
        ),
        ("proxy_ignored", "x" * 2001, "Bypass for other addresses: 2000 characters maximum"),
        ("proxy_username", "a:b", "Not allowed: Colon, control characters"),
        ("poster_file_name", "poster.", "Not allowed at the end: Dot, space"),
    ],
)
def test_a_refused_value_names_its_field_once(key: str, value: str, says: str) -> None:
    with pytest.raises(app_settings.SettingError) as refused:
        app_settings.validate(key, value)
    assert str(refused.value) == says


def test_the_settings_and_their_bounds() -> None:
    assert app_settings.KEYS == (
        "run_type",
        "deploy_policy",
        "run_new_movies",
        "poster_file_name",
        "provider_fanart_enabled",
        "provider_mediux_enabled",
        "sync_interval_minutes",
        "poster_recovery_interval_hours",
        "db_backup_interval_hours",
        "db_backup_keep",
        "retention_interval_hours",
        "retention_days",
        "log_level",
        "run_diagnostics",
        "processor",
        "gpu_idle_seconds",
        "gpu_child_max_rss_mb",
        "developer_mode",
        "proxy_enabled",
        "proxy_kind",
        "proxy_host",
        "proxy_port",
        "proxy_username",
        "proxy_ignored",
        "proxy_bypass_local",
        "theme",
        "time_format",
        "date_format",
    )
    # Developer mode has no environment variable of any kind.
    assert app_settings.SPECS["developer_mode"].env is None
    assert app_settings.fallback("developer_mode") is False
    bounds = {
        key: (spec.low, spec.high) for key, spec in app_settings.SPECS.items() if spec.kind == "int"
    }
    assert bounds == {
        "sync_interval_minutes": (0, 10080),
        "poster_recovery_interval_hours": (0, 720),
        "db_backup_interval_hours": (0, 720),
        "db_backup_keep": (1, 365),
        "retention_interval_hours": (0, 720),
        "retention_days": (1, 3650),
        "gpu_idle_seconds": (0, 86400),
        "gpu_child_max_rss_mb": (0, 65536),
        "proxy_port": (1, 65535),
    }
    # The proxy's switches and values are the Settings page's only.
    assert all(spec.env is None for key, spec in app_settings.SPECS.items() if "proxy" in key)
    # So are the web app's: dark, a 12-hour clock, and "Dec 20, 2026" until the page says.
    assert [
        (app_settings.SPECS[key].env, app_settings.fallback(key))
        for key in ("theme", "time_format", "date_format")
    ] == [(None, "dark"), (None, "12"), (None, "mdy")]
    assert app_settings.INTERVAL_OF_SCHEDULE == {
        "library_sync": "sync_interval_minutes",
        "poster_recovery": "poster_recovery_interval_hours",
        "db_backup": "db_backup_interval_hours",
        "retention": "retention_interval_hours",
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("deploy_policy", "sometimes"),
        ("run_new_movies", 1),
        ("run_new_movies", "yes"),
        ("sync_interval_minutes", -1),
        ("sync_interval_minutes", 10081),
        ("sync_interval_minutes", True),
        ("sync_interval_minutes", 6.5),
        ("db_backup_keep", 0),
        ("retention_days", 3651),
        ("gpu_idle_time", 10),
        ("gpu_idle_seconds", -1),
        ("gpu_idle_seconds", 86401),
        ("gpu_child_max_rss_mb", 65537),
        ("log_level", "INFO"),
        ("log_level", "verbose"),
        ("run_diagnostics", "true"),
        ("poster_file_name", ""),
        ("poster_file_name", 7),
        ("poster_file_name", "poster.jpg"),
        ("poster_file_name", "{filename}{filename}"),
    ],
)
def test_a_bad_value_or_an_unknown_key_is_refused(key: str, value: object) -> None:
    with pytest.raises(app_settings.SettingError) as raised:
        app_settings.validate(key, value)
    assert raised.value.key == key


def test_only_the_store_reads_its_settings_from_the_environment() -> None:
    """Every reader goes through the store, so a value saved on the page reaches it."""
    allowed = {PACKAGE / "library" / "app_settings.py"}
    found: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path in allowed or (PACKAGE / "config") in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            # logging.DEBUG is the standard library's level, not the DEBUG setting.
            if (
                isinstance(node, ast.Attribute)
                and node.attr in ENV_NAMES
                and not (isinstance(node.value, ast.Name) and node.value.id == "logging")
            ):
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno} {node.attr}")
    assert found == []


@pytest.mark.db
async def test_nothing_saved_falls_back_to_the_environment(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "missing")
    monkeypatch.setattr(settings, "RETENTION_DAYS", 30)
    values = await app_settings.read_all(session)
    assert values["deploy_policy"] == "missing" and values["retention_days"] == 30
    assert await app_settings.read(session, "db_backup_keep") == settings.DB_BACKUP_KEEP
    assert await _rows(session) == {}


@pytest.mark.parametrize(
    ("environment", "level"),
    [("INFO", "info"), ("debug", "debug"), (" Warning ", "warning"), ("loud", "info")],
)
def test_the_log_level_falls_back_to_log_level_in_any_case(
    monkeypatch: pytest.MonkeyPatch, environment: str, level: str
) -> None:
    monkeypatch.setattr(settings, "LOG_LEVEL", environment)
    assert app_settings.fallback("log_level") == level


def test_the_phase_one_settings_fall_back_to_their_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "GPU_IDLE_SECONDS", 42)
    monkeypatch.setattr(settings, "GPU_CHILD_MAX_RSS_MB", 0)
    assert app_settings.fallback("run_diagnostics") is True
    assert app_settings.fallback("gpu_idle_seconds") == 42
    assert app_settings.fallback("gpu_child_max_rss_mb") == 0


@pytest.mark.db
async def test_a_saved_log_level_and_gpu_limits_win(session: AsyncSession) -> None:
    values = await app_settings.save(
        session, {"log_level": "debug", "gpu_idle_seconds": 0, "run_diagnostics": True}
    )
    assert (values["log_level"], values["gpu_idle_seconds"], values["run_diagnostics"]) == (
        "debug",
        0,
        True,
    )
    assert await app_settings.read(session, "log_level") == "debug"


@pytest.mark.db
async def test_the_poster_file_name_is_poster_with_nothing_saved(session: AsyncSession) -> None:
    """No environment variable: an installation that never saved one keeps poster.jpg."""
    assert app_settings.SPECS["poster_file_name"].env is None
    assert await app_settings.read(session, "poster_file_name") == "poster"
    values = await app_settings.save(session, {"poster_file_name": "{filename}-poster"})
    assert values["poster_file_name"] == "{filename}-poster"
    with pytest.raises(app_settings.SettingError, match="Extension"):
        await app_settings.save(session, {"poster_file_name": "cover.png"})
    assert await _rows(session) == {"poster_file_name": "{filename}-poster"}


@pytest.mark.db
async def test_a_saved_value_wins_and_only_changed_keys_are_stored(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "off")
    values = await app_settings.save(session, {"deploy_policy": "all", "retention_days": 120})
    assert values["deploy_policy"] == "all" and values["retention_days"] == 120
    assert await app_settings.read(session, "deploy_policy") == "all"
    assert await _rows(session) == {"deploy_policy": "all", "retention_days": 120}

    await app_settings.save(session, {"deploy_policy": "missing"})
    assert await _rows(session) == {"deploy_policy": "missing", "retention_days": 120}


@pytest.mark.db
async def test_a_save_is_all_or_nothing(session: AsyncSession) -> None:
    with pytest.raises(app_settings.SettingError):
        await app_settings.save(session, {"deploy_policy": "all", "db_backup_keep": 0})
    with pytest.raises(app_settings.SettingError):
        await app_settings.save(session, {"retention_days": 30, "nope": 1})
    await session.rollback()
    assert await _rows(session) == {}


@pytest.mark.db
async def test_a_stored_value_this_code_refuses_falls_back(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DB_BACKUP_KEEP", 9)
    session.add(AppSetting(key="db_backup_keep", value=5000))
    await session.commit()
    assert await app_settings.read(session, "db_backup_keep") == 9
    assert (await app_settings.read_all(session))["db_backup_keep"] == 9


@pytest.mark.db
async def test_turning_a_schedule_on_moves_its_due_time_one_interval_ahead(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RETENTION_INTERVAL_HOURS", 0)
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)
    session.add(JobSchedule(name="retention", next_due_at=long_ago))
    await session.commit()

    before = datetime.now(UTC)
    await app_settings.save(session, {"retention_interval_hours": 24})
    due = await _due(session, "retention")
    assert due is not None
    assert timedelta(hours=23, minutes=59) <= due - before <= timedelta(hours=24, minutes=1)


@pytest.mark.db
async def test_a_schedule_never_seen_is_created_one_interval_ahead(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "SYNC_INTERVAL_MINUTES", 0)
    before = datetime.now(UTC)
    await app_settings.save(session, {"sync_interval_minutes": 60})
    due = await _due(session, "library_sync")
    assert due is not None and timedelta(minutes=59) <= due - before <= timedelta(minutes=61)


@pytest.mark.db
async def test_changing_an_interval_that_was_on_leaves_the_due_time(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DB_BACKUP_INTERVAL_HOURS", 24)
    due = datetime(2027, 1, 1, tzinfo=UTC)
    session.add(JobSchedule(name="db_backup", next_due_at=due))
    await session.commit()
    await app_settings.save(session, {"db_backup_interval_hours": 12})
    assert await _due(session, "db_backup") == due
    # Turning it off keeps the old due time on the row.
    await app_settings.save(session, {"db_backup_interval_hours": 0})
    assert await _due(session, "db_backup") == due


@pytest.mark.db
async def test_turning_on_from_a_saved_off_also_counts(session: AsyncSession) -> None:
    await app_settings.save(session, {"sync_interval_minutes": 0})
    await session.execute(update(JobSchedule).values(next_due_at=func.now() - timedelta(days=3)))
    await session.commit()
    before = datetime.now(UTC)
    await app_settings.save(session, {"sync_interval_minutes": 180})
    due = await _due(session, "library_sync")
    assert due is not None and due - before >= timedelta(minutes=179)
