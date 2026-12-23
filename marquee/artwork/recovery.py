"""Automatic restoration of missing Marquee-deployed posters, and backfilling of deployed
backups from intact posters on disk.

When Radarr upgrades a movie, it often deletes the old movie folder and creates a new one,
wiping out the poster Marquee deployed (or changing the movie file's name, which changes a
``{filename}`` poster's name). One pass of :func:`recover_posters`:

1. **Mount check.** Every configured movie root must exist as a plain directory, and a root
   that holds no visible entry while present movies with files sit under it stops the pass
   before anything is read or written: an unmounted share must never look like missing
   posters.
2. **Active Marquee deployments.** Examines every present movie with a file whose newest
   deployment left a Marquee-origin poster (both owner-initiated and deploy-policy deploys,
   and a manual restore that put an earlier Marquee poster back; never a movie rolled back
   to a library poster or no poster, and never one whose ``artwork`` row records a poster
   replaced by hand).
3. **Never overwrites an existing poster.** If the expected poster file is on disk:
   - when its SHA-256 matches the deployment's ``new_sha256`` and no deployed backup is kept
     yet, the file is copied into ``backups/deployed/<movie id>/<sha256>.jpg`` (backfill);
   - when its bytes differ, it was replaced by hand or another tool and is left alone.
4. **Restores only when missing.** If the expected poster file is absent from an existing
   movie folder, Marquee reads the verified deployed backup (falling back to an intact
   file still on disk under the deployment's older file name, or an existing rollback backup
   with the same hash), validates it as a JPEG, writes it through
   :func:`marquee.artwork.deploy.write_poster` with ``action='recover'`` (preserving the
   deployment's ``initiated_by``, ``run_id``, ``candidate_id``, and ``source_file``), and
   updates the ``artwork`` and ``deployments`` rows.
"""

from __future__ import annotations

import asyncio
import logging
import os
import stat
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.artwork import backup, deploy
from marquee.cancellation import CancellationSignal, raise_if_cancelled
from marquee.config import settings
from marquee.db.models import (
    ARTWORK_POSTER,
    ORIGIN_LIBRARY,
    ORIGIN_MARQUEE,
    Artwork,
    Deployment,
    Job,
    Movie,
)
from marquee.db.models.deployment import ACTION_RECOVER, ACTION_RESTORE
from marquee.db.models.job import ACTIVE_STATES
from marquee.fs.boundary import FilesystemBoundary, FilesystemBoundaryError, boundary_for_roots
from marquee.fs.paths import NOT_SET, PathMapper, PathMappingError
from marquee.integrations.sources.candidate import SourceRef
from marquee.library import app_settings, library_folders, poster_name

logger = logging.getLogger(__name__)

ROOT_FOLDER_TIMEOUT_S = 30.0
_CANCELLED = "Canceled"
_SINGLE_MOVIE_WRITES = ("poster_deploy", "poster_restore")

MovieOutcome = Literal[
    "intact",
    "backfilled",
    "restored",
    "replaced",
    "missing_backup",
    "missing_folder",
    "stale_movie_file",
    "unnamed",
    "active_write",
    "unreadable",
]


class RecoveryError(Exception):
    """Poster recovery cannot run; the message says why, in words for the page."""

    plain_message = True


class RecoveryPathError(RecoveryError):
    """The movie roots are not configured or cannot map paths; retrying will not fix it."""


class RecoveryUnavailableError(RecoveryError):
    """A movie root share is missing, empty, or did not answer in time; retrying may succeed."""


@dataclass(frozen=True)
class MovieRecovery:
    movie_id: int
    title: str
    deployment_id: int
    outcome: MovieOutcome
    sha256: str
    new_deployment_id: int | None = None
    note: str | None = None


@dataclass
class RecoveryReport:
    dry_run: bool
    checked: int = 0
    intact: int = 0
    backfilled: int = 0
    restored: int = 0
    replaced: int = 0
    missing_backup: int = 0
    missing_folder: int = 0
    stale_movie_file: int = 0
    unnamed: int = 0
    active_write: int = 0
    unreadable: int = 0
    items: list[MovieRecovery] = field(default_factory=list)
    seconds: float = 0.0

    def to_result(self) -> dict[str, Any]:
        """Compact counts without paths or per-movie rows: what the job stores in ``result``."""
        return {
            "dry_run": self.dry_run,
            "checked": self.checked,
            "intact": self.intact,
            "backfilled": self.backfilled,
            "restored": self.restored,
            "replaced": self.replaced,
            "missing_backup": self.missing_backup,
            "missing_folder": self.missing_folder,
            "stale_movie_file": self.stale_movie_file,
            "unnamed": self.unnamed,
            "active_write": self.active_write,
            "unreadable": self.unreadable,
            "seconds": self.seconds,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.to_result(),
            "items": [asdict(item) for item in self.items],
        }


def _label(movie: Movie) -> str:
    return f"{movie.title} ({movie.year})" if movie.year else movie.title


def check_movie_roots(mapper: PathMapper, movies: list[Movie]) -> None:
    """Every configured movie root must be a plain directory, and any root that covers a
    present movie with a file must have at least one visible entry (an unmounted share is
    empty). Blocking."""
    if not mapper.mappings:
        raise RecoveryPathError(NOT_SET)
    empty_roots: set[Path] = set()
    for mapping in mapper.mappings:
        local = mapping.local
        if local.is_symlink() or not local.is_dir():
            raise RecoveryUnavailableError(
                f"Library folder {local} not found. Check that the share is mounted."
            )
        try:
            has_visible = any(not entry.name.startswith(".") for entry in os.scandir(local))
        except OSError as exc:
            raise RecoveryUnavailableError(
                f"Library folder {local} unreadable ({exc.strerror or exc}). "
                "Check that the share is mounted."
            ) from exc
        if not has_visible:
            empty_roots.add(local)
    if not empty_roots:
        return
    for movie in movies:
        if not movie.has_file or not movie.is_present:
            continue
        try:
            folder = mapper.to_local(movie.radarr_path)
        except PathMappingError:
            continue
        for root in empty_roots:
            if folder == root or root in folder.parents:
                raise RecoveryUnavailableError(
                    f"Library folder {root} is empty, but movies are expected in it. "
                    "Check that the share is mounted."
                )


def active_marquee_deployment(
    deployments: list[Deployment], artwork_row: Artwork | None
) -> Deployment | None:
    """The movie's newest deployment if Marquee's poster is the active desired poster for the
    movie, or ``None`` if Marquee never deployed to it, the owner rolled back to a library
    poster or no poster, or a sync recorded that the owner replaced the poster by hand."""
    if not deployments:
        return None
    newest = deployments[-1]
    if newest.new_sha256 is None:
        return None
    if newest.action == ACTION_RESTORE:
        by_id = {row.id: row for row in deployments}
        undone = (
            by_id.get(newest.restores_deployment_id)
            if newest.restores_deployment_id is not None
            else None
        )
        if undone is None or undone.previous_origin != ORIGIN_MARQUEE:
            return None
    elif newest.previous_sha256 == newest.new_sha256 and newest.previous_origin == ORIGIN_LIBRARY:
        # A deploy where the owner's library poster was already byte-for-byte the candidate.
        return None
    if (
        artwork_row is not None
        and artwork_row.origin == ORIGIN_LIBRARY
        and artwork_row.sha256 != newest.new_sha256
    ):
        return None
    return newest


def _read_regular_file(
    boundary: FilesystemBoundary, path: Path
) -> tuple[str, bytes | None, str | None]:
    """Read ``path`` safely if it exists.

    Returns ``("missing", None, None)``, ``("regular", bytes, None)``, or
    ``("non_regular", None, reason)``. Blocking.
    """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "missing", None, None
    if not stat.S_ISREG(st.st_mode):
        return "non_regular", None, f"{path.name} is not a regular file"
    classified = boundary.classify(path, require_file=True)
    fd = boundary.open_read(classified)
    with os.fdopen(fd, "rb") as handle:
        return "regular", handle.read(), None


def _folder_state(
    folder: Path, movie_file: str | None, *, needs_exact_file: bool
) -> Literal["ok", "missing_folder", "stale_movie_file"]:
    """Check whether ``folder`` exists and holds a movie file ready for a poster write.
    Blocking."""
    if folder.is_symlink() or not folder.is_dir():
        return "missing_folder"
    if movie_file:
        rel = PurePosixPath(movie_file.replace("\\", "/"))
        if not rel.is_absolute() and ".." not in rel.parts:
            exact_present = (folder / rel).is_file()
            if exact_present:
                return "ok"
            if needs_exact_file:
                return "stale_movie_file"
        # Without {filename} in the pattern, a folder upgraded in place has a newly named
        # video file; only an empty folder (deleted movie) must be skipped.
        has_any_file = any(entry.is_file(follow_symlinks=False) for entry in os.scandir(folder))
        return "ok" if has_any_file else "missing_folder"
    return "ok"


def _find_recovery_bytes(
    movie_id: int,
    expected_sha: str,
    *,
    backups_dir: Path,
    read_boundary: FilesystemBoundary,
    folder: Path,
    previous_file_name: str,
    expected_name: str,
) -> tuple[bytes | None, bool]:
    """Locate and validate the JPEG bytes for ``expected_sha``.

    Returns ``(bytes, from_fallback)`` where ``from_fallback`` is ``True`` when the bytes
    were recovered from an older poster filename still in ``folder`` or from ``backups/posters``
    rather than ``backups/deployed``. Blocking.
    """
    try:
        kept = backup.read_deployed(movie_id, expected_sha, backups_dir)
    except backup.BackupError as exc:
        logger.warning("RECOVERY | movie %d deployed backup unreadable: %s", movie_id, exc)
        kept = None
    if kept is not None:
        deploy.validate_jpeg(kept)
        return kept, False

    # Fallback 1: in-place file upgrade under {filename} left the old poster name in folder.
    if previous_file_name != expected_name:
        kind, raw, _ = _read_regular_file(read_boundary, folder / previous_file_name)
        if kind == "regular" and raw is not None and backup.sha256_of(raw) == expected_sha:
            deploy.validate_jpeg(raw)
            return raw, True

    # Fallback 2: an earlier rollback/redeploy happened to keep these bytes in backups/posters.
    try:
        historical = backup.read_only(backup.backup_key(movie_id, expected_sha), backups_dir)
    except backup.BackupError:
        historical = None
    if historical is not None and backup.sha256_of(historical) == expected_sha:
        deploy.validate_jpeg(historical)
        return historical, True

    return None, False


async def _load_state(
    sessions: async_sessionmaker[AsyncSession],
) -> tuple[
    str,
    list[Movie],
    dict[int, list[Deployment]],
    dict[int, Artwork],
    set[int],
]:
    async with sessions() as session:
        pattern = str(await app_settings.read(session, "poster_file_name"))
        movies = list(
            await session.scalars(
                select(Movie)
                .where(Movie.is_present.is_(True), Movie.has_file.is_(True))
                .order_by(Movie.sort_title, Movie.id)
            )
        )
        movie_ids = [movie.id for movie in movies]
        deployments: dict[int, list[Deployment]] = {}
        artwork_rows: dict[int, Artwork] = {}
        if movie_ids:
            for dep in await session.scalars(
                select(Deployment)
                .where(Deployment.movie_id.in_(movie_ids))
                .order_by(Deployment.movie_id, Deployment.id)
            ):
                deployments.setdefault(dep.movie_id, []).append(dep)
            for art in await session.scalars(
                select(Artwork).where(
                    Artwork.movie_id.in_(movie_ids), Artwork.artwork_kind == ARTWORK_POSTER
                )
            ):
                artwork_rows[art.movie_id] = art
        active_writes: set[int] = set()
        for payload in await session.scalars(
            select(Job.payload).where(
                Job.kind.in_(_SINGLE_MOVIE_WRITES), Job.state.in_(ACTIVE_STATES)
            )
        ):
            movie_id = (payload or {}).get("movie_id") if isinstance(payload, dict) else None
            if isinstance(movie_id, int) and not isinstance(movie_id, bool):
                active_writes.add(movie_id)
        await session.commit()
    return pattern, movies, deployments, artwork_rows, active_writes


async def recover_posters(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    mapper: PathMapper | None = None,
    backups_dir: Path | None = None,
    dry_run: bool = False,
    cancel: CancellationSignal | None = None,
    progress: Any = None,
) -> RecoveryReport:
    """Scan deployed movies, backfill missing deployed backups from intact posters on disk,
    and restore missing deployed posters from their backups."""
    started = time.perf_counter()
    report = RecoveryReport(dry_run=dry_run)
    if mapper is None:
        try:
            async with session_factory() as session:
                mapper = await library_folders.mapper(session)
        except PathMappingError as exc:
            raise RecoveryPathError(str(exc)) from exc
    base = backups_dir or settings.backups_dir

    pattern, movies, deployments_by_movie, artwork_by_movie, active_writes = await _load_state(
        session_factory
    )
    try:
        await asyncio.wait_for(
            asyncio.to_thread(check_movie_roots, mapper, movies), ROOT_FOLDER_TIMEOUT_S
        )
    except TimeoutError as exc:
        raise RecoveryUnavailableError(
            f"The library share did not answer within {ROOT_FOLDER_TIMEOUT_S:.0f} s. "
            "Check that it is mounted."
        ) from exc
    raise_if_cancelled(cancel, _CANCELLED)

    read_boundary = boundary_for_roots(
        mapper.boundary_roots(),
        access="read",
        purpose="movie library",
    )
    needs_exact_file = poster_name.TOKEN in pattern

    candidates: list[tuple[Movie, Deployment]] = []
    for movie in movies:
        target_dep = active_marquee_deployment(
            deployments_by_movie.get(movie.id, []), artwork_by_movie.get(movie.id)
        )
        if target_dep is not None:
            candidates.append((movie, target_dep))

    total = len(candidates)
    for index, (movie, newest) in enumerate(candidates, start=1):
        raise_if_cancelled(cancel, _CANCELLED)
        if progress is not None:
            progress(index, total, movie.title)
        report.checked += 1
        label = _label(movie)
        expected_sha = newest.new_sha256
        assert expected_sha is not None

        if movie.id in active_writes:
            report.active_write += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="active_write",
                    sha256=expected_sha,
                    note="a poster write job is already queued or running",
                )
            )
            continue

        try:
            expected_name = poster_name.file_name(pattern, movie.file_relative_path)
        except poster_name.PosterNameError as exc:
            report.unnamed += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="unnamed",
                    sha256=expected_sha,
                    note=str(exc),
                )
            )
            continue

        try:
            folder = mapper.to_local(movie.radarr_path)
        except PathMappingError as exc:
            report.missing_folder += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="missing_folder",
                    sha256=expected_sha,
                    note=str(exc),
                )
            )
            continue

        try:
            folder_ok = await asyncio.to_thread(
                _folder_state, folder, movie.file_relative_path, needs_exact_file=needs_exact_file
            )
            if folder_ok == "missing_folder":
                report.missing_folder += 1
                report.items.append(
                    MovieRecovery(
                        movie_id=movie.id,
                        title=label,
                        deployment_id=newest.id,
                        outcome="missing_folder",
                        sha256=expected_sha,
                        note="the movie's folder is missing; waiting for Radarr or a library sync",
                    )
                )
                continue

            poster_path = folder / expected_name
            kind, on_disk, problem = await asyncio.to_thread(
                _read_regular_file, read_boundary, poster_path
            )
        except (OSError, FilesystemBoundaryError) as exc:
            report.unreadable += 1
            logger.warning("RECOVERY | poster of %s unreadable: %s", label, exc)
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="unreadable",
                    sha256=expected_sha,
                    note=str(exc),
                )
            )
            continue

        if kind == "non_regular":
            report.replaced += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="replaced",
                    sha256=expected_sha,
                    note=problem,
                )
            )
            continue

        if kind == "regular" and on_disk is not None:
            actual_sha = await asyncio.to_thread(backup.sha256_of, on_disk)
            if actual_sha != expected_sha:
                report.replaced += 1
                report.items.append(
                    MovieRecovery(
                        movie_id=movie.id,
                        title=label,
                        deployment_id=newest.id,
                        outcome="replaced",
                        sha256=expected_sha,
                        note="another poster file is already in the folder; left alone",
                    )
                )
                continue
            already_backed_up = await asyncio.to_thread(
                backup.exists_deployed, movie.id, expected_sha, base
            )
            if already_backed_up:
                report.intact += 1
                report.items.append(
                    MovieRecovery(
                        movie_id=movie.id,
                        title=label,
                        deployment_id=newest.id,
                        outcome="intact",
                        sha256=expected_sha,
                    )
                )
            else:
                if not dry_run:
                    await asyncio.to_thread(backup.store_deployed, on_disk, movie.id, base)
                report.intact += 1
                report.backfilled += 1
                report.items.append(
                    MovieRecovery(
                        movie_id=movie.id,
                        title=label,
                        deployment_id=newest.id,
                        outcome="backfilled",
                        sha256=expected_sha,
                    )
                )
            continue

        # The expected poster file is missing on disk.
        if folder_ok == "stale_movie_file":
            report.stale_movie_file += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="stale_movie_file",
                    sha256=expected_sha,
                    note="recorded movie file is gone on disk; waiting for a library sync",
                )
            )
            continue

        try:
            data, from_fallback = await asyncio.to_thread(
                _find_recovery_bytes,
                movie.id,
                expected_sha,
                backups_dir=base,
                read_boundary=read_boundary,
                folder=folder,
                previous_file_name=newest.file_name,
                expected_name=expected_name,
            )
        except (deploy.NotAJpegError, OSError, FilesystemBoundaryError) as exc:
            report.missing_backup += 1
            logger.warning("RECOVERY | backup for %s cannot be used: %s", label, exc)
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="missing_backup",
                    sha256=expected_sha,
                    note=str(exc),
                )
            )
            continue

        if data is None:
            report.missing_backup += 1
            logger.warning(
                "RECOVERY | %s is missing its deployed poster and no backup exists yet", label
            )
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="missing_backup",
                    sha256=expected_sha,
                    note="no deployed backup exists for this poster",
                )
            )
            continue

        if dry_run:
            if from_fallback:
                report.backfilled += 1
            report.restored += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="restored",
                    sha256=expected_sha,
                )
            )
            continue

        if from_fallback:
            await asyncio.to_thread(backup.store_deployed, data, movie.id, base)
            report.backfilled += 1

        source = (
            SourceRef(
                source_file=newest.source_file,
                provider=newest.provider,
                provider_ref=newest.provider_ref,
                provider_meta=dict(newest.provider_meta or {}),
            )
            if newest.provider is not None and newest.source_file is not None
            else None
        )
        try:
            written = await deploy.write_poster(
                session_factory,
                deploy.Write(
                    movie=movie,
                    new=data,
                    source=source,
                    new_origin=ORIGIN_MARQUEE,
                    action=ACTION_RECOVER,
                    initiated_by=newest.initiated_by,
                    job_id=None,
                    run_id=newest.run_id,
                    candidate_id=newest.candidate_id,
                    source_file=newest.source_file,
                ),
                guard=lambda current, _row, _newest: (
                    "another poster file appeared in the folder; left alone"
                    if current is not None
                    else None
                ),
            )
        except (deploy.DeployError, OSError) as exc:
            report.unreadable += 1
            logger.warning("RECOVERY | could not restore poster of %s: %s", label, exc)
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="unreadable",
                    sha256=expected_sha,
                    note=str(exc),
                )
            )
            continue

        if written.outcome == "skipped":
            report.replaced += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="replaced",
                    sha256=expected_sha,
                    note=written.note,
                )
            )
        else:
            report.restored += 1
            report.items.append(
                MovieRecovery(
                    movie_id=movie.id,
                    title=label,
                    deployment_id=newest.id,
                    outcome="restored",
                    sha256=expected_sha,
                    new_deployment_id=written.deployment_id,
                )
            )

    report.seconds = round(time.perf_counter() - started, 2)
    logger.info(
        "RECOVERY | %s: %d checked, %d restored, %d backfilled, %d intact, %d replaced, "
        "%d missing backup",
        "dry run" if dry_run else "done",
        report.checked,
        report.restored,
        report.backfilled,
        report.intact,
        report.replaced,
        report.missing_backup,
    )
    return report
