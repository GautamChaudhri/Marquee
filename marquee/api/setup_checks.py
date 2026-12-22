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
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from marquee import doctor
from marquee.jobs import queries
from marquee.library import folder_report, library_folders, processor

logger = logging.getLogger(__name__)

State = Literal["passed", "warning", "failed"]

# A start applies the migrations, copies in the model files that are missing, and starts every
# service.
RESTART_COMMAND = "docker compose restart marquee"
LOOK_LIMIT_S = 5.0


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
            f"Schema behind. Run: {RESTART_COMMAND}",
            blocking=True,
        )
    return Row("Database", "passed", "Connected", blocking=True)


async def _worker(session: AsyncSession) -> Row:
    status = await queries.worker_status(session)
    if not status.running:
        return Row(
            "Worker",
            "failed",
            f"Not running. Run: {RESTART_COMMAND}",
            blocking=True,
        )
    return Row("Worker", "passed", "Running", blocking=True)


def _models() -> Row:
    core = doctor.check_core_models()
    style = doctor.check_style_models()
    if core.status != "PASS" or style.status != "PASS":
        return Row("Model files", "warning", f"Missing. Run: {RESTART_COMMAND}", blocking=False)
    return Row("Model files", "passed", "Present", blocking=False)


async def _processor(session: AsyncSession) -> Row:
    info = await processor.info(session)
    if info.error is not None:
        return Row("Processor", "warning", f"Not usable: {info.error}", blocking=False)
    if info.effective is None:
        return Row("Processor", "warning", "Unknown until the worker starts.", blocking=False)
    return Row("Processor", "passed", info.effective, blocking=False)


def _look(roots: tuple[Path, ...]) -> list[folder_report.RootState]:
    return [folder_report.state_of(root) for root in roots]


async def _library(session: AsyncSession) -> Row:
    folders = await library_folders.resolve(session)
    await session.commit()
    if not folders.is_set:
        return Row("Library mount", "warning", "Not set. Step 2 sets the library folders.", False)
    try:
        states = await asyncio.wait_for(asyncio.to_thread(_look, folders.local_roots), LOOK_LIMIT_S)
    except TimeoutError:
        return Row("Library mount", "warning", "No answer. The share may be offline.", False)
    if all(state == "found" for state in states):
        return Row("Library mount", "passed", "Readable", blocking=False)
    return Row("Library mount", "warning", "Not readable from this container.", blocking=False)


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
        rows.append(Row("Library mount", "warning", "Not readable from this container.", False))
    return rows


def ready(rows: list[Row]) -> bool:
    """Whether setup may begin: every blocking row passed."""
    return all(row.state == "passed" for row in rows if row.blocking)
