"""Re-sorting a movie's run awaiting review under its text policy now, from the run's record.

The engine does the sorting (``marquee.pipeline.resort``); this module decides whether a run
may be re-sorted, loads it, and writes the result: the archive (through a temporary name),
then the run's candidate rows, updated in place so their ids stay, and the run's counts, the
policy it is sorted with, and when. It deploys nothing, queues nothing (the caller queues
the large copies of newly ranked posters), and sends no notification.

A run can be re-sorted when it is its movie's run awaiting review (the newest completed run
of the product loop, with no standing answer), was made with a record to re-sort from
(``text_policy`` set and ``resort.json.gz`` in its folder), its learned correction is still
kept when one ranked it, and no run of the movie is queued or running. Anything else is
"rerun required", with the reason. It is safe to repeat: the archive is written before the
rows, so a crash leaves the old run or the new archive with old rows, and a repeat completes
it (the re-sort reads the record, not the archive's decisions).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import large, runs
from marquee.config import settings
from marquee.db.models import PosterRun, RunCandidate
from marquee.db.models.run import RUN_COMPLETED, RUN_UNRANKED
from marquee.library import text_profiles
from marquee.library.queries import has_standing_feedback
from marquee.logging import with_detail
from marquee.pipeline import resort as engine
from marquee.pipeline import runner

logger = logging.getLogger(__name__)

State = Literal["none", "current", "stale", "rerun_required"]

BEING_RUN = "A run of this movie is queued or running"
ANSWERED = "The run already has an answer"
UNRANKED = "The run is unranked"


class ResortRefusedError(Exception):
    """The run cannot be re-sorted; the message says why."""


@dataclass(frozen=True)
class ResortState:
    """Where a movie's run awaiting review stands against its text policy now."""

    state: State
    run_id: int | None = None
    sorted_with: str | None = None
    """The name of the profile the run is sorted with."""
    reason: str | None = None
    """Why it cannot be re-sorted, with ``rerun_required``: a phrase, for a line that says
    "Rerun required" itself."""


@dataclass
class Resorted:
    run: PosterRun
    ranked_before: int
    ranked_after: int
    newly_ranked: list[str] = field(default_factory=list)
    """Ranked now, not before: the files whose large copies the caller may fetch."""


async def review_run(session: AsyncSession, movie_id: int) -> PosterRun | None:
    """The movie's run awaiting review: its newest completed run of the product loop, when
    it has no standing answer."""
    newest = await session.scalar(
        select(func.max(PosterRun.id)).where(
            PosterRun.movie_id == movie_id,
            PosterRun.state == RUN_COMPLETED,
            PosterRun.masked.is_(False),
        )
    )
    if newest is None:
        return None
    if await session.scalar(
        select(has_standing_feedback(PosterRun.id)).where(PosterRun.id == newest)
    ):
        return None
    return await session.get(PosterRun, newest)


def _profile_name(policy: dict[str, Any] | None) -> str | None:
    profile = (policy or {}).get("profile")
    return profile.get("name") if isinstance(profile, dict) else None


def is_current(run: PosterRun, policy: text_profiles.TextPolicy) -> bool:
    """The run is sorted with what ``policy`` does (compared by effect, never by name)."""
    return run.text_policy is not None and text_profiles.comparable(
        run.text_policy
    ) == text_profiles.comparable(text_profiles.policy_payload(policy))


async def rerun_reason(session: AsyncSession, run: PosterRun, *, being_run: bool) -> str | None:
    """Why ``run`` cannot be re-sorted from its record, as a phrase; None when it can."""
    refused = await _refusal(session, run, being_run=being_run)
    return refused.reason if isinstance(refused, engine.RerunRequiredError) else refused


async def _refusal(
    session: AsyncSession, run: PosterRun, *, being_run: bool
) -> str | engine.RerunRequiredError | None:
    """What stops a re-sort of ``run``: the engine's error when only a rerun helps, else why
    as a phrase; None when nothing does."""
    if run.masked or run.state != RUN_COMPLETED:
        return "Only a completed run can be re-sorted"
    if run.run_type == RUN_UNRANKED:
        return UNRANKED
    if being_run:
        return BEING_RUN
    if await session.scalar(
        select(has_standing_feedback(PosterRun.id)).where(PosterRun.id == run.id)
    ):
        return ANSWERED
    if run.text_policy is None:
        return engine.RerunRequiredError(engine.EARLIER_VERSION)
    folder = runs.run_dir(run.run_folder)
    if not (folder / engine.RESORT_RECORD).is_file():
        return engine.RerunRequiredError(engine.EARLIER_VERSION)
    if run.scorer_name == "residual":
        record = await asyncio.to_thread(_read_record, folder)
        if isinstance(record, engine.RerunRequiredError):
            return record
        name = (record.get("scorer") or {}).get("residual_file")
        if not name or not (settings.residuals_dir / str(name)).is_file():
            return engine.RerunRequiredError(engine.CORRECTION_GONE)
    return None


async def state_of(
    session: AsyncSession, movie_id: int, policy: text_profiles.TextPolicy, *, being_run: bool
) -> ResortState:
    """The state of ``movie_id``'s run awaiting review against ``policy``."""
    run = await review_run(session, movie_id)
    if run is None or run.run_type == RUN_UNRANKED:
        # An unranked run read no text: the movie's settings wait for its next ranked run.
        return ResortState("none")
    sorted_with = _profile_name(run.text_policy)
    if is_current(run, policy):
        return ResortState("current", run.id, sorted_with)
    reason = await rerun_reason(session, run, being_run=being_run)
    if reason is None:
        return ResortState("stale", run.id, sorted_with)
    return ResortState("rerun_required", run.id, sorted_with, reason)


def _read_record(folder: Path) -> dict[str, Any] | engine.RerunRequiredError:
    try:
        return engine.read_record(folder / engine.RESORT_RECORD)
    except engine.RerunRequiredError as exc:
        return exc


def _extras(policy: text_profiles.TextPolicy) -> dict[str, Any]:
    """The policy as the text gate's task extras name it (``PosterTextFilter``)."""
    profile = policy.profile
    return engine.policy_extras(
        {
            "profile": profile.gate_payload(),
            "profile_id": profile.key,
            "profile_name": profile.name,
            "profile_scope": "movie",
        },
        list(policy.extra_allowed),
    )


def _sort(folder: Path, policy: text_profiles.TextPolicy) -> engine.ResortOutcome:
    """Blocking: read the run's archive and record, sort, and write the archive."""
    archive = folder / runs.RUN_ARCHIVE
    try:
        payload = json.loads(archive.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise engine.RerunRequiredError(engine.UNREADABLE, f"{archive.name}: {exc}") from exc
    record = engine.read_record(folder / engine.RESORT_RECORD)
    outcome = engine.resort(
        payload,
        record,
        _extras(policy),
        folder=folder,
        residual_dir=settings.residuals_dir,
    )
    temporary = folder / f".{runs.RUN_ARCHIVE}.part"
    runner.write_run_json(temporary, outcome.payload)
    temporary.replace(archive)
    return outcome


async def resort_run(
    session: AsyncSession, run: PosterRun, policy: text_profiles.TextPolicy, *, being_run: bool
) -> Resorted:
    """Re-sort ``run`` under ``policy``, under the movie's write lock. Raises
    :class:`ResortRefusedError` with the reason when it cannot. It commits."""
    await session.execute(select(func.pg_advisory_xact_lock(runs.WRITE_LOCK_CLASS, run.movie_id)))
    await session.refresh(run)
    refused = await _refusal(session, run, being_run=being_run)
    if refused is not None:
        raise ResortRefusedError(str(refused))
    rows = {
        row.source_file: row
        for row in await session.scalars(select(RunCandidate).where(RunCandidate.run_id == run.id))
    }
    ranked_before = {name for name, row in rows.items() if row.rank is not None}
    folder = runs.run_dir(run.run_folder)
    try:
        outcome = await asyncio.to_thread(_sort, folder, policy)
    except engine.RerunRequiredError as exc:
        logger.warning("RESORT | run %d not re-sorted: %s", run.id, with_detail(exc))
        raise ResortRefusedError(str(exc)) from exc
    pick = outcome.ranked[0] if outcome.ranked else None
    # One pick per run (a unique index): the old one goes before the new one is set.
    for row in rows.values():
        row.is_pick = False
    await session.flush()
    for candidate in outcome.payload["diagnostic_ledger"]["candidates"]:
        row = rows.get(str(candidate["orig_filename"]))
        if row is None:
            continue
        row.stage_reached = candidate.get("stage_reached")
        row.gate_decision = candidate.get("gate_decision")
        row.rejection_reason = candidate.get("rejection_reason")
        row.rank = candidate.get("rank")
        row.final_score = candidate.get("final_score")
        row.stack_rank = candidate.get("stack_rank")
        row.stack_label = candidate.get("stack_label")
        row.is_pick = row.source_file == pick
    run.ranked_count = len(outcome.ranked)
    run.counts = {**(run.counts or {}), **outcome.counts}
    run.engine_status = outcome.status
    run.text_policy = text_profiles.policy_payload(policy)
    run.resorted_at = datetime.now(UTC)
    await session.commit()
    logger.info(
        "RESORT | run %d: %d ranked, was %d", run.id, len(outcome.ranked), len(ranked_before)
    )
    have_large = await asyncio.to_thread(large.available, run.run_folder)
    return Resorted(
        run=run,
        ranked_before=len(ranked_before),
        ranked_after=len(outcome.ranked),
        newly_ranked=[
            name
            for name in outcome.ranked
            if name not in ranked_before and large.large_name(name) not in have_large
        ],
    )
