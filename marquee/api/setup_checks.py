"""The setup pages' system check: five rows a fresh installation needs to look right.

Database, Worker, Model files, Processor, Library mount. Each row has a state and one line
written for the page, never a check's own detail (which names folders, addresses, and
versions). Database and Worker block setup when they fail; the other three only warn.

The checks only look: nothing is queued, written, or downloaded. The API process has no GPU
in the Compose stack, so the Processor row reads the GPU the API process sees, else the
worker's answer from the newest health check (Settings, System), else says it was not
checked.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from marquee import doctor
from marquee.db.models import HealthCheck
from marquee.jobs import queries
from marquee.library import folder_report, library_folders

logger = logging.getLogger(__name__)

State = Literal["passed", "warning", "failed"]

MODELS_COMMAND = "docker compose run --rm setup"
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
            "Schema behind. Restart the stack to apply migrations.",
            blocking=True,
        )
    return Row("Database", "passed", "Connected", blocking=True)


async def _worker(session: AsyncSession) -> Row:
    status = await queries.worker_status(session)
    if not status.running:
        return Row(
            "Worker",
            "failed",
            "Not running. Start it: docker compose --profile app up -d worker",
            blocking=True,
        )
    return Row("Worker", "passed", "Running", blocking=True)


def _models() -> Row:
    core = doctor.check_core_models()
    style = doctor.check_style_models()
    if core.status != "PASS" or style.status != "PASS":
        return Row("Model files", "warning", f"Missing. Run: {MODELS_COMMAND}", blocking=False)
    return Row("Model files", "passed", "Present", blocking=False)


def _api_gpu() -> str | None:
    from marquee.host_metrics import gpu_inventory

    gpus = gpu_inventory()
    if not gpus:
        return None
    best = max(gpus, key=lambda gpu: int(gpu.get("vram_total", 0)))
    return str(best["name"])


async def _processor(session: AsyncSession) -> Row:
    try:
        name = await asyncio.to_thread(_api_gpu)
    except Exception:  # noqa: BLE001 - a check reports, never raises
        name = None
    if name:
        return Row("Processor", "passed", f"NVIDIA GPU: {name}", blocking=False)
    kept = await session.scalars(select(HealthCheck).order_by(HealthCheck.id.desc()).limit(10))
    results = next((row.gpu_results for row in kept if isinstance(row.gpu_results, list)), [])
    for result in results:
        if result.get("name") == "GPU":
            if result.get("status") == "PASS":
                return Row("Processor", "passed", "NVIDIA GPU", blocking=False)
            return Row("Processor", "warning", "No NVIDIA GPU visible to the worker.", False)
    return Row(
        "Processor",
        "warning",
        "Not checked. Settings, System: Run health check.",
        blocking=False,
    )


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
