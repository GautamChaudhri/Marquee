"""What the taste map page reads: the map file of the active profile (or the newest older one
while it is built), tied to exemplar rows and joined to the movies and the newest blind
evaluation on every read, so titles, genres, and landings are never stale.

Rows are tied by hash for liked rows (an exemplar of polarity positive with that SHA-256) and
by kept file name for disliked rows (as the mask in :mod:`marquee.taste.blind` names them),
preferring an active exemplar, then the newest. Never by a title read out of a file name. A
row tied to nothing is left out and counted.

It only reads: it never builds a map and never queues one.
"""

from __future__ import annotations

import asyncio
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import pipeline_settings
from marquee.db.models import Exemplar, Job, Movie, TasteProfile
from marquee.db.models.evaluation import EvaluationResult
from marquee.db.models.taste import POLARITY_NEGATIVE, POLARITY_POSITIVE, STATE_ACTIVE
from marquee.taste import evaluation, map_file, rebuild
from marquee.taste.map import MIN_ROWS

State = Literal["ready", "none", "too_few", "no_profile"]
JOB_KIND = "taste_map"


@dataclass(frozen=True)
class Landing:
    outcome: str
    card: int | None
    same_design: bool | None


@dataclass(frozen=True)
class Point:
    exemplar_id: int
    movie_id: int
    title: str
    year: int | None
    genres: list[str]
    liked: bool
    source: str
    event_id: int | None
    state: str
    ended_by_event_id: int | None
    pos2: tuple[float, float]
    pos3: tuple[float, float, float]
    group: int | None
    measures: dict[str, float | None]
    nearest: list[tuple[int, float]]
    landing: Landing | None


@dataclass(frozen=True)
class Group:
    id: int
    name: str
    size: int


@dataclass
class MapView:
    state: State
    current: bool = False
    job: Job | None = None
    method: str | None = None
    fallback: str | None = None
    built_at: datetime | None = None
    profile_id: int | None = None
    left_out: int = 0
    points: list[Point] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    evaluation_id: int | None = None
    evaluation_finished_at: datetime | None = None


_cache: dict[Path, tuple[tuple[int, int], map_file.MapFile]] = {}


def _load(path: Path) -> map_file.MapFile | None:
    """The map in ``path``, read once per change of the file. Blocking."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        _cache.pop(path, None)
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    found = map_file.read(path, model_name=pipeline_settings.AI_MODEL)
    if found is not None:
        if len(_cache) >= 4:
            _cache.clear()
        _cache[path] = (stamp, found)
    return found


def _shown(active_sha: str) -> tuple[map_file.MapFile | None, bool]:
    """The active profile's map, or the newest older one; and whether it is the active's.
    Blocking."""
    found = _load(map_file.map_path(active_sha))
    if found is not None:
        return found, True
    for path in map_file.maps_on_disk():
        if path.name == f"{active_sha}{map_file.SUFFIX}":
            continue
        older = _load(path)
        if older is not None:
            return older, False
    return None, False


async def _newest_job(session: AsyncSession) -> Job | None:
    return await session.scalar(
        select(Job).where(Job.kind == JOB_KIND).order_by(Job.id.desc()).limit(1)
    )


def _job_to_show(job: Job | None, built_at: datetime | None) -> Job | None:
    """The newest map job while it is queued or running, or when it failed after the map
    shown was built (or with no map shown)."""
    if job is None:
        return None
    if job.state in ("queued", "running"):
        return job
    if job.state == "failed":
        finished = job.finished_at or job.updated_at
        if built_at is None or finished is None or finished > built_at:
            return job
    return None


async def _exemplars(
    session: AsyncSession, data: map_file.MapFile
) -> dict[str, tuple[Exemplar, Movie]]:
    """Each row's exemplar and movie, by the row's key."""
    shas = sorted(
        {sha for sha, liked in zip(data.poster_sha256s, data.liked, strict=True) if liked}
    )
    names = sorted(
        {name for name, liked in zip(data.poster_names, data.liked, strict=True) if not liked}
    )
    if not shas and not names:
        return {}
    rows = await session.execute(
        select(Exemplar, Movie)
        .join(Movie, Movie.id == Exemplar.movie_id)
        .where(
            or_(
                and_(Exemplar.polarity == POLARITY_POSITIVE, Exemplar.sha256.in_(shas)),
                and_(Exemplar.polarity == POLARITY_NEGATIVE, Exemplar.file_name.in_(names)),
            )
        )
    )
    found: dict[str, tuple[Exemplar, Movie]] = {}
    for exemplar, movie in rows:
        key = (
            f"pos:{exemplar.sha256}"
            if exemplar.polarity == POLARITY_POSITIVE
            else f"neg:{exemplar.file_name}"
        )
        held = found.get(key)
        rank = (exemplar.state == STATE_ACTIVE, exemplar.id)
        if held is None or rank > (held[0].state == STATE_ACTIVE, held[0].id):
            found[key] = (exemplar, movie)
    return found


def group_names(members: dict[int, list[list[str]]]) -> dict[int, str]:
    """A name for each group from its liked members' genres, groups taken in id order: its
    two most common first genres ("Horror and Thriller"); a name already taken pairs the
    first with the next most common genre instead, and failing that gets the group's number."""
    taken: set[str] = set()
    names: dict[int, str] = {}
    for group in sorted(members):
        firsts = Counter(genres[0] for genres in members[group] if genres)
        ranked = [genre for genre, _ in sorted(firsts.items(), key=lambda kv: (-kv[1], kv[0]))]
        if not ranked:
            # No first genre to go by: the other genres the members carry.
            every = Counter(g for genres in members[group] for g in genres)
            ranked = [genre for genre, _ in sorted(every.items(), key=lambda kv: (-kv[1], kv[0]))]
        candidates = [f"{ranked[0]} and {other}" for other in ranked[1:]]
        if ranked:
            candidates.append(ranked[0])
        name = next((c for c in candidates if c not in taken), None)
        if name is None:
            name = f"{candidates[0] if candidates else 'Group'} {group + 1}"
        taken.add(name)
        names[group] = name
    return names


def _finite(value: float, digits: int) -> float | None:
    return round(float(value), digits) if math.isfinite(value) else None


async def _landings(
    session: AsyncSession,
) -> tuple[int | None, datetime | None, dict[int, Landing]]:
    latest = await evaluation.latest_succeeded(session)
    if latest is None:
        return None, None, {}
    finished = await session.scalar(select(Job.finished_at).where(Job.id == latest.job_id))
    rows = await session.scalars(
        select(EvaluationResult).where(EvaluationResult.evaluation_id == latest.id)
    )
    return (
        latest.id,
        finished,
        {r.movie_id: Landing(r.outcome, r.card, r.same_design) for r in rows},
    )


async def read(session: AsyncSession) -> MapView:
    """The map page's answer. Reads only."""
    active: TasteProfile | None = await rebuild.active_profile(session)
    job = await _newest_job(session)
    if active is None:
        return MapView(state="no_profile", job=_job_to_show(job, None))
    if active.positives + active.negatives < MIN_ROWS:
        return MapView(state="too_few", job=_job_to_show(job, None))
    data, current = await asyncio.to_thread(_shown, active.sha256)
    if data is None:
        return MapView(state="none", job=_job_to_show(job, None))

    tied = await _exemplars(session, data)
    evaluation_id, finished, landings = await _landings(session)
    keys = data.keys()
    exemplar_of_row: list[int | None] = [tied[key][0].id if key in tied else None for key in keys]
    has_groups = bool((data.groups >= 0).any())
    points: list[Point] = []
    for row, key in enumerate(keys):
        if key not in tied:
            continue
        exemplar, movie = tied[key]
        liked = bool(data.liked[row])
        nearest = [
            (exemplar_of_row[int(other)], _finite(sim, 3))
            for other, sim in zip(data.nearest[row], data.nearest_similarity[row], strict=True)
        ]
        points.append(
            Point(
                exemplar_id=exemplar.id,
                movie_id=movie.id,
                title=movie.title,
                year=movie.year,
                genres=list(movie.genres or []),
                liked=liked,
                source=exemplar.source,
                event_id=exemplar.event_id,
                state=exemplar.state,
                ended_by_event_id=exemplar.ended_by_event_id,
                pos2=(round(float(data.pos2[row, 0]), 4), round(float(data.pos2[row, 1]), 4)),
                pos3=(
                    round(float(data.pos3[row, 0]), 4),
                    round(float(data.pos3[row, 1]), 4),
                    round(float(data.pos3[row, 2]), 4),
                ),
                group=int(data.groups[row]) if has_groups else None,
                measures={
                    name: _finite(float(values[row]), 4) for name, values in data.measures.items()
                },
                nearest=[(e, s) for e, s in nearest if e is not None and s is not None],
                # A landing is where the movie's hand pick landed: a liked poster's.
                landing=landings.get(movie.id) if liked else None,
            )
        )

    groups: list[Group] = []
    if has_groups:
        members: dict[int, list[list[str]]] = {}
        sizes: Counter[int] = Counter()
        for point in points:
            assert point.group is not None
            sizes[point.group] += 1
            members.setdefault(point.group, [])
            if point.liked:
                members[point.group].append(point.genres)
        names = group_names(members)
        groups = [Group(g, names[g], sizes[g]) for g in sorted(sizes)]

    profile = active if current else await rebuild.profile_by_sha(session, data.profile_sha256)
    return MapView(
        state="ready",
        current=current,
        job=_job_to_show(job, data.built_at),
        method=data.method,
        fallback=data.fallback,
        built_at=data.built_at,
        profile_id=profile.id if profile is not None else None,
        left_out=len(keys) - len(points),
        points=points,
        groups=groups,
        evaluation_id=evaluation_id,
        evaluation_finished_at=finished,
    )
