"""Feedback: the owner's review of a run, recorded as one append-only preference event.

What each act does (decision 4 of the M5b brief):

========== ==================== ============================ =================================
action     chosen               positive exemplar            negative exemplars
========== ==================== ============================ =================================
approval   the run's pick       0.75, only with no active    none
                                positive
override   the candidate named  1.0, replaces the active one none
rank       first of the order   1.0, replaces the active one each hated candidate ranked
                                                             ``FEEDBACK_HARD_NEGATIVE_RANK_MAX``
                                                             or better
reject     none                 none                         the same, from every shown one
                                                             when none is named
========== ==================== ============================ =================================

An unranked run takes two answers of its own, and only those. ``select`` deploys the candidate
named and makes it a positive at 1.0, which replaces the active one, as an override does.
``dismiss`` settles the run and does neither. Nothing was ranked, so agreement and the learned
correction read neither of them (:func:`marquee.db.models.taste.about_taste`).

An override that names the pick is recorded as an approval. A hated candidate whose bytes are
the movie's active positive ends that positive. When one event hates more hard negatives than
a movie may hold, the best-ranked :data:`~marquee.taste.exemplars.MAX_ACTIVE_NEGATIVES` become
negatives and the rest make nothing. A revoke brings back what its event ended, as far as the
rules allow (:func:`marquee.taste.exemplars.revoke_event`). A ``remove`` (:func:`remove`)
is not about a run: the owner stops learning from one active exemplar, and its revoke is
the undo. Feedback goes to a movie's latest
completed run only. An event keeps its own copy of what was shown, because ``run_candidates`` rows go
when their run does: each shown candidate by TMDB's file name, with its hash, rank, score,
stack, and the normalised features from the run's archive.

The exemplars an event makes are active as soon as it is recorded, whatever happens to the
deploy the jobs layer queues for it (:mod:`marquee.jobs.review`). Nothing here commits.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import runs
from marquee.config import pipeline_settings
from marquee.db.models import Exemplar, Movie, PosterRun, PreferenceEvent, RunCandidate
from marquee.db.models.run import RUN_COMPLETED, RUN_UNRANKED, in_product_loop
from marquee.db.models.taste import (
    ACTION_APPROVAL,
    ACTION_DISMISS,
    ACTION_OVERRIDE,
    ACTION_RANK,
    ACTION_REJECT,
    ACTION_REMOVE,
    ACTION_REVOKE,
    ACTION_SELECT,
    MAX_EXPOSED,
    MAX_IDEMPOTENCY_KEY,
    POLARITY_POSITIVE,
    STATE_ACTIVE,
    UNRANKED_ACTIONS,
    about_taste,
)
from marquee.logging import PlainMessageError
from marquee.taste import exemplars, rebuild

logger = logging.getLogger(__name__)

FEEDBACK_ACTIONS = (
    ACTION_APPROVAL,
    ACTION_OVERRIDE,
    ACTION_RANK,
    ACTION_REJECT,
    *UNRANKED_ACTIONS,
)
DEPLOYING = frozenset({ACTION_APPROVAL, ACTION_OVERRIDE, ACTION_RANK, ACTION_SELECT})


class FeedbackError(PlainMessageError):
    """Feedback cannot be recorded as asked; the message says why."""


class UnknownRunError(FeedbackError):
    """No such run."""


class UnknownCandidateError(FeedbackError):
    """A candidate named is not one of the run's."""


class UnknownEventError(FeedbackError):
    """No such event."""


class UnknownExemplarError(FeedbackError):
    """No such exemplar."""


class FeedbackRefusedError(FeedbackError):
    """The run, the candidates, or the event do not allow this feedback."""


@dataclass
class Outcome:
    """What one act of feedback recorded and changed."""

    event: PreferenceEvent
    changes: exemplars.Changes = field(default_factory=exemplars.Changes)
    replayed: bool = False
    """The idempotency key was used before: this is that event, and nothing changed now."""
    deploy_candidate_id: int | None = None
    """The run candidate a deploy should write (approval, override, rank), else ``None``."""
    revision_before: str | None = None
    revision_after: str | None = None

    @property
    def revision_changed(self) -> bool:
        return not self.replayed and self.revision_before != self.revision_after


def check_key(key: str) -> str:
    if not isinstance(key, str) or not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY:
        raise FeedbackRefusedError(
            "Invalid request", f"an idempotency key is 1 to {MAX_IDEMPOTENCY_KEY} characters long"
        )
    return key


async def event_by_key(session: AsyncSession, key: str) -> PreferenceEvent | None:
    return await session.scalar(
        select(PreferenceEvent).where(PreferenceEvent.idempotency_key == key)
    )


async def latest_completed_run_id(session: AsyncSession, movie_id: int) -> int | None:
    """The run feedback goes to: the movie's latest completed run of the product loop (a
    masked run never counts)."""
    return await session.scalar(
        select(func.max(PosterRun.id)).where(
            PosterRun.movie_id == movie_id, PosterRun.state == RUN_COMPLETED, in_product_loop()
        )
    )


async def blind_for(session: AsyncSession, run: PosterRun) -> bool | None:
    """Whether the run's profile had no positive exemplar of its movie; ``None`` when that
    profile is not registered, so nobody can say. A masked run is blind by construction:
    its movie's exemplars were left out of the profile it scored against. An unranked run
    used no profile, so the question does not arise (``None``)."""
    if run.masked:
        return True
    if run.run_type == RUN_UNRANKED:
        return None
    profile = await rebuild.profile_by_sha(session, run.profile_sha256)
    if profile is None:
        return None
    return run.movie_id not in set(profile.positive_movie_ids or [])


def _stack(row: RunCandidate) -> str | None:
    if row.stack_rank is None:
        return row.stack_label
    return f"{row.stack_rank}{row.stack_label or ''}"


def _archive_rows(folder: Path) -> dict[str, dict[str, Any]]:
    """The run archive's ledger rows by TMDB file name. Blocking."""
    try:
        payload = json.loads((folder / runs.RUN_ARCHIVE).read_text(encoding="utf-8"))
        rows = payload["diagnostic_ledger"]["candidates"]
        return {str(row["orig_filename"]): row for row in rows if isinstance(row, dict)}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FeedbackRefusedError("Run record unreadable") from exc


def _finite(value: Any) -> dict[str, float]:
    """The normalised features that are finite numbers; anything else is left out."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, float] = {}
    for name, raw in value.items():
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            continue
        number = float(raw)
        if number == number and abs(number) != float("inf"):
            out[str(name)] = number
    return out


BASELINE_SCORE = "baseline_score"
"""The weighted scorer's score, which the residual scorer keeps in a candidate's
contributions (``pipeline/scorer.py::ResidualScorer``)."""


def baseline_of(archived: dict[str, dict[str, Any]]) -> dict[str, tuple[int, float]]:
    """For a run the residual ranked: each ranked candidate's weighted score, and its rank by
    that score (ties by the run's rank). The residual trains from these, never from its own
    scores, or each training would learn from the one before."""
    scores: dict[str, float] = {}
    ranks: dict[str, int] = {}
    for name, row in archived.items():
        rank = row.get("rank")
        if rank is None:
            continue
        value = (row.get("contributions") or {}).get(BASELINE_SCORE)
        if isinstance(value, bool) or not isinstance(value, int | float) or value != value:
            # The residual ranked the run, and its baseline cannot be recorded without this.
            raise FeedbackRefusedError("Run record incomplete. Run the movie again.")
        scores[name], ranks[name] = float(value), int(rank)
    order = sorted(scores, key=lambda name: (-scores[name], ranks[name], name))
    return {name: (position, scores[name]) for position, name in enumerate(order, 1)}


def exposed_row(
    row: RunCandidate,
    archived: dict[str, Any] | None,
    baseline: dict[str, tuple[int, float]] | None = None,
) -> dict[str, Any]:
    """One shown candidate, as an event keeps it.

    ``baseline_rank`` and ``baseline_score`` are the weighted scorer's: the run's own rank and
    score, unless the residual ranked the run, when ``baseline`` (:func:`baseline_of`) holds
    them. ``rank`` is always the run's own rank, the order the owner was shown.
    """
    weighted = (baseline or {}).get(row.source_file)
    shown: dict[str, Any] = {
        "candidate_id": row.source_file,
        "sha256": row.sha256,
        "rank": row.rank,
        "baseline_rank": weighted[0] if weighted else row.rank,
        "baseline_score": weighted[1] if weighted else row.final_score,
        "stack": _stack(row),
        "normalized_features": _finite((archived or {}).get("normalized_features")),
    }
    # A poster from a source other than TMDB says which, and who made it where the source
    # names one; a row without ``provider`` is TMDB's, as every row before poster sources.
    if row.provider != "tmdb":
        shown["provider"] = row.provider
        if (creator := _creator(row.provider_meta)) is not None:
            shown["creator"] = creator
    return shown


def _creator(meta: dict[str, Any] | None) -> str | None:
    value = (meta or {}).get("creator_username")
    return value if isinstance(value, str) and value else None


def _ids(value: list[int] | None) -> list[int]:
    ids = list(value or [])
    if len(set(ids)) != len(ids):
        raise FeedbackRefusedError("The same poster is listed twice")
    return ids


def hard_negatives(hated: list[RunCandidate]) -> list[RunCandidate]:
    """The hated candidates that become negative exemplars: those ranked
    ``FEEDBACK_HARD_NEGATIVE_RANK_MAX`` or better, best-ranked first, at most as many as a
    movie may hold. An easy negative informs the order, not the exemplars."""
    hard_max = pipeline_settings.FEEDBACK_HARD_NEGATIVE_RANK_MAX
    hard = sorted(
        (row for row in hated if row.rank is not None and row.rank <= hard_max),
        key=lambda row: (row.rank, row.id),
    )
    return hard[: exemplars.MAX_ACTIVE_NEGATIVES]


async def _is_downloaded(run: PosterRun, row: RunCandidate) -> bool:
    if row.sha256 is None:
        return False
    return await asyncio.to_thread((runs.run_dir(run.run_folder) / row.source_file).is_file)


async def _like(
    session: AsyncSession,
    changes: exemplars.Changes,
    *,
    movie: Movie,
    run: PosterRun,
    chosen: RunCandidate,
    weight: float,
    event_id: int,
    now: datetime,
) -> None:
    """Make the candidate the movie's active positive: its own 500 px file from the run's
    folder is kept, and the positive it had is superseded."""
    assert chosen.sha256 is not None
    kept = await asyncio.to_thread(
        exemplars.keep_file, runs.run_dir(run.run_folder) / chosen.source_file, chosen.sha256
    )
    await exemplars.set_positive(
        session,
        changes,
        movie_id=movie.id,
        weight=weight,
        sha256=chosen.sha256,
        file_name=kept,
        staged_name=exemplars.staged_name_for(
            movie.title, movie.year, Path(chosen.source_file).suffix
        ),
        event_id=event_id,
        source_file=chosen.source_file,
        now=now,
        provider=chosen.provider,
        provider_ref=chosen.provider_ref,
    )


async def _record_unranked(
    session: AsyncSession,
    movie: Movie,
    run: PosterRun,
    *,
    action: str,
    idempotency_key: str,
    candidate_id: int | None,
    extra: bool,
) -> Outcome:
    """An answer to an unranked run, whose movie is locked: ``select`` or ``dismiss``. It is
    kept as an event with nothing shown and no profile. The poster a ``select`` names becomes
    the movie's liked training poster; a ``dismiss`` changes no exemplar."""
    if extra or (candidate_id is not None) != (action == ACTION_SELECT):
        raise FeedbackRefusedError(
            "Invalid request", f"a {action} takes no order, and only a select names a poster"
        )
    chosen: RunCandidate | None = None
    if candidate_id is not None:
        chosen = await runs.get_candidate(session, run.id, candidate_id)
        if chosen is None:
            raise UnknownCandidateError(f"Poster not in run {run.id}")
        if not runs.is_shown(chosen):
            raise FeedbackRefusedError("Poster not among those shown")
        if not await _is_downloaded(run, chosen):
            raise FeedbackRefusedError("File not downloaded, so the poster cannot be chosen")
    now = datetime.now(UTC)
    event = PreferenceEvent(
        movie_id=movie.id,
        run_id=run.id,
        action=action,
        chosen_source_file=chosen.source_file if chosen else None,
        chosen_sha256=chosen.sha256 if chosen else None,
        exposed=[],
        context={"selected_candidate": chosen.source_file} if chosen else {},
        idempotency_key=idempotency_key,
        created_at=now,
    )
    session.add(event)
    await session.flush()
    outcome = Outcome(
        event=event,
        deploy_candidate_id=chosen.id if chosen else None,
        revision_before=await exemplars.revision(session),
    )
    if chosen is not None:
        await _like(
            session,
            outcome.changes,
            movie=movie,
            run=run,
            chosen=chosen,
            weight=exemplars.CHOICE_WEIGHT,
            event_id=event.id,
            now=now,
        )
    outcome.revision_after = await exemplars.revision(session)
    logger.info(
        "FEEDBACK | event %d: %s on unranked run %d of movie %d; %d exemplar(s) made, %d ended",
        event.id,
        action,
        run.id,
        movie.id,
        len(outcome.changes.created),
        len(outcome.changes.ended),
    )
    return outcome


async def record(
    session: AsyncSession,
    *,
    run_id: int,
    action: str,
    idempotency_key: str,
    candidate_id: int | None = None,
    order: list[int] | None = None,
    hated: list[int] | None = None,
    shown: list[int] | None = None,
) -> Outcome:
    """Record one act of feedback on a run and apply it to the exemplars.

    Candidates are named by their ``run_candidates`` id. ``shown`` is what the owner was
    shown, in that order; by default every ranked candidate, by rank. A key already used
    returns the event it made and changes nothing.
    """
    check_key(idempotency_key)
    if (existing := await event_by_key(session, idempotency_key)) is not None:
        return await replay(session, existing)
    if action not in FEEDBACK_ACTIONS:
        raise FeedbackRefusedError("Invalid request", f"unknown action {action!r}")
    run = await session.get(PosterRun, run_id)
    if run is None:
        raise UnknownRunError(f"Run {run_id} not found")
    movie = await exemplars.lock_movie(session, run.movie_id)
    assert movie is not None
    if run.masked:
        raise FeedbackRefusedError(
            f"Run {run.id} is a blind run. Answer the latest run of {movie.title}."
        )
    if run.state != RUN_COMPLETED:
        raise FeedbackRefusedError(f"Run {run.id} is not complete, so it cannot be answered")
    latest = await latest_completed_run_id(session, movie.id)
    if latest != run.id:
        raise FeedbackRefusedError(
            f"Run {run.id} is not the latest run of {movie.title}. Answer run {latest}."
        )
    if (action in UNRANKED_ACTIONS) != (run.run_type == RUN_UNRANKED):
        raise FeedbackRefusedError(
            "Answer: Only available for an unranked run"
            if action in UNRANKED_ACTIONS
            else "Answer: Not available for an unranked run"
        )
    if run.run_type == RUN_UNRANKED:
        return await _record_unranked(
            session,
            movie,
            run,
            action=action,
            idempotency_key=idempotency_key,
            candidate_id=candidate_id,
            extra=bool(order or hated or shown),
        )

    candidates = await runs.candidates_of(session, run.id)
    by_id = {row.id: row for row in candidates}
    order_ids, hated_ids, shown_ids = (
        _ids(order),
        _ids(hated),
        _ids(shown),
    )
    named = order_ids + hated_ids + shown_ids + ([candidate_id] if candidate_id is not None else [])
    unknown = [n for n in named if n not in by_id]
    if unknown:
        raise UnknownCandidateError(f"Poster not in run {run.id}")
    pick = next((row for row in candidates if row.is_pick), None)

    chosen: RunCandidate | None = None
    if action == ACTION_OVERRIDE:
        if candidate_id is None:
            raise FeedbackRefusedError("No poster chosen")
        chosen = by_id[candidate_id]
        if pick is not None and chosen.id == pick.id:
            action = ACTION_APPROVAL  # an override that names the pick is an approval
    if action == ACTION_APPROVAL:
        if pick is None:
            raise FeedbackRefusedError(f"Run {run.id} has no top pick to approve")
        chosen = pick
    elif action == ACTION_RANK:
        if not order_ids:
            raise FeedbackRefusedError("Rank at least one poster")
        if set(order_ids) & set(hated_ids):
            raise FeedbackRefusedError("A poster cannot be both ranked and disliked")
        chosen = by_id[order_ids[0]]
    elif action == ACTION_REJECT:
        chosen = None
    if action not in (ACTION_RANK, ACTION_REJECT) and (order_ids or hated_ids):
        raise FeedbackRefusedError(
            "Invalid request", f"an {action} takes no order and no hated candidates"
        )

    # What was shown: as given, else every ranked candidate; what the owner acted on must be
    # among it.
    acted = ([chosen.id] if chosen else []) + order_ids + hated_ids
    if shown_ids:
        missing = [n for n in acted if n not in shown_ids]
        if missing:
            raise FeedbackRefusedError("Poster not among those shown")
        shown_rows = [by_id[n] for n in shown_ids]
    else:
        shown_rows = [row for row in candidates if row.rank is not None]
        shown_rows += [by_id[n] for n in dict.fromkeys(acted) if by_id[n] not in shown_rows]
    if len(shown_rows) > MAX_EXPOSED:
        raise FeedbackRefusedError(
            "Invalid request", f"an event keeps at most {MAX_EXPOSED} shown candidates"
        )
    if action == ACTION_REJECT and not hated_ids:
        hated_ids = [row.id for row in shown_rows if row.sha256 is not None]
    folder = runs.run_dir(run.run_folder)
    for n in ([chosen.id] if chosen else []) + hated_ids:
        if not await _is_downloaded(run, by_id[n]):
            raise FeedbackRefusedError(
                "File not downloaded, so the poster cannot be chosen or disliked"
            )

    archived = await asyncio.to_thread(_archive_rows, folder)
    baseline = baseline_of(archived) if run.scorer_name == "residual" else None
    exposed = [exposed_row(row, archived.get(row.source_file), baseline) for row in shown_rows]
    context: dict[str, Any] = {
        "order": [by_id[n].source_file for n in order_ids],
        "hated": [by_id[n].source_file for n in hated_ids],
        "selected_candidate": chosen.source_file if chosen else None,
    }
    now = datetime.now(UTC)
    event = PreferenceEvent(
        movie_id=movie.id,
        run_id=run.id,
        action=action,
        chosen_source_file=chosen.source_file if chosen else None,
        chosen_sha256=chosen.sha256 if chosen else None,
        pick_source_file=pick.source_file if pick else None,
        profile_sha256=run.profile_sha256,
        scorer_name=run.scorer_name,
        blind=await blind_for(session, run),
        exposed=exposed,
        context=context,
        idempotency_key=idempotency_key,
        created_at=now,
    )
    session.add(event)
    await session.flush()

    outcome = Outcome(event=event, revision_before=await exemplars.revision(session))
    changes = outcome.changes
    if chosen is not None and (
        action != ACTION_APPROVAL or await exemplars.active_positive(session, movie.id) is None
    ):
        await _like(
            session,
            changes,
            movie=movie,
            run=run,
            chosen=chosen,
            weight=exemplars.APPROVAL_WEIGHT
            if action == ACTION_APPROVAL
            else exemplars.CHOICE_WEIGHT,
            event_id=event.id,
            now=now,
        )
    hated_rows = [by_id[n] for n in dict.fromkeys(hated_ids)]
    for row in hated_rows:
        assert row.sha256 is not None
        await exemplars.end_positive_with_image(
            session, changes, movie_id=movie.id, sha256=row.sha256, event_id=event.id, now=now
        )
    for row in hard_negatives(hated_rows):
        assert row.sha256 is not None
        kept = await asyncio.to_thread(exemplars.keep_file, folder / row.source_file, row.sha256)
        await exemplars.add_negative(
            session,
            changes,
            movie_id=movie.id,
            sha256=row.sha256,
            file_name=kept,
            event_id=event.id,
            source_file=row.source_file,
            now=now,
            provider=row.provider,
            provider_ref=row.provider_ref,
        )
    outcome.revision_after = await exemplars.revision(session)
    outcome.deploy_candidate_id = chosen.id if chosen is not None and action in DEPLOYING else None
    logger.info(
        "FEEDBACK | event %d: %s on run %d of movie %d; %d exemplar(s) made, %d ended",
        event.id,
        action,
        run.id,
        movie.id,
        len(changes.created),
        len(changes.ended),
    )
    return outcome


def revoke_key(event_id: int) -> str:
    """The idempotency key of an undo sent without one."""
    return f"revoke:{event_id}"


async def revoke(
    session: AsyncSession, *, event_id: int, idempotency_key: str | None = None
) -> Outcome:
    """Record a ``revoke`` of one earlier event and undo what it did to the exemplars.

    The event must not be a revoke and must not be revoked already. It does not touch the
    library: restoring a deployment is how a poster is put back. The default key is
    ``revoke:<event id>``, so asking twice returns the same revoke.
    """
    key = check_key(idempotency_key or revoke_key(event_id))
    if (existing := await event_by_key(session, key)) is not None:
        return await replay(session, existing)
    target = await session.get(PreferenceEvent, event_id)
    if target is None:
        raise UnknownEventError(f"Answer {event_id} not found")
    await exemplars.lock_movie(session, target.movie_id)
    if target.action == ACTION_REVOKE:
        raise FeedbackRefusedError(f"Answer {event_id} is an undo and cannot be undone")
    earlier = await session.scalar(
        select(PreferenceEvent.id).where(PreferenceEvent.revokes_event_id == event_id)
    )
    if earlier is not None:
        raise FeedbackRefusedError(f"Answer {event_id} is already undone")
    now = datetime.now(UTC)
    revision_before = await exemplars.revision(session)
    changes = exemplars.Changes()
    # A dismiss changed no exemplar, so its undo changes none either.
    newly_ended = (
        []
        if target.action == ACTION_DISMISS
        else await exemplars.revoke_event(session, changes, event_id=target.id, now=now)
    )
    # The event is written once, after the exemplars changed, so its context can say what
    # came back: the table is append-only.
    event = PreferenceEvent(
        movie_id=target.movie_id,
        run_id=target.run_id,
        action=ACTION_REVOKE,
        exposed=[],
        context={"reactivated": [row.id for row in changes.reactivated]},
        revokes_event_id=target.id,
        idempotency_key=key,
        created_at=now,
    )
    session.add(event)
    await session.flush()
    for row in newly_ended:
        row.ended_by_event_id = event.id
    await session.flush()
    outcome = Outcome(event=event, changes=changes, revision_before=revision_before)
    outcome.revision_after = await exemplars.revision(session)
    logger.info(
        "FEEDBACK | event %d revokes event %d; %d exemplar(s) revoked, %d active again",
        event.id,
        target.id,
        len(outcome.changes.ended),
        len(outcome.changes.reactivated),
    )
    return outcome


async def remove(session: AsyncSession, *, exemplar_id: int, idempotency_key: str) -> Outcome:
    """Record a ``remove``: Marquee stops learning from one active exemplar.

    Any active exemplar may go, liked or disliked, from the seed or from an answer, unless
    it is a liked one and the profile would be left with fewer liked posters than a rebuild
    needs (``TASTE_SEEDING_MIN_POSTERS``). Nothing comes back in its place, and nothing in
    the library is touched. A key already used returns the event it made.
    """
    check_key(idempotency_key)
    if (existing := await event_by_key(session, idempotency_key)) is not None:
        return await replay(session, existing)
    row = await session.get(Exemplar, exemplar_id)
    if row is None:
        raise UnknownExemplarError("Training poster not found")
    movie = await exemplars.lock_movie(session, row.movie_id)
    assert movie is not None
    await session.refresh(row)  # another act on the movie may have ended it meanwhile
    if row.state != STATE_ACTIVE:
        raise FeedbackRefusedError(f"The poster of {movie.title} is no longer a training poster")
    if row.polarity == POLARITY_POSITIVE:
        minimum = pipeline_settings.TASTE_SEEDING_MIN_POSTERS
        liked = await active_positive_count(session)
        if liked - 1 < minimum:
            raise FeedbackRefusedError(
                f"At least {minimum} liked training posters are required, and there are {liked}"
            )
    now = datetime.now(UTC)
    revision_before = await exemplars.revision(session)
    event = PreferenceEvent(
        movie_id=movie.id,
        run_id=None,
        action=ACTION_REMOVE,
        exposed=[],
        context={"exemplar_id": row.id, "polarity": row.polarity, "sha256": row.sha256},
        idempotency_key=idempotency_key,
        created_at=now,
    )
    session.add(event)
    await session.flush()
    outcome = Outcome(event=event, revision_before=revision_before)
    exemplars.remove(row, outcome.changes, event_id=event.id, now=now)
    await session.flush()
    outcome.revision_after = await exemplars.revision(session)
    logger.info(
        "FEEDBACK | event %d: remove of %s exemplar %d of movie %d",
        event.id,
        row.polarity,
        row.id,
        movie.id,
    )
    return outcome


async def active_positive_count(session: AsyncSession) -> int:
    """How many liked posters the profile learns from now."""
    count = await session.scalar(
        select(func.count())
        .select_from(Exemplar)
        .where(Exemplar.state == STATE_ACTIVE, Exemplar.polarity == POLARITY_POSITIVE)
    )
    return int(count or 0)


async def replay(session: AsyncSession, event: PreferenceEvent) -> Outcome:
    """The outcome of an event recorded earlier, rebuilt from the records; nothing changes.

    The exemplars it made carry its id; the ones it ended carry its time as their end.
    """
    changes = exemplars.Changes()
    if event.action == ACTION_REVOKE:
        made = list(
            await session.scalars(
                select(Exemplar)
                .where(Exemplar.event_id == event.revokes_event_id)
                .order_by(Exemplar.id)
            )
        )
        changes.ended = [row for row in made if row.ended_at == event.created_at]
        reactivated = event.context.get("reactivated") or []
        if reactivated:
            changes.reactivated = list(
                await session.scalars(
                    select(Exemplar).where(Exemplar.id.in_(reactivated)).order_by(Exemplar.id)
                )
            )
    elif event.action == ACTION_REMOVE:
        removed = await session.get(Exemplar, int(event.context.get("exemplar_id") or 0))
        changes.ended = [removed] if removed is not None else []
    else:
        changes.created = list(
            await session.scalars(
                select(Exemplar).where(Exemplar.event_id == event.id).order_by(Exemplar.id)
            )
        )
        changes.ended = list(
            await session.scalars(
                select(Exemplar)
                .where(
                    Exemplar.movie_id == event.movie_id,
                    Exemplar.ended_at == event.created_at,
                    Exemplar.event_id.is_distinct_from(event.id),
                )
                .order_by(Exemplar.id)
            )
        )
    deploy_candidate_id = None
    if event.action in DEPLOYING and event.run_id is not None and event.chosen_source_file:
        deploy_candidate_id = await session.scalar(
            select(RunCandidate.id).where(
                RunCandidate.run_id == event.run_id,
                RunCandidate.source_file == event.chosen_source_file,
            )
        )
    return Outcome(
        event=event, changes=changes, replayed=True, deploy_candidate_id=deploy_candidate_id
    )


# ── Reading ───────────────────────────────────────────────────────────────


async def events_of_run(session: AsyncSession, run_id: int) -> list[PreferenceEvent]:
    """A run's events, and the revokes of them, oldest first."""
    own = select(PreferenceEvent.id).where(PreferenceEvent.run_id == run_id)
    rows = await session.scalars(
        select(PreferenceEvent)
        .where((PreferenceEvent.run_id == run_id) | PreferenceEvent.revokes_event_id.in_(own))
        .order_by(PreferenceEvent.id)
    )
    return list(rows)


async def revoked_ids(session: AsyncSession) -> dict[int, int]:
    """Revoked event id -> the id of the revoke that revoked it."""
    rows = await session.execute(
        select(PreferenceEvent.revokes_event_id, PreferenceEvent.id).where(
            PreferenceEvent.revokes_event_id.is_not(None)
        )
    )
    return {int(revoked): int(by) for revoked, by in rows}


# ── What the residual reads ───────────────────────────────────────────────


@dataclass(frozen=True)
class ResidualEvent:
    """An event in the shape ``marquee.ml.residual.build_residual_pairs`` reads."""

    id: str
    subject_kind: str
    subject_reference: str
    action: str
    exposed_candidates: list[dict[str, Any]]
    training_context: dict[str, Any]
    revoked_event_id: str | None
    """The revoke that revoked this event, if any: a revoked event gives no pairs."""


def residual_event(event: PreferenceEvent, revoked_by: int | None) -> ResidualEvent:
    return ResidualEvent(
        id=str(event.id),
        subject_kind=event.subject_kind,
        subject_reference=str(event.movie_id),
        action=event.action,
        exposed_candidates=list(event.exposed or []),
        training_context=dict(event.context or {}),
        revoked_event_id=str(revoked_by) if revoked_by is not None else None,
    )


async def residual_events(session: AsyncSession) -> list[ResidualEvent]:
    """Every event that compares posters, oldest first, in the shape the residual reads. A
    remove showed nothing and is never a training row, so it is left out."""
    revoked = await revoked_ids(session)
    events = await session.scalars(
        select(PreferenceEvent)
        .where(PreferenceEvent.action != ACTION_REMOVE, about_taste())
        .order_by(PreferenceEvent.id)
    )
    return [residual_event(event, revoked.get(event.id)) for event in events]
