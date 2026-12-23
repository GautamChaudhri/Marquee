"""Settings the owner edits on the Settings page: one store and one resolver.

Twenty-eight settings (the run type, the deploy policy, new-movie runs, the poster file name, the two
poster-source switches, the four schedule intervals, the dumps kept, the retention days, the
log level, run diagnostics, the processor the engine runs on (whose detection and per-job
resolution are :mod:`marquee.library.processor`'s), the GPU process's idle timeout and
memory limit, developer mode,
the outbound proxy's seven, whose password is kept apart by
:mod:`marquee.library.proxy_settings`, and the web app's theme, time format, and date
format) are read here and nowhere else. A value
the page saved, in the ``app_settings`` table, wins; with none saved, the environment's
value or the code's default applies, so an installation that never opened the page behaves
as before. The poster file name has no environment variable: with nothing saved it is
``poster`` (:mod:`marquee.library.poster_name`). Every
reader asks when it needs the value, so a save takes effect without a restart; nothing is
kept between reads.

A save is all or nothing: every value is checked against :data:`SPECS` (the one place the
bounds live; the API's schema uses the same ones) before anything is written. A save that
turns a schedule on from off moves its next due time one interval ahead, in the same
transaction, so switching retention back on never deletes at once.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import AppSetting, JobSchedule
from marquee.integrations import http_proxy
from marquee.library import poster_name
from marquee.ml.backends import AUTO, PROCESSOR_CHOICES

logger = logging.getLogger(__name__)

# pg_advisory_xact_lock key for a save, so two saves never read the same "before".
SAVE_LOCK = 0x4D51_1000

RUN_TYPES = ("ranked", "unranked")
DEPLOY_POLICIES = ("off", "missing", "all")
LOG_LEVELS = ("error", "warning", "info", "debug")
THEMES = ("dark", "light", "auto")
TIME_FORMATS = ("12", "24")
DATE_FORMATS = ("mdy", "dmy", "ymd")


@dataclass(frozen=True)
class Spec:
    """One editable setting: its key, the ``Settings`` field it falls back to (or, with none,
    its ``default``), and its bounds."""

    key: str
    env: str | None
    kind: Literal["choice", "bool", "int", "text"]
    choices: tuple[str, ...] = ()
    low: int = 0
    high: int = 0
    unit: timedelta | None = None
    """For an interval: what one step of it is. 0 turns its schedule off."""
    schedule: str | None = None
    """For an interval: the name of the schedule it drives."""
    default: Any = None
    """The value with nothing saved, for a setting with no environment variable; for a
    choice, also what an environment value that is none of the choices falls back to."""
    check: Callable[[str], str] | None = None
    """For text: the value as stored, or ``ValueError`` saying why it is refused."""


_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)

SPECS: dict[str, Spec] = {
    spec.key: spec
    for spec in (
        # What a new run does with the posters it fetched: rank them, or only group them by
        # design. Stored only; read when a run starts.
        Spec("run_type", None, "choice", choices=RUN_TYPES, default="ranked"),
        Spec("deploy_policy", "DEPLOY_POLICY", "choice", choices=DEPLOY_POLICIES),
        Spec("run_new_movies", "RUN_NEW_MOVIES", "bool"),
        Spec(
            "poster_file_name",
            None,
            "text",
            default=poster_name.FALLBACK,
            check=poster_name.check_pattern,
        ),
        # The poster sources beside TMDB; fanart.tv also needs its key (Connections).
        Spec("provider_fanart_enabled", None, "bool", default=True),
        Spec("provider_mediux_enabled", None, "bool", default=True),
        Spec(
            "sync_interval_minutes",
            "SYNC_INTERVAL_MINUTES",
            "int",
            low=0,
            high=10080,
            unit=_MINUTE,
            schedule="library_sync",
        ),
        Spec(
            "poster_recovery_interval_hours",
            "POSTER_RECOVERY_INTERVAL_HOURS",
            "int",
            low=0,
            high=720,
            unit=_HOUR,
            schedule="poster_recovery",
        ),
        Spec(
            "db_backup_interval_hours",
            "DB_BACKUP_INTERVAL_HOURS",
            "int",
            low=0,
            high=720,
            unit=_HOUR,
            schedule="db_backup",
        ),
        Spec("db_backup_keep", "DB_BACKUP_KEEP", "int", low=1, high=365),
        Spec(
            "retention_interval_hours",
            "RETENTION_INTERVAL_HOURS",
            "int",
            low=0,
            high=720,
            unit=_HOUR,
            schedule="retention",
        ),
        Spec("retention_days", "RETENTION_DAYS", "int", low=1, high=3650),
        # The environment's LOG_LEVEL in any case; an unknown one is info.
        Spec("log_level", "LOG_LEVEL", "choice", choices=LOG_LEVELS, default="info"),
        # Runs keep the full text-reading trace of each candidate in their archive.
        Spec("run_diagnostics", "DEBUG", "bool"),
        # The processor the engine runs on: auto (the GPU when one is usable), nvidia, cpu.
        # Stored only: it replaced the startup settings EXECUTION_PROVIDER and OCR_DEVICE.
        Spec("processor", None, "choice", choices=PROCESSOR_CHOICES, default=AUTO),
        # The worker stops the GPU process after this long without a GPU job; 0: as soon
        # as it is idle (at the worker's next pass, within a few seconds of the job's end).
        Spec("gpu_idle_seconds", "GPU_IDLE_SECONDS", "int", low=0, high=86400),
        # Replace the GPU process after a GPU job once it holds more than this; 0: no limit.
        Spec("gpu_child_max_rss_mb", "GPU_CHILD_MAX_RSS_MB", "int", low=0, high=65536),
        # The API needs no key and the web app no sign-in. Stored only: no environment
        # variable can turn it on, so it is always the owner's act on the Settings page.
        Spec("developer_mode", None, "bool", default=False),
        # The outbound proxy (:mod:`marquee.integrations.http_proxy`). Its password is kept
        # apart, encrypted (:mod:`marquee.library.proxy_settings`).
        Spec("proxy_enabled", None, "bool", default=False),
        Spec("proxy_kind", None, "choice", choices=http_proxy.PROXY_KINDS, default="http"),
        Spec("proxy_host", None, "text", default="", check=http_proxy.check_host),
        Spec("proxy_port", None, "int", low=1, high=65535, default=8080),
        Spec("proxy_username", None, "text", default="", check=http_proxy.check_username),
        Spec("proxy_ignored", None, "text", default="", check=http_proxy.check_ignored),
        Spec("proxy_bypass_local", None, "bool", default=True),
        # How the web app looks and writes times and dates. Stored only, for the web app;
        # the defaults read as the pages did before (dark; "Dec 20, 2026, 6:47 PM").
        Spec("theme", None, "choice", choices=THEMES, default="dark"),
        Spec("time_format", None, "choice", choices=TIME_FORMATS, default="12"),
        Spec("date_format", None, "choice", choices=DATE_FORMATS, default="mdy"),
    )
}
KEYS: tuple[str, ...] = tuple(SPECS)
INTERVAL_OF_SCHEDULE: dict[str, str] = {
    spec.schedule: spec.key for spec in SPECS.values() if spec.schedule is not None
}


LABELS: dict[str, str] = {
    "run_type": "Run type",
    "deploy_policy": "Deploy policy",
    "run_new_movies": "Run new movies",
    "poster_file_name": "Poster file name",
    "provider_fanart_enabled": "fanart.tv",
    "provider_mediux_enabled": "Mediux",
    "sync_interval_minutes": "Library sync",
    "poster_recovery_interval_hours": "Missing poster recovery",
    "db_backup_interval_hours": "Database backup",
    "db_backup_keep": "Backups kept",
    "retention_interval_hours": "Retention",
    "retention_days": "Jobs, blind runs, and caches kept",
    "log_level": "Log level",
    "run_diagnostics": "Run diagnostics",
    "processor": "Processor",
    "gpu_idle_seconds": "Idle timeout",
    "gpu_child_max_rss_mb": "Memory limit",
    "developer_mode": "Developer mode",
    "proxy_enabled": "Use proxy",
    "proxy_kind": "Type",
    "proxy_host": "Address",
    "proxy_port": "Port",
    "proxy_username": "Username",
    "proxy_ignored": "Bypass for other addresses",
    "proxy_bypass_local": "Bypass for local addresses",
    "theme": "Theme",
    "time_format": "Time format",
    "date_format": "Date format",
}
"""Each setting's name on the Settings page, for the message of a refused value."""
CHOICE_WORDS: dict[str, str] = {
    "auto": "Auto",
    "nvidia": "NVIDIA GPU",
    "cpu": "CPU",
    "http": "HTTP",
    "https": "HTTPS",
    "12": "12-hour",
    "24": "24-hour",
    "mdy": "Month first",
    "dmy": "Day first",
    "ymd": "Year first",
}
"""The choices the page does not write as the stored word with a capital."""


def one_of(choices: tuple[str, ...]) -> str:
    """``One of Off, Missing, All``: the allowed choices in the page's words."""
    words = (CHOICE_WORDS.get(choice, choice.capitalize()) for choice in choices)
    return f"One of {', '.join(words)}"


NAMES_ITS_SUBJECT = frozenset({"poster_file_name", "proxy_host", "proxy_username"})
"""The settings whose check may name what is wrong itself (``Not allowed at the end: Dot,
space``). The bypass list's check names the entry, so the setting's name still goes first."""


def labelled(key: str, problem: str) -> str:
    """``problem`` behind the setting's name, unless the problem names its own subject."""
    if key in NAMES_ITS_SUBJECT and ": " in problem:
        return problem
    return f"{LABELS[key]}: {problem}"


class SettingError(ValueError):
    """A value the store refuses; the message names the setting and says why, in words."""

    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key


def validate(key: str, value: Any) -> Any:
    """``value`` if it is allowed for ``key``; otherwise :class:`SettingError`."""
    spec = SPECS.get(key)
    if spec is None:
        raise SettingError(key, "Unknown setting")
    label = LABELS[key]
    if spec.kind == "choice":
        if value not in spec.choices:
            raise SettingError(key, f"{label}: {one_of(spec.choices)}")
        return value
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise SettingError(key, f"{label}: On or off")
        return value
    if spec.kind == "text":
        if not isinstance(value, str):
            raise SettingError(key, f"{label}: Text")
        if spec.check is None:
            return value
        try:
            return spec.check(value)
        except ValueError as exc:
            raise SettingError(key, labelled(key, str(exc))) from exc
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingError(key, f"{label}: Whole number")
    if not spec.low <= value <= spec.high:
        raise SettingError(key, f"{label}: {spec.low} to {spec.high}")
    return value


def fallback(key: str) -> Any:
    """The value with nothing saved: the environment's, or the code's default."""
    spec = SPECS[key]
    if spec.env is None:
        return spec.default
    value = getattr(settings, spec.env)
    if spec.kind == "choice":
        value = str(value).strip().lower()
        if value not in spec.choices:
            return spec.default
    return value


def fallbacks() -> dict[str, Any]:
    return {key: fallback(key) for key in KEYS}


def interval(key: str, value: int) -> timedelta:
    """An interval setting's value as a duration; 0 (off) is ``timedelta(0)``."""
    unit = SPECS[key].unit
    if unit is None:
        raise SettingError(key, f"{key} is not an interval")
    return unit * value


def fallback_interval(key: str) -> timedelta:
    return interval(key, fallback(key))


async def stored(session: AsyncSession) -> dict[str, Any]:
    """What the page saved. A row this code would refuse (an older bound, a hand edit) is
    left out, so its setting falls back instead of breaking a reader."""
    rows = await session.execute(
        select(AppSetting.key, AppSetting.value).where(AppSetting.key.in_(KEYS))
    )
    found: dict[str, Any] = {}
    for key, value in rows:
        try:
            found[key] = validate(key, value)
        except SettingError as exc:
            logger.warning("SETTINGS | stored %s ignored: %s", key, exc)
    return found


async def read_all(session: AsyncSession) -> dict[str, Any]:
    """The effective values: saved, else the fallback."""
    return {**fallbacks(), **(await stored(session))}


async def read(session: AsyncSession, key: str) -> Any:
    if key not in SPECS:
        raise SettingError(key, "Unknown setting")
    value = await session.scalar(select(AppSetting.value).where(AppSetting.key == key))
    if value is None:
        return fallback(key)
    try:
        return validate(key, value)
    except SettingError as exc:
        logger.warning("SETTINGS | stored %s ignored: %s", key, exc)
        return fallback(key)


async def interval_of(session: AsyncSession, key: str) -> timedelta:
    return interval(key, await read(session, key))


async def save(session: AsyncSession, changes: Mapping[str, Any]) -> dict[str, Any]:
    """Save ``changes`` (any subset of the settings) and return the effective values.

    All or nothing: an unknown key or a bad value raises :class:`SettingError` before
    anything is written. A schedule turned on from off is next due one interval from now,
    in the same transaction. It commits.
    """
    checked = {key: validate(key, value) for key, value in changes.items()}
    if not checked:
        return await read_all(session)
    await session.execute(select(func.pg_advisory_xact_lock(SAVE_LOCK)))
    before = await read_all(session)
    for key, value in checked.items():
        await session.execute(
            insert(AppSetting)
            .values(key=key, value=value)
            .on_conflict_do_update(
                index_elements=[AppSetting.key],
                set_={"value": value, "updated_at": func.now()},
            )
        )
        schedule = SPECS[key].schedule
        if schedule is not None and before[key] <= 0 < value:
            due = func.now() + interval(key, value)
            await session.execute(
                insert(JobSchedule)
                .values(name=schedule, next_due_at=due)
                .on_conflict_do_update(index_elements=[JobSchedule.name], set_={"next_due_at": due})
            )
    await session.commit()
    logger.info("SETTINGS | saved %s", ", ".join(sorted(checked)))
    return await read_all(session)


async def read_all_with_own_engine() -> dict[str, Any]:
    """The effective values with an engine of its own, for a command (the doctor, the
    CLI). With the database not answering, the fallbacks."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            values = await read_all(session)
            await session.commit()
            return values
    except Exception as exc:
        logger.debug("SETTINGS | not read from the database: %s", exc)
        return fallbacks()
    finally:
        await engine.dispose()
