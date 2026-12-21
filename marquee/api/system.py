"""What ``GET /api/system`` answers, built from what the lower layers expose.

It is cheap and read-only: counts from the database, the model manifest and a stat of each
file it lists (no hashing), and the size of four folders under the data directory, measured
off the event loop and kept for a minute. It never runs the doctor or loads a model.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee import __version__
from marquee.api.schemas.system import (
    BackupsInfo,
    LastSync,
    LibraryInfo,
    MaintenanceJob,
    ModelFile,
    ModelsInfo,
    RetentionInfo,
    SchemaInfo,
    SettingsInfo,
    StorageInfo,
    SystemInfo,
)
from marquee.config import settings
from marquee.db import migrate
from marquee.db.models import (
    Artwork,
    Deployment,
    Exemplar,
    Job,
    Movie,
    PosterRun,
    PreferenceEvent,
)
from marquee.db.models.run import in_product_loop
from marquee.library import app_settings, library_folders
from marquee.maintenance import dumps
from marquee.ml import model_manifest

STORAGE_TTL_S = 60.0


def folder_size(path: Path) -> int:
    """Blocking: the bytes of every file under ``path``, links not followed; 0 when absent."""
    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def measure_storage(data_dir: Path) -> StorageInfo:
    """Blocking: the size of runs/, backups/, cache/, ml/, and models/ under ``data_dir``,
    with the thumbnails, poster backups, and database dumps on their own."""
    return StorageInfo(
        runs=folder_size(data_dir / "runs"),
        backups=folder_size(data_dir / "backups"),
        cache=folder_size(data_dir / "cache"),
        ml=folder_size(data_dir / "ml"),
        models=folder_size(data_dir / "models"),
        thumbnails=folder_size(data_dir / "cache" / "thumbs"),
        poster_backups=folder_size(data_dir / "backups" / "posters"),
        deployed_backups=folder_size(data_dir / "backups" / "deployed"),
        db_dumps=folder_size(data_dir / "backups" / "db"),
        measured_at=datetime.now(UTC),
    )


@dataclass
class StorageCache:
    """The last measurement of each data directory, kept for ``ttl_s`` seconds."""

    ttl_s: float = STORAGE_TTL_S
    clock: Callable[[], float] = time.monotonic
    measure: Callable[[Path], StorageInfo] = measure_storage

    def __post_init__(self) -> None:
        self._kept: dict[Path, tuple[float, StorageInfo]] = {}

    async def get(self, data_dir: Path) -> StorageInfo:
        kept = self._kept.get(data_dir)
        if kept is not None and self.clock() - kept[0] < self.ttl_s:
            return kept[1]
        found = await asyncio.to_thread(self.measure, data_dir)
        self._kept[data_dir] = (self.clock(), found)
        return found

    def drop(self) -> None:
        """Forget every measurement, so the next read measures again."""
        self._kept.clear()


storage_cache = StorageCache()


def models_on_disk(data_dir: Path, manifest_path: Path) -> ModelsInfo:
    """Blocking: each file the model manifest lists, whether it is there, and its size."""
    try:
        manifest = model_manifest.load_manifest(manifest_path)
    except model_manifest.ManifestError:
        return ModelsInfo(manifest="unreadable", files=[])
    if manifest is None:
        return ModelsInfo(manifest="missing", files=[])
    files = []
    for entry in manifest.entries:
        path = data_dir / entry.path
        if entry.kind == "folder":
            present = path.is_dir()
            size = folder_size(path) if present else None
        else:
            present = path.is_file()
            size = path.stat().st_size if present else None
        files.append(
            ModelFile(
                item=entry.item,
                path=entry.path,
                kind=entry.kind,
                present=present,
                size_bytes=size,
                expected_size_bytes=entry.size,
            )
        )
    return ModelsInfo(manifest="found", files=files)


async def _count(session: AsyncSession, *conditions: object, model: type = Movie) -> int:
    return int(
        await session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0
    )


async def _by(session: AsyncSession, column: object, *conditions: object) -> dict[str, int]:
    rows = await session.execute(select(column, func.count()).where(*conditions).group_by(column))
    return {str(key): int(count) for key, count in rows}


async def library_counts(session: AsyncSession) -> LibraryInfo:
    exemplars: dict[str, dict[str, int]] = {}
    rows = await session.execute(
        select(Exemplar.state, Exemplar.polarity, func.count()).group_by(
            Exemplar.state, Exemplar.polarity
        )
    )
    for state, polarity, count in rows:
        exemplars.setdefault(state, {})[polarity] = int(count)
    return LibraryInfo(
        movies=await _count(session, Movie.is_present.is_(True)),
        movies_with_file=await _count(
            session, Movie.is_present.is_(True), Movie.has_file.is_(True)
        ),
        posters=await _by(session, Artwork.origin),
        runs=await _by(session, PosterRun.state, in_product_loop()),
        masked_runs=await _by(session, PosterRun.state, PosterRun.masked.is_(True)),
        deployments=await _count(session, model=Deployment),
        exemplars=exemplars,
        preference_events=await _count(session, model=PreferenceEvent),
    )


async def last_sync(session: AsyncSession) -> LastSync | None:
    job = await session.scalar(
        select(Job).where(Job.kind == "library_sync").order_by(Job.id.desc()).limit(1)
    )
    if job is None:
        return None
    return LastSync(
        job_id=job.id,
        state=job.state,  # type: ignore[arg-type]
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


async def _newest_job(session: AsyncSession, kind: str) -> Job | None:
    return await session.scalar(
        select(Job).where(Job.kind == kind).order_by(Job.id.desc()).limit(1)
    )


def _maintenance_job(job: Job | None) -> MaintenanceJob | None:
    if job is None:
        return None
    return MaintenanceJob(
        job_id=job.id,
        state=job.state,  # type: ignore[arg-type]
        created_at=job.created_at,
        finished_at=job.finished_at,
    )


async def backups_info(session: AsyncSession, now: datetime | None = None) -> BackupsInfo:
    found = await asyncio.to_thread(dumps.list_dumps)
    newest = found[0] if found else None
    values = await app_settings.read_all(session)
    interval_hours = int(values["db_backup_interval_hours"])
    return BackupsInfo(
        interval_hours=interval_hours,
        keep=values["db_backup_keep"],
        count=len(found),
        total_bytes=sum(dump.size_bytes for dump in found),
        newest_at=newest.made_at if newest else None,
        newest_size_bytes=newest.size_bytes if newest else None,
        stale=dumps.stale(newest, interval_hours, now or datetime.now(UTC)),
        last_job=_maintenance_job(await _newest_job(session, "db_backup")),
    )


async def retention_info(session: AsyncSession) -> RetentionInfo:
    succeeded = await session.scalar(
        select(Job)
        .where(Job.kind == "retention", Job.state == "succeeded")
        .order_by(Job.id.desc())
        .limit(1)
    )
    result = (
        succeeded.result if succeeded is not None and isinstance(succeeded.result, dict) else {}
    )
    values = await app_settings.read_all(session)
    return RetentionInfo(
        interval_hours=values["retention_interval_hours"],
        days=values["retention_days"],
        last_job=_maintenance_job(await _newest_job(session, "retention")),
        freed_items=result.get("count") if succeeded is not None else None,
        freed_bytes=result.get("bytes") if succeeded is not None else None,
        freed_at=succeeded.finished_at if succeeded is not None else None,
    )


async def summary(session: AsyncSession, head_revision: str) -> SystemInfo:
    current = await session.run_sync(lambda sync: migrate.current_revision(sync.connection()))
    data_dir = settings.DATA_DIR
    values = await app_settings.read_all(session)
    return SystemInfo(
        version=__version__,
        environment=settings.MARQUEE_ENVIRONMENT,
        schema=SchemaInfo(current=current, head=head_revision, at_head=current == head_revision),
        settings=SettingsInfo(
            deploy_policy=values["deploy_policy"],
            run_new_movies=values["run_new_movies"],
            sync_interval_minutes=values["sync_interval_minutes"],
            movie_roots=[str(root) for root in await library_folders.local_roots(session)],
            data_dir=str(data_dir),
        ),
        library=await library_counts(session),
        models=await asyncio.to_thread(models_on_disk, data_dir, settings.model_manifest_path),
        last_sync=await last_sync(session),
        backups=await backups_info(session),
        retention=await retention_info(session),
        storage=await storage_cache.get(data_dir),
    )
