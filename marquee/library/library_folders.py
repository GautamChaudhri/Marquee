"""Which library folders apply: the one resolver every reader of a movie's folder asks.

A library folder is a pair: a folder as Radarr sees it, and the same folder as this process
sees it. Three sources, in order:

1. ``MOVIE_ROOTS`` set in the environment: the environment's pairs (``MOVIE_ROOTS`` with
   ``RADARR_MOVIE_ROOTS``), with the mappings saved on the Settings page on top, kept in the
   ``app_settings`` row ``library_folder_mappings``. Source ``environment``. The environment
   decides where the library is: a mapping whose folder here is not a ``MOVIE_ROOTS``
   folder or inside one is ignored, and a used mapping for the same or a more specific
   Radarr folder wins over the environment's pair (:func:`combine`).
2. Otherwise the pairs saved on the Settings page (Connections, Library folders), kept in
   the ``app_settings`` row ``library_folders``. Source ``settings``.
3. Otherwise none: the library folders are not set, and anything that needs a movie's
   folder fails with :data:`marquee.fs.paths.NOT_SET`.

The two rows are kept apart on purpose: a host process (with ``MOVIE_ROOTS``) and the
Compose containers (which blank it) share one database and see the library at different
paths, so each reads and writes only its own row.

``marquee.fs`` cannot read the database, so the pairs are loaded here and handed down as a
:class:`~marquee.fs.paths.PathMapper`: a caller asks :func:`mapper` (or :func:`resolve`) in
its own session and passes the mapper to the code that translates paths and to the
filesystem boundary (:meth:`~marquee.fs.paths.PathMapper.boundary_roots`). Nothing keeps a
mapper between requests or jobs, so a save applies to the next of each.

These two rows are the one place the database stores a local path: movie and artwork rows
keep Radarr's paths only.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import Settings, settings
from marquee.db.models import AppSetting
from marquee.fs.mounts import write_blocker
from marquee.fs.paths import (
    NOT_SET,
    SOURCE_ENVIRONMENT,
    SOURCE_SETTINGS,
    FoldersNotSetError,
    PathMapper,
    PathMappingError,
    RootMapping,
)
from marquee.library.app_settings import SAVE_LOCK

logger = logging.getLogger(__name__)

KEY = "library_folders"
MAPPINGS_KEY = "library_folder_mappings"
"""The page's mappings on top of the environment's pairs; read only while ``MOVIE_ROOTS``
is set."""
SOURCE_NONE = "none"
Source = Literal["environment", "settings", "none"]
Origin = Literal["environment", "page"]
OUTSIDE = "is outside MOVIE_ROOTS."
UNPAIRED = "MOVIE_ROOTS and RADARR_MOVIE_ROOTS must list the same number of folders"
SYSTEM_FOLDERS = frozenset(
    {"bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "proc", "sbin", "sys", "usr"}
)
"""The operating system's own top-level folders, never a movie library."""

MAX_PAIRS = 50


class FoldersError(ValueError):
    """Library folders that cannot be saved."""


class FolderRefusedError(FoldersError):
    """One pair is refused; the message names its row and why."""

    def __init__(self, row: int, side: Literal["radarr", "local"], reason: str) -> None:
        self.row = row
        self.side = side
        self.reason = reason
        side_name = "Folder in Radarr" if side == "radarr" else "Folder in Marquee"
        super().__init__(f"Row {row}: {side_name} {reason}")


@dataclass(frozen=True)
class Folders:
    """The pairs that apply and where they came from."""

    source: Source
    pairs: tuple[RootMapping, ...]
    environment: tuple[RootMapping, ...] = ()
    """The environment's own pairs; empty when ``MOVIE_ROOTS`` is not set."""
    mappings: tuple[RootMapping, ...] = ()
    """The page's mappings used on top of the environment's pairs (environment only)."""
    ignored: tuple[RootMapping, ...] = ()
    """The page's mappings not used: their folder here is outside ``MOVIE_ROOTS``."""
    movie_roots: tuple[Path, ...] = ()
    """The environment's ``MOVIE_ROOTS``; empty when it is not set."""

    @property
    def is_set(self) -> bool:
        return bool(self.pairs)

    @property
    def local_roots(self) -> tuple[Path, ...]:
        return tuple(dict.fromkeys(pair.local for pair in self.pairs))

    def origin_of(self, remote: str | PurePosixPath) -> Origin | None:
        """Where the folder for this Radarr folder comes from: the environment's pairs or
        the page; ``None`` when no pair covers it."""
        pair = _covering(self.pairs, remote)
        if pair is None:
            return None
        if self.source == SOURCE_ENVIRONMENT and pair not in self.mappings:
            return "environment"
        return "page"

    def environment_local(self, remote: str | PurePosixPath) -> Path | None:
        """The folder the environment's pairs alone give this Radarr folder; ``None`` when
        they give none or the environment sets nothing."""
        if not self.environment:
            return None
        try:
            return PathMapper(self.environment, source=SOURCE_ENVIRONMENT).to_local(remote)
        except PathMappingError:
            return None

    def mapper(self) -> PathMapper:
        """A mapper for these pairs; :class:`FoldersNotSetError` when there are none."""
        if not self.pairs:
            raise FoldersNotSetError()
        return PathMapper(self.pairs, source=self.source)

    def mapper_or_none(self) -> PathMapper | None:
        try:
            return self.mapper()
        except FoldersNotSetError:
            return None


def from_environment(config: Settings | None = None) -> bool:
    """Whether the environment sets the library folders (``MOVIE_ROOTS`` is set)."""
    return bool((config or settings).MOVIE_ROOTS)


def _covering(pairs: Iterable[RootMapping], remote: str | PurePosixPath) -> RootMapping | None:
    """The most specific pair whose Radarr folder is ``remote`` or holds it."""
    parts = PurePosixPath(remote).parts
    best: RootMapping | None = None
    for pair in pairs:
        root = pair.remote.parts
        if parts[: len(root)] == root and (best is None or len(root) > len(best.remote.parts)):
            best = pair
    return best


def inside_roots(local: Path, roots: Iterable[Path]) -> bool:
    """Whether ``local`` is one of ``roots`` or inside one, judged lexically by whole path
    components (``/movies2`` is not inside ``/movies``). A relative path or one with a
    ``..`` component is inside none."""
    if not local.is_absolute() or ".." in local.parts:
        return False
    return any(local.is_relative_to(Path(root)) for root in roots)


def _applied(
    environment: Sequence[RootMapping], mappings: Sequence[RootMapping]
) -> tuple[RootMapping, ...]:
    named = {mapping.remote for mapping in mappings}
    return tuple(pair for pair in environment if pair.remote not in named) + tuple(mappings)


def combine(
    environment: Sequence[RootMapping],
    saved: Sequence[RootMapping],
    movie_roots: Sequence[Path],
) -> Folders:
    """The pairs that apply while the environment sets the library folders: its pairs,
    minus any whose Radarr folder a used mapping names too, plus the used mappings. A saved
    mapping is used when its folder here is a ``MOVIE_ROOTS`` folder or inside one, and
    ignored otherwise; a second mapping for the same Radarr folder is dropped. Nothing
    else decides "more specific wins": :class:`~marquee.fs.paths.PathMapper` tries the most
    specific Radarr folder first. Pure: every reader (the resolver, the doctor) uses it."""
    roots = tuple(Path(root) for root in movie_roots)
    used: list[RootMapping] = []
    ignored: list[RootMapping] = []
    seen: set[PurePosixPath] = set()
    for mapping in saved:
        if mapping.remote in seen:
            continue
        seen.add(mapping.remote)
        (used if inside_roots(mapping.local, roots) else ignored).append(mapping)
    return Folders(
        SOURCE_ENVIRONMENT,
        _applied(environment, used),
        environment=tuple(environment),
        mappings=tuple(used),
        ignored=tuple(ignored),
        movie_roots=roots,
    )


def _pair_of(entry: Any) -> RootMapping | None:
    if not isinstance(entry, dict):
        return None
    radarr, local = entry.get("radarr"), entry.get("local")
    if not isinstance(radarr, str) or not isinstance(local, str) or not radarr or not local:
        return None
    return RootMapping(PurePosixPath(radarr), Path(local))


async def stored(session: AsyncSession, key: str = KEY) -> tuple[RootMapping, ...]:
    """The pairs saved on the page, in the order they were saved (none when never saved):
    the library folders, or with ``key`` :data:`MAPPINGS_KEY` the mappings on top of the
    environment's pairs."""
    value = await session.scalar(select(AppSetting.value).where(AppSetting.key == key))
    if not isinstance(value, list):
        return ()
    return tuple(pair for pair in (_pair_of(entry) for entry in value) if pair is not None)


async def resolve(session: AsyncSession, config: Settings | None = None) -> Folders:
    """The library folders that apply now. A mistake in the environment's pairs raises
    :class:`~marquee.fs.paths.PathMappingError`, as it always has."""
    config = config or settings
    if from_environment(config):
        environment = PathMapper.from_settings(config).pairs
        folders = combine(environment, await stored(session, MAPPINGS_KEY), config.MOVIE_ROOTS)
        if folders.ignored:
            logger.warning(
                "SETTINGS | %d library folder mappings not used: outside MOVIE_ROOTS",
                len(folders.ignored),
            )
        return folders
    pairs = await stored(session)
    return Folders(SOURCE_SETTINGS if pairs else SOURCE_NONE, pairs)


async def mapper(session: AsyncSession) -> PathMapper:
    """The mapper for the folders that apply; :class:`FoldersNotSetError` when none do."""
    return (await resolve(session)).mapper()


async def mapper_or_none(session: AsyncSession) -> PathMapper | None:
    """:func:`mapper`, or ``None`` when the folders are not set or the environment's pairs
    are unusable."""
    try:
        return await mapper(session)
    except FoldersNotSetError:
        return None
    except ValueError:  # PathMappingError: the environment's pairs are wrong
        return None


async def local_roots(session: AsyncSession) -> tuple[Path, ...]:
    """The local side of every pair that applies, for checks that only need where the
    library is (retention's overlap check). The environment's ``MOVIE_ROOTS`` as written,
    without the pairing checks a mapper makes."""
    if from_environment():
        return tuple(settings.MOVIE_ROOTS)
    return tuple(pair.local for pair in await stored(session))


async def stored_with_own_engine(key: str = KEY) -> tuple[RootMapping, ...]:
    """:func:`stored` with an engine of its own, for a command (the doctor)."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            pairs = await stored(session, key)
            await session.commit()
            return pairs
    finally:
        await engine.dispose()


async def resolve_with_own_engine() -> Folders:
    """:func:`resolve` with an engine of its own, for a command (the doctor, the CLI)."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            folders = await resolve(session)
            await session.commit()
            return folders
    finally:
        await engine.dispose()


# ── Saving ────────────────────────────────────────────────────────────────


def _check_radarr(row: int, text: str, seen: set[PurePosixPath]) -> PurePosixPath:
    if "\0" in text:
        raise FolderRefusedError(row, "radarr", "contains a null byte.")
    path = PurePosixPath(text)
    if not text or not path.is_absolute():
        raise FolderRefusedError(row, "radarr", "is not an absolute path.")
    if ".." in path.parts:
        raise FolderRefusedError(row, "radarr", "contains '..'.")
    if path in seen:
        raise FolderRefusedError(row, "radarr", "appears twice.")
    seen.add(path)
    return path


def _check_local(row: int, text: str, data_dir: Path, movie_roots: Sequence[Path] = ()) -> Path:
    """The local side, checked on this machine. Blocking (it stats the folder). With
    ``movie_roots`` it must be one of them or inside one, as written and once resolved, so
    a symbolic link cannot lead out."""
    if "\0" in text:
        raise FolderRefusedError(row, "local", "contains a null byte.")
    path = Path(text)
    if not text or not path.is_absolute():
        raise FolderRefusedError(row, "local", "is not an absolute path.")
    if ".." in path.parts:
        raise FolderRefusedError(row, "local", "contains '..'.")
    if path == Path(path.anchor):
        raise FolderRefusedError(row, "local", "cannot be the filesystem root.")
    if path.parts[1] in SYSTEM_FOLDERS:
        raise FolderRefusedError(row, "local", "is a system folder.")
    if movie_roots and not inside_roots(path, movie_roots):
        raise FolderRefusedError(row, "local", OUTSIDE)
    try:
        exists = path.exists()
        is_dir = path.is_dir()
    except OSError as exc:
        raise FolderRefusedError(row, "local", f"cannot be read: {exc.strerror or exc}.") from exc
    if not exists:
        raise FolderRefusedError(row, "local", "does not exist on this machine.")
    if not is_dir:
        raise FolderRefusedError(row, "local", "is not a folder.")
    resolved = path.resolve()
    data = data_dir.resolve()
    if resolved == data or resolved.is_relative_to(data):
        raise FolderRefusedError(row, "local", "is inside the data folder.")
    if data.is_relative_to(resolved):
        raise FolderRefusedError(row, "local", "contains the data folder.")
    if movie_roots and not inside_roots(resolved, _resolved_roots(movie_roots)):
        raise FolderRefusedError(row, "local", OUTSIDE)
    return path


def _resolved_roots(roots: Sequence[Path]) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        try:
            found.append(Path(root).resolve())
        except OSError:
            continue
    return found


def check_pairs(
    pairs: Sequence[tuple[str, str]],
    data_dir: Path | None = None,
    config: Settings | None = None,
) -> tuple[RootMapping, ...]:
    """Every pair checked, in order; the first refusal raises :class:`FolderRefusedError`
    naming its row (counted from 1). While the environment sets the library folders, each
    folder here must also be a ``MOVIE_ROOTS`` folder or inside one. Blocking: it stats
    each local folder."""
    config = config or settings
    if len(pairs) > MAX_PAIRS:
        raise FoldersError(f"Library folders: {MAX_PAIRS} maximum")
    data_dir = data_dir or config.DATA_DIR
    movie_roots = tuple(Path(root) for root in config.MOVIE_ROOTS)
    seen: set[PurePosixPath] = set()
    checked: list[RootMapping] = []
    for row, (radarr, local) in enumerate(pairs, start=1):
        remote = _check_radarr(row, radarr, seen)
        checked.append(RootMapping(remote, _check_local(row, local, data_dir, movie_roots)))
    return tuple(checked)


def _without_no_ops(
    environment: Sequence[RootMapping], mappings: Sequence[RootMapping]
) -> list[RootMapping]:
    """The mappings minus those that say what the rest already say for their Radarr
    folder. Dropping one changes no translation: the pair that covers it then gives the
    same folder for it and for everything under it."""
    kept = list(mappings)
    for mapping in mappings:
        others = [other for other in kept if other is not mapping]
        try:
            local = PathMapper(_applied(environment, others)).to_local(mapping.remote)
        except PathMappingError:
            continue
        if local == mapping.local:
            kept.remove(mapping)
    return kept


async def save(
    session: AsyncSession, pairs: Iterable[RootMapping], config: Settings | None = None
) -> Folders:
    """Save ``pairs`` (already checked by :func:`check_pairs`), all at once. Without
    ``MOVIE_ROOTS`` they are the page's library folders. With it they are the mappings on
    top of the environment's pairs: each must be inside ``MOVIE_ROOTS``, and one that says
    what the environment's pairs already say is not stored. It commits."""
    config = config or settings
    pairs = list(pairs)
    key = KEY
    if from_environment(config):
        key = MAPPINGS_KEY
        for row, pair in enumerate(pairs, start=1):
            if not inside_roots(pair.local, config.MOVIE_ROOTS):
                raise FolderRefusedError(row, "local", OUTSIDE)
        try:
            environment = PathMapper.from_settings(config).pairs
        except PathMappingError as exc:
            if len(config.RADARR_MOVIE_ROOTS) not in (0, len(config.MOVIE_ROOTS)):
                raise FoldersError(UNPAIRED) from exc
            raise FoldersError(str(exc)) from exc
        pairs = _without_no_ops(environment, pairs)
    value = [{"radarr": str(pair.remote), "local": str(pair.local)} for pair in pairs]
    await session.execute(select(func.pg_advisory_xact_lock(SAVE_LOCK)))
    await session.execute(
        insert(AppSetting)
        .values(key=key, value=value)
        .on_conflict_do_update(
            index_elements=[AppSetting.key], set_={"value": value, "updated_at": func.now()}
        )
    )
    await session.commit()
    if key == KEY:
        logger.info("SETTINGS | saved %d library folders", len(value))
    else:
        logger.info("SETTINGS | saved %d library folder mappings", len(value))
    return await resolve(session, config)


HEALTH_ROW = "Library folders"
HEALTH_LIMIT_S = 15.0


def _writability(pairs: Sequence[RootMapping]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for pair in pairs:
        try:
            blocker = writable_blocker(pair.local)
        except OSError as exc:
            blocker = f"cannot be read: {exc.strerror or exc}"
        found.append({"local": str(pair.local), "writable": blocker is None, "blocker": blocker})
    return found


async def health_row(session: AsyncSession) -> dict[str, Any]:
    """The worker's health check row for the library folders: whether this process (the
    worker, which writes posters) can write in each local folder, judged without writing.
    The Library folders card shows each folder's answer and when it was found."""
    try:
        folders = await resolve(session)
    except PathMappingError as exc:
        return {"name": HEALTH_ROW, "status": "FAIL", "detail": str(exc), "folders": []}
    if not folders.is_set:
        return {"name": HEALTH_ROW, "status": "FAIL", "detail": NOT_SET, "folders": []}
    try:
        found = await asyncio.wait_for(
            asyncio.to_thread(_writability, folders.pairs), HEALTH_LIMIT_S
        )
    except TimeoutError:
        return {
            "name": HEALTH_ROW,
            "status": "FAIL",
            "detail": f"no answer within {HEALTH_LIMIT_S:.0f} s (is the share mounted?)",
            "folders": [],
        }
    blocked = [entry for entry in found if not entry["writable"]]
    # As the doctor judges the worker: a folder it cannot write fails in production.
    status = "PASS" if not blocked else "FAIL" if settings.production else "WARN"
    detail = (
        f"{len(found)} writable"
        if not blocked
        else "; ".join(f"{entry['local']}: {entry['blocker']}" for entry in blocked)
    )
    return {"name": HEALTH_ROW, "status": status, "detail": detail, "folders": found}


def writable_blocker(local: Path) -> str | None:
    """Why this process could not write in ``local`` (judged without writing), for the
    worker's health check; ``None`` when it could. Blocking."""
    if not local.is_dir():
        return "not a folder here"
    if not os.access(local, os.R_OK | os.X_OK):
        return "not readable"
    return write_blocker(local)
