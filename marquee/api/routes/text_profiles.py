"""Text profiles: list, create, change, delete, and choose the active one. Needs the API key.

A change applies to runs started after it; nothing is rerun. The two built-ins can be made
active but never changed or deleted, and the active profile cannot be deleted.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api.schemas.text_profiles import (
    Reliability,
    TextElement,
    TextProfileCreate,
    TextProfileEntry,
    TextProfileList,
    TextProfileUpdate,
    TextRules,
    TextRulesInput,
)
from marquee.api.sessions import Session
from marquee.library import text_profiles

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
    await session.commit()
    return TextProfileList(
        profiles=[_entry(stored) for stored in found],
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
