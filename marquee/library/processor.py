"""The Processor setting: which backend the engine runs on, what the worker found, and the
choices the Settings page offers.

The setting itself (``processor``: ``auto``, ``nvidia``, ``cpu``) is stored and read by
:mod:`marquee.library.app_settings` like the page's other settings. What the host can run is
found where the engine runs: the worker detects the backends when it starts and records
them here, in the ``app_settings`` row :data:`DETECTION_KEY` (not a setting: nothing edits
it). The API reads that record, because in Docker the API has no GPU to look at. A process
that runs the engine itself (a command) detects in its own process instead.

Each GPU job resolves the setting against the worker's detection when it starts
(:func:`marquee.ml.backends.select`), so a change applies from the next job.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import AppSetting
from marquee.library import app_settings
from marquee.ml import backends
from marquee.ml.backends import Detection, Selection

logger = logging.getLogger(__name__)

KEY = "processor"
DETECTION_KEY = "processor_detection"
"""The ``app_settings`` row where the worker records what it found."""


@dataclass(frozen=True)
class Recorded:
    """The worker's detection: each backend's, and when it looked."""

    backends: dict[str, Detection]
    checked_at: datetime | None


def record_of(detections: Mapping[str, Detection], now: datetime | None = None) -> dict[str, Any]:
    return {
        "backends": {name: found.as_record() for name, found in detections.items()},
        "checked_at": (now or datetime.now(UTC)).isoformat(),
    }


def parse(value: Any) -> Recorded | None:
    """A stored detection, or ``None`` for one this code cannot read."""
    if not isinstance(value, Mapping) or not isinstance(value.get("backends"), Mapping):
        return None
    found: dict[str, Detection] = {}
    for name, record in value["backends"].items():
        if name not in backends.BACKENDS or not isinstance(record, Mapping):
            continue
        device = record.get("device_name")
        found[name] = Detection(
            usable=record.get("usable") is True,
            device_name=device if isinstance(device, str) and device else None,
            reason=str(record.get("reason") or ""),
        )
    checked: datetime | None = None
    if isinstance(value.get("checked_at"), str):
        try:
            checked = datetime.fromisoformat(value["checked_at"])
        except ValueError:
            checked = None
    return Recorded(found, checked)


async def record_detection(session: AsyncSession, detections: Mapping[str, Detection]) -> None:
    """Record what the worker found. It commits."""
    value = record_of(detections)
    await session.execute(
        insert(AppSetting)
        .values(key=DETECTION_KEY, value=value)
        .on_conflict_do_update(
            index_elements=[AppSetting.key], set_={"value": value, "updated_at": func.now()}
        )
    )
    await session.commit()


async def recorded(session: AsyncSession) -> Recorded | None:
    """What the worker last found; ``None`` before any worker reported."""
    value = await session.scalar(select(AppSetting.value).where(AppSetting.key == DETECTION_KEY))
    return parse(value) if value is not None else None


async def choice(session: AsyncSession) -> str:
    return await app_settings.read(session, KEY)


@dataclass(frozen=True)
class Choice:
    value: str
    label: str
    available: bool


@dataclass(frozen=True)
class Info:
    """What the Settings page shows for the Processor row."""

    value: str
    choices: list[Choice]
    effective: str | None
    """The processor the setting gives here, as its choice is labelled (``CPU``); ``None``
    before a report and when the chosen one is unusable."""
    error: str | None
    """Why the chosen processor is not usable here; jobs that need it fail."""
    gpu_name: str | None
    reported: bool
    checked_at: datetime | None


def info_of(value: str, found: Recorded | None) -> Info:
    """The Processor row for the setting ``value`` and the worker's detection ``found``."""
    detections = found.backends if found is not None else {}
    nvidia = detections.get("nvidia")
    gpu_usable = bool(nvidia and nvidia.usable)
    auto_label = "Automatic"
    choices = [Choice(backends.AUTO, auto_label, True)]
    for name, backend in backends.BACKENDS.items():
        seen = detections.get(name)
        usable = name == "cpu" or bool(seen and seen.usable)
        label = (
            backend.display_name(seen) if seen is not None and backend.uses_gpu else backend.label
        )
        choices.append(Choice(name, label, usable))
    effective = error = None
    if found is not None:
        selection = backends.select(value, detections)
        if selection.error is None:
            effective = next(c.label for c in choices if c.value == selection.backend.name)
        else:
            seen = detections.get(value)
            error = seen.reason if seen is not None else selection.error
    return Info(
        value=value,
        choices=choices,
        effective=effective,
        error=error,
        gpu_name=nvidia.device_name if gpu_usable and nvidia else None,
        reported=found is not None,
        checked_at=found.checked_at if found is not None else None,
    )


async def info(session: AsyncSession) -> Info:
    return info_of(await choice(session), await recorded(session))


async def selection_with_own_engine() -> Selection:
    """The setting resolved against this process's own detection, for a command that runs
    the engine itself. With the database not answering, ``auto``."""
    from marquee.db.engine import create_engine, create_session_factory

    value = backends.AUTO
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            value = await choice(session)
            await session.commit()
    except Exception as exc:
        logger.debug("SETTINGS | processor not read from the database: %s", exc)
    finally:
        await engine.dispose()
    return backends.select(value)
