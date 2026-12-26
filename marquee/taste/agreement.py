"""How often the owner kept the AI's pick, what is waiting for review, and the taste status.

Agreement is counted over feedback that is not revoked, on
blind runs only (made while the movie had no positive exemplar in the run's profile), the
first such event of each run. A review agrees when the chosen file is the run's pick; it is
"in the top 3" when the chosen candidate's rank was 3 or better; a ``reject`` is reviewed
and neither. Reviews of runs that were not blind, or whose profile is not registered, are
counted apart and never mixed in. A percentage is given only from
:data:`MIN_FOR_PERCENT` reviews; below that, counts alone.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import runs
from marquee.config import pipeline_settings
from marquee.db.models import (
    Artwork,
    Deployment,
    Exemplar,
    Movie,
    PosterRun,
    PreferenceEvent,
    RunCandidate,
    TasteProfile,
)
from marquee.db.models.deployment import INITIATED_BY_POLICY
from marquee.db.models.run import RUN_COMPLETED, RUN_RANKED, RUN_UNRANKED, in_product_loop
from marquee.db.models.taste import (
    ACTION_REJECT,
    ACTION_REMOVE,
    ACTION_REVOKE,
    about_taste,
    about_training_posters,
)
from marquee.library.queries import has_standing_feedback, latest_completed_runs, posters_of
from marquee.taste import exemplars, feedback, rebuild

MIN_FOR_PERCENT = 10
TOP = 3
TOP_DESIGNS = 6


@dataclass
class Tally:
    reviewed: int = 0
    agreed: int = 0
    top3: int = 0

    @property
    def percent(self) -> float | None:
        """Agreed as a percentage, only from :data:`MIN_FOR_PERCENT` reviews."""
        if self.reviewed < MIN_FOR_PERCENT:
            return None
        return round(100 * self.agreed / self.reviewed, 1)

    def text(self) -> str:
        if not self.reviewed:
            return "0 reviewed"
        share = f" ({self.percent:.0f}%)" if self.percent is not None else ""
        return (
            f"{self.agreed} of {self.reviewed} agreed{share}, "
            f"{self.top3} of {self.reviewed} in the top {TOP}"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "reviewed": self.reviewed,
            "agreed": self.agreed,
            "top3": self.top3,
            "percent": self.percent,
        }


@dataclass
class Agreement:
    blind: Tally = field(default_factory=Tally)
    by_profile: dict[int | str, Tally] = field(default_factory=dict)
    by_month: dict[str, Tally] = field(default_factory=dict)
    not_blind: Tally = field(default_factory=Tally)
    unknown: Tally = field(default_factory=Tally)

    def to_dict(self) -> dict[str, Any]:
        return {
            "blind": self.blind.to_dict(),
            "by_profile": {str(k): v.to_dict() for k, v in self.by_profile.items()},
            "by_month": {k: v.to_dict() for k, v in self.by_month.items()},
            "not_blind": self.not_blind.to_dict(),
            "unknown": self.unknown.to_dict(),
        }


def _chosen_rank(event: PreferenceEvent) -> int | None:
    """The chosen candidate's rank in the run, as the owner saw it. Events from before M5c
    have only ``baseline_rank``, which was the run's rank then."""
    for row in event.exposed or []:
        if isinstance(row, dict) and row.get("candidate_id") == event.chosen_source_file:
            rank = row.get("rank", row.get("baseline_rank"))
            return rank if isinstance(rank, int) and not isinstance(rank, bool) else None
    return None


def _count(tally: Tally, event: PreferenceEvent) -> None:
    tally.reviewed += 1
    if event.action == ACTION_REJECT or event.chosen_source_file is None:
        return
    if event.chosen_source_file == event.pick_source_file:
        tally.agreed += 1
    rank = _chosen_rank(event)
    if rank is not None and rank <= TOP:
        tally.top3 += 1


def first_reviews(events: list[PreferenceEvent], revoked: set[int]) -> list[PreferenceEvent]:
    """The first event of each run that is feedback and not revoked, oldest first. A remove
    is not a review of anything and never counts."""
    seen: set[int] = set()
    out: list[PreferenceEvent] = []
    for event in sorted(events, key=lambda e: e.id):
        if event.action in (ACTION_REVOKE, ACTION_REMOVE) or event.id in revoked:
            continue
        run = event.run_id if event.run_id is not None else -event.id
        if run in seen:
            continue
        seen.add(run)
        out.append(event)
    return out


async def agreement(session: AsyncSession) -> Agreement:
    """Decision 10, over every recorded event about taste: an unranked run named no pick to
    agree with."""
    events = list(
        await session.scalars(
            select(PreferenceEvent).where(about_taste()).order_by(PreferenceEvent.id)
        )
    )
    revoked = set(await feedback.revoked_ids(session))
    profiles = dict((await session.execute(select(TasteProfile.sha256, TasteProfile.id))).all())
    result = Agreement()
    for event in first_reviews(events, revoked):
        if event.blind is None:
            _count(result.unknown, event)
            continue
        if not event.blind:
            _count(result.not_blind, event)
            continue
        _count(result.blind, event)
        profile = profiles.get(event.profile_sha256 or "", (event.profile_sha256 or "?")[:12])
        _count(result.by_profile.setdefault(profile, Tally()), event)
        _count(result.by_month.setdefault(event.created_at.strftime("%Y-%m"), Tally()), event)
    return result


# ── What is waiting for review ────────────────────────────────────────────


@dataclass(frozen=True)
class Pending:
    movie_id: int
    title: str
    year: int | None
    run_id: int
    ranked: int | None
    finished_at: datetime | None
    policy_deployed: bool
    blind: bool | None
    designs: int = 0
    """How many designs the ranked posters make: one per stack, and one per poster in none."""
    poster: Artwork | None = None
    """The movie's poster row now, if it has one."""
    pick_id: int | None = None
    """The run's pick, when its file was downloaded (so its image can be shown)."""
    design_ids: tuple[int | None, ...] = ()
    """Up to :data:`TOP_DESIGNS` top design representative candidate ids in rank order
    (``None`` when a design's best variant was never downloaded)."""
    run_type: str = RUN_RANKED
    posters: int | None = None
    """How many posters an unranked run shows; ``None`` for a ranked one (see ``ranked``)."""


async def pending_reviews(
    session: AsyncSession, *, limit: int | None = None, leave_out: Collection[int] = ()
) -> list[Pending]:
    """Movies whose latest completed run has no feedback that is not revoked; those the
    deploy policy deployed first, then the newest runs.

    ``leave_out`` names movies not to list: the review list leaves out a movie that is being
    run again until its new run finishes (:func:`coming_back`).
    """
    latest = latest_completed_runs()
    reviewed = has_standing_feedback(latest.c.run_id)
    policy = exists(
        select(Deployment.id).where(
            Deployment.run_id == latest.c.run_id,
            Deployment.initiated_by == INITIATED_BY_POLICY,
            Deployment.action == "deploy",
        )
    ).label("policy")
    statement = (
        select(Movie, PosterRun, policy)
        .join(latest, latest.c.movie_id == Movie.id)
        .join(PosterRun, PosterRun.id == latest.c.run_id)
        .where(~reviewed, Movie.is_present.is_(True))
        .order_by(policy.desc(), PosterRun.finished_at.desc().nulls_last(), Movie.sort_title)
    )
    if leave_out:
        statement = statement.where(Movie.id.not_in(list(leave_out)))
    if limit is not None:
        statement = statement.limit(limit)
    rows = (await session.execute(statement)).all()
    posters = await posters_of(session, [movie.id for movie, _, _ in rows])
    picks: dict[int, int] = {}
    designs: dict[int, int] = {}
    top_design_ids: dict[int, list[int | None]] = {}
    if rows:
        run_ids = [run.id for _, run, _ in rows]
        found = await session.execute(
            select(
                RunCandidate.run_id,
                RunCandidate.id,
                RunCandidate.stack_rank,
                RunCandidate.rank,
                RunCandidate.sha256,
                RunCandidate.is_pick,
            )
            .where(
                RunCandidate.run_id.in_(run_ids),
                or_(RunCandidate.rank.is_not(None), RunCandidate.is_pick.is_(True)),
            )
            .order_by(RunCandidate.run_id, RunCandidate.rank.nulls_last(), RunCandidate.id)
        )
        seen_stacks: dict[int, set[int]] = {}
        for cand in found:
            rid = cand.run_id
            if cand.is_pick and cand.sha256 is not None:
                picks[rid] = cand.id
            if cand.rank is None:
                continue
            if cand.stack_rank is not None:
                stacks = seen_stacks.setdefault(rid, set())
                if cand.stack_rank in stacks:
                    continue
                stacks.add(cand.stack_rank)
            designs[rid] = designs.get(rid, 0) + 1
            reps = top_design_ids.setdefault(rid, [])
            if len(reps) < TOP_DESIGNS:
                reps.append(cand.id if cand.sha256 is not None else None)
    shown = await _shown_by_unranked(
        session, [run.id for _, run, _ in rows if run.run_type == RUN_UNRANKED]
    )
    out = []
    for movie, run, deployed in rows:
        unranked = shown.get(run.id)
        out.append(
            Pending(
                movie_id=movie.id,
                title=movie.title,
                year=movie.year,
                run_id=run.id,
                ranked=run.ranked_count,
                finished_at=run.finished_at,
                policy_deployed=bool(deployed),
                blind=await feedback.blind_for(session, run),
                designs=unranked.designs if unranked else designs.get(run.id, 0),
                poster=posters.get(movie.id),
                pick_id=picks.get(run.id),
                design_ids=(
                    tuple(unranked.first) if unranked else tuple(top_design_ids.get(run.id, ()))
                ),
                run_type=run.run_type,
                posters=unranked.posters if unranked else None,
            )
        )
    return out


@dataclass
class _Shown:
    posters: int = 0
    designs: int = 0
    first: list[int | None] = field(default_factory=list)
    """The first poster of each of the first :data:`TOP_DESIGNS` designs."""


async def _shown_by_unranked(session: AsyncSession, run_ids: list[int]) -> dict[int, _Shown]:
    """What each unranked run shows, by run id."""
    shown = {run_id: _Shown() for run_id in run_ids}
    if not run_ids:
        return shown
    found = await session.scalars(
        select(RunCandidate).where(
            RunCandidate.run_id.in_(run_ids), RunCandidate.stack_rank.is_not(None)
        )
    )
    seen: dict[int, set[int]] = {}
    for row in sorted((row for row in found if runs.is_shown(row)), key=runs.place):
        run = shown[row.run_id]
        run.posters += 1
        designs = seen.setdefault(row.run_id, set())
        assert row.stack_rank is not None
        if row.stack_rank in designs:
            continue
        designs.add(row.stack_rank)
        run.designs += 1
        if len(run.first) < TOP_DESIGNS:
            run.first.append(row.id if row.sha256 is not None else None)
    return shown


async def coming_back(session: AsyncSession, being_run: Collection[int]) -> int:
    """How many of ``being_run`` (movies with a run queued or running) already have a
    completed run of the product loop: each is being run again, and its new run waits for a
    review when it finishes. A movie on its first run is not counted."""
    if not being_run:
        return 0
    count = await session.scalar(
        select(func.count(func.distinct(PosterRun.movie_id)))
        .join(Movie, Movie.id == PosterRun.movie_id)
        .where(
            PosterRun.movie_id.in_(list(being_run)),
            PosterRun.state == RUN_COMPLETED,
            in_product_loop(),
            Movie.is_present.is_(True),
        )
    )
    return count or 0


@dataclass(frozen=True)
class EventPage:
    total: int
    items: list[tuple[PreferenceEvent, str, int | None]]
    """Each event with its movie's title and year."""


async def list_events(
    session: AsyncSession, *, movie_id: int | None = None, page: int = 1, page_size: int = 50
) -> EventPage:
    """The preference events that can make or end a training poster, newest first, revokes
    included, with each movie's title and year. A dismissed unranked run is not among them
    (``feedback.events_of_run`` has it)."""
    conditions = [about_training_posters()]
    if movie_id is not None:
        conditions.append(PreferenceEvent.movie_id == movie_id)
    total = await session.scalar(
        select(func.count()).select_from(PreferenceEvent).where(*conditions)
    )
    rows = await session.execute(
        select(PreferenceEvent, Movie.title, Movie.year)
        .join(Movie, Movie.id == PreferenceEvent.movie_id)
        .where(*conditions)
        .order_by(PreferenceEvent.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return EventPage(total=total or 0, items=[(e, title, year) for e, title, year in rows])


async def run_reviewed(session: AsyncSession, run_id: int) -> bool:
    """Whether the run has feedback that is not revoked."""
    return bool(await session.scalar(select(has_standing_feedback(literal(run_id)))))


# ── The status ────────────────────────────────────────────────────────────


@dataclass
class Status:
    exemplars: dict[str, dict[str, int]]
    """state -> polarity -> count."""
    profile: TasteProfile | None
    revision: str
    rebuild_due: bool
    agreement: Agreement
    residual_subjects: int
    residual_pairs: int
    residual_min_subjects: int
    residual_min_pairs: int
    pending_reviews: int
    residual: dict[str, Any] = field(default_factory=dict)
    """What :func:`marquee.taste.residuals.state` says."""

    def to_dict(self) -> dict[str, Any]:
        profile = self.profile
        return {
            "exemplars": self.exemplars,
            "profile": (
                {
                    "id": profile.id,
                    "sha256": profile.sha256,
                    "source": profile.source,
                    "revision": profile.revision,
                    "positives": profile.positives,
                    "negatives": profile.negatives,
                    "created_at": profile.created_at.isoformat(),
                }
                if profile is not None
                else None
            ),
            "profile_ready": rebuild.profile_exists(),
            "revision": self.revision,
            "rebuild_due": self.rebuild_due,
            "agreement": self.agreement.to_dict(),
            "residual": {
                **self.residual,
                "subjects": self.residual_subjects,
                "pairs": self.residual_pairs,
                "min_subjects": self.residual_min_subjects,
                "min_pairs": self.residual_min_pairs,
                "trained": bool(self.residual.get("active")),
            },
            "pending_reviews": self.pending_reviews,
        }


async def status(session: AsyncSession, *, leave_out: Collection[int] = ()) -> Status:
    """Exemplars by state and polarity, the active profile and whether a rebuild is due,
    agreement, and the residual: what the events give it and its state.

    ``leave_out`` is passed to :func:`pending_reviews`: the API names the movies being run,
    so its count is the Review list's.
    """
    from marquee.ml.residual import build_residual_pairs
    from marquee.taste import residuals

    counts: dict[str, dict[str, int]] = {}
    rows = await session.execute(
        select(Exemplar.state, Exemplar.polarity, func.count()).group_by(
            Exemplar.state, Exemplar.polarity
        )
    )
    for state, polarity, count in rows:
        counts.setdefault(state, {})[polarity] = int(count)
    profile = await rebuild.active_profile(session)
    revision = await exemplars.revision(session)
    liked = counts.get("active", {}).get("positive", 0)
    pairs = build_residual_pairs(await feedback.residual_events(session))
    return Status(
        exemplars=counts,
        profile=profile,
        revision=revision,
        rebuild_due=(
            profile.revision != revision
            if profile is not None
            else liked > 0 and await rebuild.could_publish(session, liked)
        ),
        agreement=await agreement(session),
        residual_subjects=len({pair.subject for pair in pairs}),
        residual_pairs=len(pairs),
        residual_min_subjects=pipeline_settings.RESIDUAL_MIN_SUBJECTS,
        residual_min_pairs=pipeline_settings.RESIDUAL_MIN_PAIRS,
        pending_reviews=len(await pending_reviews(session, leave_out=leave_out)),
        residual=await residuals.state(session),
    )
