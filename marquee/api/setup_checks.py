"""The setup pages' system check: five rows a fresh installation needs to look right.

Database, Worker, Model files, Processor, Library mount. Each row has a state and one line
written for the page, never a check's own detail (which names folders, addresses, and
versions). Database and Worker block setup when they fail; the other three only warn.

The checks only look: nothing is queued, written, or downloaded. The API process never uses
the GPU, so the Processor row resolves the Processor setting against what the worker found
when it started, as the Settings page does. The CPU passes: it is supported.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from marquee import doctor
from marquee.config import settings
from marquee.fs.paths import PathMappingError
from marquee.jobs import queries
from marquee.library import folder_report, library_folders, processor

logger = logging.getLogger(__name__)

State = Literal["passed", "warning", "failed"]
LIBRARY = "Library mount"

# A start applies the migrations, copies in the model files that are missing, and starts every
# service. Said in words: no page tells its reader to run a command.
RESTART = "Restart the Marquee container."
LOOK_LIMIT_S = 5.0
MOUNTED_LIBRARY = Path("/media/movies")
"""Where compose.yaml mounts the library in the container."""
NOT_SET = "Not set. Step 2 sets the library folders."
READ_ONLY = "Read-only. Posters cannot be written."


@dataclass(frozen=True)
class Row:
    name: str
    state: State
    line: str
    blocking: bool
    """Whether setup waits for this row to pass."""


async def _database(session: AsyncSession, head: str) -> Row:
    current = await session.scalar(text("select version_num from alembic_version"))
    if current != head:
        return Row(
            "Database",
            "failed",
            f"Schema behind. {RESTART}",
            blocking=True,
        )
    return Row("Database", "passed", "Connected", blocking=True)


async def _worker(session: AsyncSession) -> Row:
    status = await queries.worker_status(session)
    if not status.running:
        return Row(
            "Worker",
            "failed",
            f"Not running. {RESTART}",
            blocking=True,
        )
    return Row("Worker", "passed", "Running", blocking=True)


def _models() -> Row:
    core = doctor.check_core_models()
    style = doctor.check_style_models()
    if core.status != "PASS" or style.status != "PASS":
        return Row("Model files", "warning", f"Missing. {RESTART}", blocking=False)
    return Row("Model files", "passed", "Present", blocking=False)


async def _processor(session: AsyncSession) -> Row:
    info = await processor.info(session)
    if info.error is not None:
        return Row("Processor", "warning", f"Not usable: {info.error}", blocking=False)
    if info.effective is None:
        return Row("Processor", "warning", "Unknown until the worker starts.", blocking=False)
    return Row("Processor", "passed", info.effective, blocking=False)


def _judge(folders: Sequence[Path], root_folders: bool) -> Row:
    """The row for these folders here: every one found, readable, and writable. Blocking."""
    states = [folder_report.state_of(folder) for folder in folders]
    if root_folders and "not_found" in states:
        here = sum(state != "not_found" for state in states)
        line = f"Radarr's root folders found: {here} of {len(states)}."
        return Row(LIBRARY, "warning", line, blocking=False)
    if any(state != "found" for state in states):
        return Row(LIBRARY, "warning", "Not readable from this container.", blocking=False)
    if any(library_folders.writable_blocker(folder) is not None for folder in folders):
        return Row(LIBRARY, "warning", READ_ONLY, blocking=False)
    return Row(LIBRARY, "passed", "Readable and writable", blocking=False)


def _judge_mount() -> Row:
    """The row before any folder is chosen: a library mounted read-only is said at once,
    where the owner can still mend the mount before going on. Blocking."""
    mounted = settings.production and MOUNTED_LIBRARY.is_dir()
    if mounted and library_folders.writable_blocker(MOUNTED_LIBRARY) is not None:
        return Row(LIBRARY, "warning", f"{READ_ONLY} {NOT_SET}", blocking=False)
    return Row(LIBRARY, "warning", NOT_SET, blocking=False)


async def _root_folders(
    session: AsyncSession, folders: library_folders.Folders
) -> tuple[Path, ...]:
    """Where Radarr's root folders are here, by the pairs that apply; empty when Radarr is
    not set or does not answer in time."""
    try:
        roots, _note = await asyncio.wait_for(
            folder_report.radarr_root_folders(session), LOOK_LIMIT_S
        )
    except TimeoutError:
        return ()
    mapper = folders.mapper()
    found: list[Path] = []
    for root in roots or []:
        try:
            found.append(mapper.to_local(root))
        except PathMappingError:
            continue
    return tuple(found)


async def _library(session: AsyncSession) -> Row:
    folders = await library_folders.resolve(session)
    roots = await _root_folders(session, folders) if folders.is_set else ()
    await session.commit()
    try:
        if not folders.is_set:
            return await asyncio.wait_for(asyncio.to_thread(_judge_mount), LOOK_LIMIT_S)
        return await asyncio.wait_for(
            asyncio.to_thread(_judge, roots or folders.local_roots, bool(roots)), LOOK_LIMIT_S
        )
    except TimeoutError:
        return Row(LIBRARY, "warning", "No answer. The share may be offline.", False)


async def run(session: AsyncSession, head: str) -> list[Row]:
    """The five rows, in the page's order."""
    rows = [await _database(session, head), await _worker(session)]
    await session.commit()
    rows.append(await asyncio.to_thread(_models))
    rows.append(await _processor(session))
    await session.commit()
    try:
        rows.append(await _library(session))
    except Exception:  # noqa: BLE001 - a check reports, never raises
        logger.warning("SETUP | the library folders could not be read", exc_info=True)
        rows.append(Row(LIBRARY, "warning", "Not readable from this container.", False))
    return rows


def ready(rows: list[Row]) -> bool:
    """Whether setup may begin: every blocking row passed."""
    return all(row.state == "passed" for row in rows if row.blocking)
