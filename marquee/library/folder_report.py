"""What the Settings page's Library folders card shows, and its two helpers: proposing a
local folder for each of Radarr's root folders (only inside ``MOVIE_ROOTS`` while the
environment sets the library folders), and listing folders for the folder picker.

Everything here only looks: nothing is written to the library, and nothing is saved (the
page saves through :func:`marquee.library.library_folders.save`). Every walk of the
filesystem runs off the event loop and is time-boxed, because the library is usually a
network share that can be slow or gone.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import Movie
from marquee.fs.paths import PathMapper, PathMappingError, RootMapping
from marquee.integrations import http_proxy
from marquee.integrations.arr import RadarrClient
from marquee.library import connections, library_folders, proxy_settings
from marquee.library.library_folders import Folders, Origin, inside_roots

logger = logging.getLogger(__name__)

RootState = Literal["found", "not_set", "not_found", "not_a_folder", "unreadable"]

RADARR_TIMEOUT_S = 10.0
COUNT_LIMIT_S = 5.0
"""How long counting the movie folders found here may take, for all root folders."""
DETECT_LIMIT_S = 5.0
DETECT_DEPTH = 4
DETECT_SAMPLE = 25
DETECT_SHARE = 0.8
DETECT_MAX_FOLDERS = 20_000
"""At most this many folders are listed by one detection, however fast they answer."""
BROWSE_MAX = 500
ROOTS_NAMED = 5
"""How many root folders a refusal names."""

SKIPPED_TOP = frozenset(
    {
        "proc",
        "sys",
        "dev",
        "run",
        "tmp",
        "bin",
        "boot",
        "etc",
        "lib",
        "lib32",
        "lib64",
        "libx32",
        "sbin",
        "usr",
        "var",
        "snap",
        "lost+found",
    }
)
"""Folders directly under ``/`` that detection never walks: system folders and the
kernel's."""

HEALTH_ROW = "Library folders"
"""The worker's health check row that holds each local folder's writability."""

FilesystemError = Literal["not_absolute", "not_found", "not_a_folder", "permission_denied"]


@dataclass
class RootReport:
    radarr: str
    local: Path | None
    state: RootState
    movies_total: int
    movies_found: int | None = None
    """Movie folders found here; ``None`` when not counted (no folder, or time ran out)."""
    writable: bool | None = None
    """Whether posters can be written there; ``None`` when there is no folder to judge."""
    origin: Origin | None = None
    """Where its folder here comes from: the environment's pairs or the page."""
    environment_local: Path | None = None
    """The folder the environment's pairs alone give it; ``None`` when they give none."""


@dataclass
class Report:
    folders: Folders
    roots: list[RootReport] | None
    """One per root folder Radarr reports; ``None`` when Radarr did not answer."""
    radarr_note: str | None
    unreported: list[RootMapping] = field(default_factory=list)
    """Pairs the page saved that cover no root folder Radarr reports. Under the
    environment only its mappings: an environment pair is never offered for removal."""
    example: tuple[str, Path | None] | None = None
    in_container: bool = False


# ── Radarr's root folders ──────────────────────────────────────────────────


async def _radarr_client(session: AsyncSession) -> RadarrClient:
    """A client for the stored Radarr, through the outbound proxy; raises
    :class:`connections.ConnectionDetailsError` when Radarr is not set or its key cannot be
    read."""
    details = await connections.resolve_radarr(session)
    proxy = await proxy_settings.current(session)
    return RadarrClient(
        details.address,
        details.api_key,
        transport=http_proxy.transport(proxy, verify=details.verify_tls),
    )


async def radarr_root_folders(session: AsyncSession) -> tuple[list[str] | None, str | None]:
    """The root folders Radarr reports (its paths), asked with the stored details; or
    ``None`` and a note saying why they are not known."""
    try:
        client = await _radarr_client(session)
    except connections.UnreadableError:
        return None, "Radarr's key cannot be read. Showing the saved folders only."
    except connections.ConnectionDetailsError:
        return None, "Radarr is not set. Showing the saved folders only."
    await client.connect()
    try:
        raw = await client.get_root_folders(timeout=RADARR_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - the page says Radarr did not answer
        logger.info("FOLDERS | Radarr's root folders not read: %s", type(exc).__name__)
        return None, "Radarr did not answer. Showing the saved folders only."
    finally:
        await client.disconnect()
    paths = [
        entry["path"]
        for entry in (raw if isinstance(raw, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"]
    ]
    return paths, None


# ── The movies under each root ─────────────────────────────────────────────


def _under(path: PurePosixPath, root: PurePosixPath) -> bool:
    return path.parts[: len(root.parts)] == root.parts and len(path.parts) > len(root.parts)


def movies_by_root(roots: Sequence[str], radarr_paths: Iterable[str]) -> dict[str, list[str]]:
    """Each movie's Radarr path under the most specific root folder that holds it."""
    parsed = sorted(
        ((root, PurePosixPath(root)) for root in roots),
        key=lambda item: len(item[1].parts),
        reverse=True,
    )
    found: dict[str, list[str]] = {root: [] for root in roots}
    for text in radarr_paths:
        path = PurePosixPath(text)
        for root, root_path in parsed:
            if _under(path, root_path):
                found[root].append(text)
                break
    return found


async def radarr_movie_paths(session: AsyncSession) -> list[str]:
    """The Radarr paths of the movies Radarr itself reports with a file, asked with the
    stored details; empty when Radarr is not set or does not answer. Detection's sample
    before the first sync, when the database holds no movies yet: the sync needs the
    library folders, so on a fresh installation they are chosen first."""
    try:
        client = await _radarr_client(session)
    except connections.ConnectionDetailsError:
        return []
    await client.connect()
    try:
        raw = await client.get_movies()
    except Exception as exc:  # noqa: BLE001 - detection then proposes nothing, as before
        logger.info("FOLDERS | Radarr's movie list not read: %s", type(exc).__name__)
        return []
    finally:
        await client.disconnect()
    return [
        entry["path"]
        for entry in (raw if isinstance(raw, list) else [])
        if isinstance(entry, dict)
        and entry.get("hasFile") is True
        and isinstance(entry.get("path"), str)
        and entry["path"]
    ]


async def _present_movie_paths(session: AsyncSession) -> list[str]:
    """The Radarr paths of the movies that have a file, by title: the folders that should
    be on disk."""
    return list(
        await session.scalars(
            select(Movie.radarr_path)
            .where(Movie.is_present.is_(True), Movie.has_file.is_(True))
            .order_by(Movie.sort_title, Movie.id)
        )
    )


# ── Looking at the folders ─────────────────────────────────────────────────


def state_of(local: Path) -> RootState:
    """What this process finds at ``local``, by looking only. Blocking."""
    try:
        if not local.exists():
            return "not_found"
        if not local.is_dir():
            return "not_a_folder"
        if not os.access(local, os.R_OK | os.X_OK):
            return "unreadable"
        with os.scandir(local) as entries:
            next(entries, None)
    except OSError:
        return "unreadable"
    return "found"


def count_found(mapper: PathMapper, radarr_paths: Sequence[str], deadline: float) -> int | None:
    """How many of these movies have their folder here; ``None`` when the deadline passed
    first. Each parent folder is listed once. Blocking."""
    listings: dict[Path, frozenset[str] | None] = {}
    found = 0
    for text in radarr_paths:
        if time.monotonic() > deadline:
            return None
        try:
            local = mapper.to_local(text)
        except PathMappingError:
            continue
        parent = local.parent
        if parent not in listings:
            try:
                with os.scandir(parent) as entries:
                    listings[parent] = frozenset(entry.name for entry in entries if entry.is_dir())
            except OSError:
                listings[parent] = None
        names = listings[parent]
        if names is not None and local.name in names:
            found += 1
    return found


def _look(
    mapper: PathMapper | None, roots: Sequence[str], movies: dict[str, list[str]]
) -> list[RootReport]:
    """Each root folder's local path, state, and count. Blocking and time-boxed."""
    deadline = time.monotonic() + COUNT_LIMIT_S
    reports: list[RootReport] = []
    for root in roots:
        paths = movies.get(root, [])
        local: Path | None = None
        if mapper is not None:
            try:
                local = mapper.to_local(root)
            except PathMappingError:
                local = None
        if local is None:
            reports.append(RootReport(root, None, "not_set", len(paths)))
            continue
        state = state_of(local)
        report = RootReport(root, local, state, len(paths))
        if state == "found" and mapper is not None:
            report.movies_found = count_found(mapper, paths, deadline)
            report.writable = library_folders.writable_blocker(local) is None
        reports.append(report)
    return reports


def _covers_any(pair: RootMapping, roots: Sequence[str]) -> bool:
    return any(
        PurePosixPath(root) == pair.remote or _under(PurePosixPath(root), pair.remote)
        for root in roots
    )


def _root_states(mapper: PathMapper, roots: Sequence[str]) -> list[tuple[Path, RootState]]:
    """The folder here and its state for each of ``roots`` a pair covers. Blocking."""
    found: list[tuple[Path, RootState]] = []
    for root in roots:
        try:
            local = mapper.to_local(root)
        except PathMappingError:
            continue
        found.append((local, state_of(local)))
    return found


async def refuse_misplaced(session: AsyncSession, pairs: Sequence[RootMapping]) -> None:
    """Refuse a pair whose folder here holds none of the root folders Radarr reports under
    its Radarr folder: it is the wrong folder. When Radarr does not answer, or reports no
    root folder under a pair, there is nothing to judge that pair by and it passes. Raises
    :class:`~marquee.library.library_folders.FolderRefusedError`."""
    roots, _note = await radarr_root_folders(session)
    if not roots:
        return
    for row, pair in enumerate(pairs, start=1):
        covered = [root for root in roots if _covers_any(pair, [root])]
        # A more specific pair beside it answers for its own root folders.
        others = [other for other in pairs if len(other.remote.parts) > len(pair.remote.parts)]
        covered = [root for root in covered if not any(_covers_any(o, [root]) for o in others)]
        if not covered:
            continue
        try:
            states = await asyncio.wait_for(
                asyncio.to_thread(_root_states, PathMapper([pair]), covered), COUNT_LIMIT_S
            )
        except TimeoutError:
            continue
        if states and all(state == "not_found" for _local, state in states):
            names = ", ".join(PurePosixPath(root).name for root in covered[:ROOTS_NAMED])
            more = ", …" if len(covered) > ROOTS_NAMED else ""
            raise library_folders.FolderRefusedError(
                row, "local", f"holds none of Radarr's root folders ({names}{more})."
            )


async def report(session: AsyncSession) -> Report:
    """Everything the card shows. Asks Radarr for its root folders and looks at each one
    here, off the event loop and time-boxed."""
    folders = await library_folders.resolve(session)
    mapper = folders.mapper_or_none()
    roots, note = await radarr_root_folders(session)
    paths = await _present_movie_paths(session)
    await session.commit()

    found_roots: list[RootReport] | None = None
    unreported: list[RootMapping] = []
    if roots is not None:
        movies = movies_by_root(roots, paths)
        try:
            found_roots = await asyncio.wait_for(
                asyncio.to_thread(_look, mapper, roots, movies), COUNT_LIMIT_S + 5
            )
        except TimeoutError:
            found_roots = [
                RootReport(root, None, "unreadable", len(movies.get(root, []))) for root in roots
            ]
        for item in found_roots:
            item.origin = folders.origin_of(item.radarr) if item.local is not None else None
            item.environment_local = folders.environment_local(item.radarr)
        page = folders.mappings if folders.source == "environment" else folders.pairs
        unreported = [pair for pair in page if not _covers_any(pair, roots)]

    example: tuple[str, Path | None] | None = None
    if paths:
        local: Path | None = None
        if mapper is not None:
            try:
                local = mapper.to_local(paths[0])
            except PathMappingError:
                local = None
        example = (paths[0], local)
    return Report(
        folders=folders,
        roots=found_roots,
        radarr_note=note,
        unreported=unreported,
        example=example,
        in_container=settings.production,
    )


# ── Detecting a folder for each root ───────────────────────────────────────


@dataclass
class Detection:
    proposals: dict[str, str | None]
    """Each root folder looked for, and the local folder proposed (``None``: none found)."""
    complete: bool
    """False when the time limit or the folder cap stopped the search early."""


def _sample(root: str, paths: Sequence[str]) -> list[PurePosixPath]:
    """Up to :data:`DETECT_SAMPLE` movie folders under ``root``, relative to it, spread over
    the whole list."""
    root_path = PurePosixPath(root)
    relative = [PurePosixPath(*PurePosixPath(p).parts[len(root_path.parts) :]) for p in paths]
    if len(relative) <= DETECT_SAMPLE:
        return relative
    step = len(relative) / DETECT_SAMPLE
    return [relative[int(i * step)] for i in range(DETECT_SAMPLE)]


def _needed(sample: Sequence[PurePosixPath]) -> int:
    return max(1, math.ceil(DETECT_SHARE * len(sample)))


def _holds(folder: Path, sample: Sequence[PurePosixPath], names: frozenset[str]) -> bool:
    """Whether ``folder`` holds at least :data:`DETECT_SHARE` of the sample. A cheap test on
    the listing first; the full paths only when it passes."""
    needed = _needed(sample)
    if sum(1 for rel in sample if rel.parts[0] in names) < needed:
        return False
    hits = 0
    for rel in sample:
        try:
            if (folder / Path(*rel.parts)).is_dir():
                hits += 1
        except OSError:
            continue
        if hits >= needed:
            return True
    return False


def _visible_folders(folder: Path) -> list[tuple[str, Path]]:
    with os.scandir(folder) as entries:
        return [
            (entry.name, Path(entry.path))
            for entry in entries
            if not entry.name.startswith(".") and entry.is_dir()
        ]


def detect_folders(
    samples: dict[str, list[PurePosixPath]],
    data_dir: Path,
    start: Path = Path("/"),
    limit_s: float = DETECT_LIMIT_S,
    within: Sequence[Path] = (),
) -> Detection:
    """Propose a local folder for each root folder: the same path when it is a folder here
    (and holds the sample), otherwise the shallowest folder holding most of the sample,
    breadth-first from ``start``, at most :data:`DETECT_DEPTH` levels deep. With
    ``within`` (``MOVIE_ROOTS`` when the environment sets the library folders) it searches
    only those folders and inside them, each a candidate itself. Blocking."""
    deadline = time.monotonic() + limit_s
    proposals: dict[str, str | None] = dict.fromkeys(samples)
    for root, sample in samples.items():
        same = Path(root)
        if within and not inside_roots(same, within):
            continue
        try:
            if same.is_dir() and (not sample or _holds(same, sample, _names(same))):
                proposals[root] = str(same)
        except OSError:
            continue
    waiting = {root: sample for root, sample in samples.items() if proposals[root] is None}
    waiting = {root: sample for root, sample in waiting.items() if sample}
    data = _resolved(data_dir)
    listed = 0
    complete = True
    starts = [Path(folder) for folder in within] if within else [start]
    queue: deque[tuple[Path, int]] = deque((folder, 0) for folder in starts)
    while queue and waiting:
        if time.monotonic() > deadline or listed >= DETECT_MAX_FOLDERS:
            complete = False
            break
        folder, depth = queue.popleft()
        try:
            children = _visible_folders(folder)
        except OSError:
            continue
        listed += 1
        names = frozenset(name for name, _ in children)
        for root in list(waiting):
            if (depth > 0 or within) and _holds(folder, waiting[root], names):
                proposals[root] = str(folder)
                del waiting[root]
        if depth >= DETECT_DEPTH:
            continue
        for name, child in sorted(children):
            if depth == 0 and not within and name in SKIPPED_TOP:
                continue
            if data is not None and _resolved(child) == data:
                continue
            queue.append((child, depth + 1))
    return Detection(proposals, complete)


def _names(folder: Path) -> frozenset[str]:
    try:
        return frozenset(name for name, _ in _visible_folders(folder))
    except OSError:
        return frozenset()


def _resolved(path: Path) -> Path | None:
    try:
        return path.resolve()
    except OSError:
        return None


async def detect(session: AsyncSession) -> tuple[Detection | None, str | None]:
    """A proposal for each root folder Radarr reports that has no working folder here."""
    current = await report(session)
    if current.roots is None:
        return None, current.radarr_note
    open_roots = [item.radarr for item in current.roots if item.state != "found"]
    if not open_roots:
        return Detection({}, True), None
    paths = await _present_movie_paths(session)
    if not paths:
        paths = await radarr_movie_paths(session)
    await session.commit()
    movies = movies_by_root([item.radarr for item in current.roots], paths)
    samples = {root: _sample(root, movies.get(root, [])) for root in open_roots}
    within = current.folders.movie_roots if current.folders.source == "environment" else ()
    detection = await asyncio.wait_for(
        asyncio.to_thread(detect_folders, samples, settings.DATA_DIR, within=within),
        DETECT_LIMIT_S + 5,
    )
    return detection, None


# ── The folder picker ──────────────────────────────────────────────────────


@dataclass
class Listing:
    path: str
    parent: str | None
    children: list[tuple[str, str]]
    truncated: bool = False
    error: FilesystemError | None = None


def browse(text: str, data_dir: Path | None = None) -> Listing:
    """The visible folders in ``text`` (never files), for the folder picker. A distinct
    error for a path that is not there, is not a folder, or cannot be read. The data
    folder's ``secrets`` is never listed. Blocking."""
    data_dir = data_dir or settings.DATA_DIR
    if "\0" in text or not text or not Path(text).is_absolute():
        return Listing(text, None, [], error="not_absolute")
    path = Path(text)
    parent = None if path == Path(path.anchor) else str(path.parent)
    try:
        if not path.exists():
            return Listing(text, parent, [], error="not_found")
        if not path.is_dir():
            return Listing(text, parent, [], error="not_a_folder")
        children = _visible_folders(path)
    except PermissionError:
        return Listing(text, parent, [], error="permission_denied")
    except FileNotFoundError:
        return Listing(text, parent, [], error="not_found")
    except NotADirectoryError:
        return Listing(text, parent, [], error="not_a_folder")
    except OSError:
        return Listing(text, parent, [], error="permission_denied")
    secrets = _resolved(data_dir / "secrets")
    shown = sorted(
        (
            (name, str(child))
            for name, child in children
            if secrets is None or _resolved(child) != secrets
        ),
        key=lambda item: item[0].casefold(),
    )
    return Listing(text, parent, shown[:BROWSE_MAX], truncated=len(shown) > BROWSE_MAX)
