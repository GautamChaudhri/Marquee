"""Text profiles: list, create, change, delete, and choose the active one. Needs the API key.

A change applies to runs started after it; nothing is rerun. The two built-ins can be made
active but never changed or deleted, and the active profile cannot be deleted.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api.schemas.text_profiles import (
    MovieTextSettingsInfo,
    MovieTextSettingsSaved,
    MovieTextSettingsUpdate,
    ProfileRef,
    Reliability,
    ReviewApplied,
    ReviewTextProfile,
    TextElement,
    TextProfileCreate,
    TextProfileEntry,
    TextProfileList,
    TextProfileUpdate,
    TextRules,
    TextRulesInput,
    TextSettingsRun,
)
from marquee.api.sessions import Session
from marquee.artwork import resort
from marquee.db.models import Movie, PosterRun
from marquee.db.models.run import RUN_UNRANKED
from marquee.jobs.handlers import poster_run
from marquee.jobs.handlers.poster_large import enqueue_large
from marquee.jobs.handlers.poster_run import enqueue_runs, movies_being_run
from marquee.library import text_profiles
from marquee.library.queries import awaiting_review
from marquee.pipeline.text_profiles import TextProfile

router = APIRouter(tags=["text-profiles"])


def _reliability(found: tuple[int, int] | None) -> Reliability | None:
    return Reliability(fit=found[0], sample=found[1]) if found is not None else None


def _entry(stored: text_profiles.StoredProfile) -> TextProfileEntry:
    profile = stored.profile
    return TextProfileEntry(
        id=stored.id,
        key=profile.key,
        name=profile.name,
        builtin=profile.builtin,
        active=stored.active,
        rules=TextRules(**profile.full_rules()),  # type: ignore[arg-type]
        reliability=_reliability(text_profiles.profile_reliability(profile)),
    )


async def _list(session: AsyncSession) -> TextProfileList:
    found = await text_profiles.list_profiles(session)
    counts = await text_profiles.override_counts(session)
    await session.commit()
    entries = [_entry(stored) for stored in found]
    for entry in entries:
        entry.movies = counts.get(entry.id, 0)
    return TextProfileList(
        profiles=entries,
        elements=[
            TextElement(
                key=element,  # type: ignore[arg-type]
                rules=list(rules),  # type: ignore[arg-type]
                reliability=_reliability(text_profiles.reliability_of(element)),
            )
            for element, rules in text_profiles.element_rules()
        ],
    )


def _rules(given: TextRulesInput) -> dict[str, str]:
    return {key: value for key, value in given.model_dump().items() if value is not None}


async def _refused(session: AsyncSession, exc: Exception) -> HTTPException:
    await session.rollback()
    if isinstance(exc, text_profiles.TextProfileNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if isinstance(exc, text_profiles.TextProfileConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


_REFUSALS = (
    text_profiles.TextProfileNotFoundError,
    text_profiles.TextProfileConflictError,
    text_profiles.TextProfileError,
)


@router.get("/text-profiles")
async def get_text_profiles(session: Session) -> TextProfileList:
    """Every profile with its full rules and which one is active, and every element with
    the rules it takes and its measured reliability."""
    return await _list(session)


@router.post("/text-profiles", status_code=status.HTTP_201_CREATED)
async def post_text_profile(body: TextProfileCreate, session: Session) -> TextProfileEntry:
    """A new custom profile, not active. 422 for a bad name or rule; 409 for a name in
    use (case ignored)."""
    try:
        stored = await text_profiles.create(session, body.name, _rules(body.rules))
    except _REFUSALS as exc:
        raise await _refused(session, exc) from exc
    return _entry(stored)


@router.put("/text-profiles/{profile_id}")
async def put_text_profile(
    profile_id: int, body: TextProfileUpdate, session: Session
) -> TextProfileEntry:
    """Rename a custom profile, change its rules, or both. 404 for an unknown id; 409 for a
    built-in or a name in use; 422 for a bad name or rule."""
    try:
        stored = await text_profiles.change(
            session,
            profile_id,
            name=body.name,
            rules=_rules(body.rules) if body.rules is not None else None,
        )
    except _REFUSALS as exc:
        raise await _refused(session, exc) from exc
    return _entry(stored)


@router.delete("/text-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_text_profile(profile_id: int, session: Session) -> Response:
    """Delete a custom profile. 404 for an unknown id; 409 for a built-in or the active
    profile."""
    try:
        await text_profiles.delete(session, profile_id)
    except _REFUSALS as exc:
        raise await _refused(session, exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/text-profiles/{profile_id}/activate")
async def post_text_profile_activate(profile_id: int, session: Session) -> TextProfileList:
    """Make a profile the active one, for runs started after. Answers what ``GET`` answers.
    404 for an unknown id."""
    try:
        await text_profiles.activate(session, profile_id)
    except _REFUSALS as exc:
        raise await _refused(session, exc) from exc
    return await _list(session)


# ── A movie's own text settings ───────────────────────────────────────────


async def _profile_entry(
    session: AsyncSession, profile: TextProfile, counts: dict[int, int]
) -> TextProfileEntry:
    stored = await text_profiles.stored_by_key(session, profile.key)
    if stored is None:  # a policy older than the store (Title only before it existed)
        return TextProfileEntry(
            id=0,
            key=profile.key,
            name=profile.name,
            builtin=profile.builtin,
            active=False,
            rules=TextRules(**profile.full_rules()),  # type: ignore[arg-type]
            reliability=_reliability(text_profiles.profile_reliability(profile)),
        )
    entry = _entry(stored)
    entry.movies = counts.get(stored.id, 0)
    return entry


async def _movie_info(session: AsyncSession, movie_id: int) -> MovieTextSettingsInfo:
    if await session.get(Movie, movie_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Movie not found")
    own = await text_profiles.movie_text(session, movie_id)
    policy = await text_profiles.resolve(session, movie_id)
    counts = await text_profiles.override_counts(session)
    being_run = movie_id in await movies_being_run(session)
    state = await resort.state_of(session, movie_id, policy, being_run=being_run)
    return MovieTextSettingsInfo(
        movie_id=movie_id,
        profile_id=own.profile_id,
        extra_allowed=list(own.extra_allowed),
        effective=await _profile_entry(session, policy.profile, counts),
        active=await _profile_entry(session, await text_profiles.active_profile(session), counts),
        run=TextSettingsRun(
            state=state.state,
            run_id=state.run_id,
            sorted_with=state.sorted_with,
            reason=state.reason,
        ),
    )


async def _resort(session: AsyncSession, run: PosterRun, policy: text_profiles.TextPolicy) -> Any:
    done = await resort.resort_run(session, run, policy, being_run=False)
    large_job = await enqueue_large(session, run.id, run.run_folder, done.newly_ranked)
    if large_job is not None:
        await session.commit()
    return done, large_job


@router.get("/movies/{movie_id}/text-settings")
async def get_movie_text_settings(movie_id: int, session: Session) -> MovieTextSettingsInfo:
    """The movie's override profile (or none) and additional text, the profile its runs use,
    the active profile, and where its run awaiting review stands. 404 for an unknown movie."""
    info = await _movie_info(session, movie_id)
    await session.commit()
    return info


@router.put("/movies/{movie_id}/text-settings")
async def put_movie_text_settings(
    movie_id: int, body: MovieTextSettingsUpdate, session: Session
) -> MovieTextSettingsSaved:
    """Save both settings. When the movie's run awaiting review can be re-sorted it is, at
    once; when it cannot, the save still stands and ``result`` says ``rerun_required``.
    Nothing is run. 404 for an unknown movie; 422 for a bad phrase or an unknown profile."""
    if await session.get(Movie, movie_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Movie not found")
    try:
        await text_profiles.save_movie_text(
            session, movie_id, profile_id=body.profile_id, extra_allowed=body.extra_allowed
        )
    except text_profiles.TextProfileNotFoundError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Text profile not found"
        ) from exc
    except text_profiles.TextProfileError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    policy = await text_profiles.resolve(session, movie_id)
    being_run = movie_id in await movies_being_run(session)
    state = await resort.state_of(session, movie_id, policy, being_run=being_run)
    result: Any = "nothing"
    before = after = large_id = None
    if state.state == "stale":
        run = await resort.review_run(session, movie_id)
        try:
            if run is not None:
                done, large_job = await _resort(session, run, policy)
                result, before, after = "resorted", done.ranked_before, done.ranked_after
                large_id = large_job.id if large_job is not None else None
        except resort.ResortRefusedError:
            await session.rollback()
            result = "rerun_required"
    elif state.state == "rerun_required":
        result = "rerun_required"
    info = await _movie_info(session, movie_id)
    await session.commit()
    return MovieTextSettingsSaved(
        **info.model_dump(),
        result=result,
        ranked_before=before,
        ranked_after=after,
        large_job_id=large_id,
    )


# ── Changing the active profile, for the runs awaiting review ─────────────


async def _following_active(session: AsyncSession) -> list[tuple[int, PosterRun, Any]]:
    """The movies awaiting review that follow the active profile (no override), with their
    run and policy, whose run is not sorted with their policy now. An unranked run is not
    sorted at all, so it is never one of them."""
    being_run = await movies_being_run(session)
    movie_ids = list(
        await session.scalars(
            select(Movie.id)
            .where(awaiting_review(being_run))
            .where(Movie.id.not_in(text_profiles.overriding_movies()))
            .order_by(Movie.sort_title, Movie.id)
        )
    )
    policies = await text_profiles.policies(session, movie_ids)
    found = []
    for movie_id in movie_ids:
        run = await resort.review_run(session, movie_id)
        if run is None or run.run_type == RUN_UNRANKED:
            continue
        if not resort.is_current(run, policies[movie_id]):
            found.append((movie_id, run, policies[movie_id]))
    return found


@router.get("/review/text-profile")
async def get_review_text_profile(session: Session) -> ReviewTextProfile:
    """The active profile, and how many movies awaiting review with no override have a run
    that is not sorted with their policy now."""
    active = await text_profiles.active_stored(session)
    found = await _following_active(session)
    await session.commit()
    return ReviewTextProfile(
        active=ProfileRef(id=active.id, name=active.profile.name), count=len(found)
    )


@router.post("/review/text-profile/apply")
async def post_review_text_profile_apply(session: Session) -> ReviewApplied:
    """Apply the active profile to those movies: each run that can be re-sorted is, at once;
    the rest are queued as one batch of runs. Movies with an override are never touched."""
    resorted = 0
    rerun: list[int] = []
    found = [
        (movie_id, run.id, policy) for movie_id, run, policy in await _following_active(session)
    ]
    if found:
        # Before any run is re-sorted: some may need a new run.
        await poster_run.require_profile_for_runs(session)
    for movie_id, run_id, policy in found:
        # A refused re-sort rolls the session back, which expires every run the session
        # holds: each run is read again before it is used.
        run = await session.get(PosterRun, run_id)
        if run is None:
            continue
        try:
            await _resort(session, run, policy)
            resorted += 1
        except resort.ResortRefusedError:
            await session.rollback()
            rerun.append(movie_id)
    batch_id = None
    if rerun:
        parent, _children = await enqueue_runs(session, rerun, payload={"movies": len(rerun)})
        batch_id = parent.id
    await session.commit()
    return ReviewApplied(resorted=resorted, queued=len(rerun), batch_job_id=batch_id)
