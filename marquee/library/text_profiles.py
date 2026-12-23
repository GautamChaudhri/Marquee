"""Text profiles: the store, and the resolver that says which text a run's poster may carry.

A profile is a name and one rule per element (``marquee.pipeline.text_profiles``). Two are
built in and never change: Title only (active on a new installation) and Textless. The rest
are the owner's, made on the Review page or the Engine tab. Exactly one is active.

A movie may have text settings of its own (``movie_text_settings``): a profile that
overrides the active one for it, and additional allowed text, phrases allowed on its posters
under any profile and never required. :func:`resolve` is the one place that decides a
movie's policy: its override profile if it has one, else the active profile, plus its
additional text. Every run goes through it.

How a policy reaches a run: the job payload's ``engine.text`` is :func:`policy_payload`'s
``{"profile": {key, name, builtin, rules}, "extra_allowed": []}``. Queued jobs and every
evaluation's ``engine`` column may hold the older shape, ``{"mode": ..., "allowed": [...]}``;
:func:`policy_from_payload` reads both, and :func:`comparable` compares two policies by what
they do, never by a name or an id.

Writes take the settings' advisory lock (``app_settings.SAVE_LOCK``), as an engine save
does, so two activations cannot race to leave two active rows or none.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models.text_profile import NAME_MAX, MovieTextSettings, TextProfileRow
from marquee.library.app_settings import SAVE_LOCK
from marquee.pipeline.text_profiles import (
    BUILTINS,
    ELEMENT_RULES,
    ELEMENTS,
    OPTIONAL,
    REQUIRED,
    TEXTLESS,
    TITLE_ONLY,
    TITLE_ONLY_PROFILE,
    TextProfile,
    TextProfileError,
    checked_rules,
)

logger = logging.getLogger(__name__)

CUSTOM_PREFIX = "custom-"

RELIABILITY: dict[str, tuple[int, int]] = {
    "tagline": (9, 25),
    "billing": (12, 25),
    "director": (21, 25),
    "studio": (24, 25),
}
"""How often a poster accepted under a rule that lets one element in held only the allowed
text: posters a custom profile accepted and Title only rejected, judged by eye, on the same
bytes (session phase 3, a bar of 90%). Studio marks 24 of 25 fit; taglines 9 of 25, director
credits 21 of 25, and cast and credits 12 of 25 missed it (the reader labels release dates,
festival laurels, format marks, and names as those elements). Rating marks yielded none in
155 movies, and format marks and other text were never measured, so they have no figure."""

PROFILE_RELIABILITY: dict[str, tuple[int, int]] = {TEXTLESS: (31, 36)}
"""Textless's own proof (eight titles chosen for their textless posters): 31 of the 36
accepted posters looked at had no text, 86%; the reader does not read some stylised titles
(letter-spaced, a reversed letter) as text, so those posters pass as textless."""

OLD_CATEGORIES: tuple[str, ...] = ("tagline", "billing", "director", "studio", "rating")
"""The categories the older ``custom`` text mode could allow besides the title."""


class TextProfileNotFoundError(LookupError):
    """No profile has that id."""


class TextProfileConflictError(RuntimeError):
    """A change the store refuses as it stands: a name in use, a change to or a delete of a
    built-in, or a delete of the active profile."""


@dataclass(frozen=True)
class TextPolicy:
    """The text a movie's poster may carry: its profile, and the text allowed for that movie
    beyond the profile (always empty today)."""

    profile: TextProfile
    extra_allowed: tuple[str, ...] = field(default_factory=tuple)


DEFAULT_POLICY = TextPolicy(TITLE_ONLY_PROFILE)


@dataclass(frozen=True)
class StoredProfile:
    """A profile as the store keeps it."""

    id: int
    profile: TextProfile
    active: bool


# ── Names and rules ───────────────────────────────────────────────────────


def checked_name(name: Any) -> str:
    """``name`` trimmed, if it is a name; otherwise :class:`TextProfileError`."""
    if not isinstance(name, str):
        raise TextProfileError("Name: Required")
    trimmed = name.strip()
    if not trimmed:
        raise TextProfileError("Name: Required")
    if len(trimmed) > NAME_MAX:
        raise TextProfileError(f"Name: {NAME_MAX} characters maximum")
    return trimmed


def _profile(row: TextProfileRow) -> TextProfile:
    builtin = BUILTINS.get(row.key) if row.builtin else None
    if builtin is not None:
        # A built-in's rules are the code's, whatever the row says.
        return TextProfile(row.key, row.name, True, dict(builtin.rules))
    try:
        rules = checked_rules(row.rules or {})
    except TextProfileError as exc:
        logger.warning("TEXT | profile %s has rules this code refuses: %s", row.key, exc)
        rules = {}
    return TextProfile(row.key, row.name, False, rules)


def _stored(row: TextProfileRow) -> StoredProfile:
    return StoredProfile(id=row.id, profile=_profile(row), active=row.is_active)


# ── Reading ───────────────────────────────────────────────────────────────


async def list_profiles(session: AsyncSession) -> list[StoredProfile]:
    """Every profile: the built-ins first (Title only, then Textless), then the custom ones
    by name."""
    rows = (await session.execute(select(TextProfileRow))).scalars().all()
    order = {key: index for index, key in enumerate(BUILTINS)}
    rows = sorted(
        rows,
        key=lambda row: (
            0 if row.builtin else 1,
            order.get(row.key, len(order)),
            row.name.casefold(),
            row.id,
        ),
    )
    return [_stored(row) for row in rows]


async def _row(session: AsyncSession, profile_id: int) -> TextProfileRow:
    row = await session.get(TextProfileRow, profile_id)
    if row is None:
        raise TextProfileNotFoundError("Text profile not found")
    return row


async def get(session: AsyncSession, profile_id: int) -> StoredProfile:
    return _stored(await _row(session, profile_id))


async def stored_by_key(session: AsyncSession, key: str) -> StoredProfile | None:
    row = (
        await session.execute(select(TextProfileRow).where(TextProfileRow.key == key))
    ).scalar_one_or_none()
    return _stored(row) if row is not None else None


async def active_stored(session: AsyncSession) -> StoredProfile:
    """The active profile as stored."""
    row = (
        await session.execute(select(TextProfileRow).where(TextProfileRow.is_active))
    ).scalar_one_or_none()
    if row is None:
        raise TextProfileNotFoundError("No text profile in use")
    return _stored(row)


async def active_profile(session: AsyncSession) -> TextProfile:
    return await _active(session)


def overriding_movies() -> Any:
    """A select of the ids of the movies that override the active profile."""
    return select(MovieTextSettings.movie_id).where(MovieTextSettings.profile_id.is_not(None))


async def _active(session: AsyncSession) -> TextProfile:
    row = (
        await session.execute(select(TextProfileRow).where(TextProfileRow.is_active))
    ).scalar_one_or_none()
    return _profile(row) if row is not None else TITLE_ONLY_PROFILE


async def resolve(session: AsyncSession, movie_id: int | None = None) -> TextPolicy:
    """The text policy for a run of ``movie_id``: the movie's override profile if it has
    one, else the active profile, plus the movie's additional allowed text. ``None`` (a
    rebuild, which runs for no one movie) is the active profile alone. With no active row (a
    database not yet migrated cannot get here), Title only."""
    if movie_id is None:
        return TextPolicy(await _active(session))
    return (await policies(session, [movie_id]))[movie_id]


async def policies(session: AsyncSession, movie_ids: Sequence[int]) -> dict[int, TextPolicy]:
    """:func:`resolve` for many movies at once (a blind evaluation's, the Review page's)."""
    active = await _active(session)
    if not movie_ids:
        return {}
    rows = (
        await session.execute(
            select(MovieTextSettings, TextProfileRow)
            .outerjoin(TextProfileRow, TextProfileRow.id == MovieTextSettings.profile_id)
            .where(MovieTextSettings.movie_id.in_(list(movie_ids)))
        )
    ).all()
    own = {
        settings_row.movie_id: TextPolicy(
            _profile(profile_row) if profile_row is not None else active,
            tuple(settings_row.extra_allowed or ()),
        )
        for settings_row, profile_row in rows
    }
    return {movie_id: own.get(movie_id, TextPolicy(active)) for movie_id in movie_ids}


# ── A movie's own settings ────────────────────────────────────────────────

PHRASES_MAX = 10
PHRASE_MAX = 80


def checked_phrases(value: Any) -> list[str]:
    """Additional allowed text as kept: each phrase trimmed, 1 to 80 characters, at most 10,
    none twice (case ignored). Raises :class:`TextProfileError` otherwise."""
    if not isinstance(value, list | tuple):
        raise TextProfileError("Additional allowed text: Required")
    kept: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise TextProfileError("Additional allowed text: Required")
        phrase = item.strip()
        if not phrase:
            raise TextProfileError("Additional allowed text: Required")
        if len(phrase) > PHRASE_MAX:
            raise TextProfileError(
                f"Additional allowed text: {PHRASE_MAX} characters maximum per phrase"
            )
        if phrase.casefold() in seen:
            raise TextProfileError("Additional allowed text: Already listed")
        seen.add(phrase.casefold())
        kept.append(phrase)
    if len(kept) > PHRASES_MAX:
        raise TextProfileError(f"Additional allowed text: {PHRASES_MAX} phrases maximum")
    return kept


@dataclass(frozen=True)
class MovieText:
    """A movie's own text settings: its override profile's id (None: it follows the active
    profile) and its additional allowed text."""

    profile_id: int | None
    extra_allowed: tuple[str, ...]

    @property
    def own(self) -> bool:
        return self.profile_id is not None or bool(self.extra_allowed)


async def movie_text(session: AsyncSession, movie_id: int) -> MovieText:
    row = await session.get(MovieTextSettings, movie_id)
    if row is None:
        return MovieText(None, ())
    return MovieText(row.profile_id, tuple(row.extra_allowed or ()))


async def save_movie_text(
    session: AsyncSession, movie_id: int, *, profile_id: int | None, extra_allowed: Any
) -> MovieText:
    """Store a movie's override profile (None: follow the active one) and its additional
    text, both at once. With neither, the row is deleted. It commits."""
    phrases = checked_phrases(extra_allowed)
    if profile_id is not None:
        await _row(session, profile_id)
    if profile_id is None and not phrases:
        await session.execute(
            sql_delete(MovieTextSettings).where(MovieTextSettings.movie_id == movie_id)
        )
    else:
        await session.execute(
            insert(MovieTextSettings)
            .values(movie_id=movie_id, profile_id=profile_id, extra_allowed=phrases)
            .on_conflict_do_update(
                index_elements=[MovieTextSettings.movie_id],
                set_={"profile_id": profile_id, "extra_allowed": phrases, "updated_at": func.now()},
            )
        )
    await session.commit()
    logger.info("TEXT | movie %d text settings saved", movie_id)
    return MovieText(profile_id, tuple(phrases))


async def override_counts(session: AsyncSession) -> dict[int, int]:
    """How many movies override with each profile, by the profile's id."""
    rows = await session.execute(
        select(MovieTextSettings.profile_id, func.count())
        .where(MovieTextSettings.profile_id.is_not(None))
        .group_by(MovieTextSettings.profile_id)
    )
    return {int(profile_id): int(count) for profile_id, count in rows}


def has_own_text() -> Any:
    """A condition on ``movies.id``: the movie has text settings of its own."""
    from marquee.db.models import Movie

    return Movie.id.in_(select(MovieTextSettings.movie_id))


# ── Writing ───────────────────────────────────────────────────────────────


async def _lock(session: AsyncSession) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(SAVE_LOCK)))


async def _name_in_use(session: AsyncSession, name: str, *, besides: int | None = None) -> bool:
    query = select(TextProfileRow.id).where(func.lower(TextProfileRow.name) == name.lower())
    if besides is not None:
        query = query.where(TextProfileRow.id != besides)
    return (await session.execute(query.limit(1))).first() is not None


async def _commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        # Two saves of one name at once: the index refuses the second.
        await session.rollback()
        raise TextProfileConflictError("Name: Already in use") from exc


async def create(session: AsyncSession, name: Any, rules: Mapping[str, Any]) -> StoredProfile:
    """A new custom profile, not active. It commits."""
    checked = checked_name(name)
    kept = checked_rules(rules)
    await _lock(session)
    if await _name_in_use(session, checked):
        raise TextProfileConflictError("Name: Already in use")
    new_id = (
        await session.execute(
            select(func.nextval(func.pg_get_serial_sequence("text_profiles", "id")))
        )
    ).scalar_one()
    row = TextProfileRow(
        id=new_id, key=f"{CUSTOM_PREFIX}{new_id}", name=checked, builtin=False, rules=kept
    )
    session.add(row)
    await _commit(session)
    logger.info("TEXT | created profile %s", row.key)
    return _stored(row)


async def change(
    session: AsyncSession,
    profile_id: int,
    *,
    name: Any = None,
    rules: Mapping[str, Any] | None = None,
) -> StoredProfile:
    """Rename a custom profile, change its rules, or both. It commits."""
    checked = checked_name(name) if name is not None else None
    kept = checked_rules(rules) if rules is not None else None
    await _lock(session)
    row = await _row(session, profile_id)
    if row.builtin:
        raise TextProfileConflictError("Built-in text profiles cannot be changed")
    if checked is not None and await _name_in_use(session, checked, besides=row.id):
        raise TextProfileConflictError("Name: Already in use")
    if checked is not None:
        row.name = checked
    if kept is not None:
        row.rules = kept
    await _commit(session)
    logger.info("TEXT | changed profile %s", row.key)
    return _stored(row)


async def delete(session: AsyncSession, profile_id: int) -> None:
    """Delete a custom profile that is not the active one. It commits."""
    await _lock(session)
    row = await _row(session, profile_id)
    if row.builtin:
        raise TextProfileConflictError("Built-in text profiles cannot be deleted")
    if row.is_active:
        raise TextProfileConflictError("The text profile in use cannot be deleted")
    key = row.key
    await session.delete(row)
    await session.flush()
    # Movies that overrode with it follow the active profile again; a row left with no
    # profile and no text is not kept.
    await session.execute(
        sql_delete(MovieTextSettings).where(
            MovieTextSettings.profile_id.is_(None),
            func.jsonb_array_length(MovieTextSettings.extra_allowed) == 0,
        )
    )
    await session.commit()
    logger.info("TEXT | deleted profile %s", key)


async def activate(session: AsyncSession, profile_id: int) -> StoredProfile:
    """Make a profile the active one; it applies to runs started after. It commits."""
    await _lock(session)
    row = await _row(session, profile_id)
    if not row.is_active:
        await session.execute(
            update(TextProfileRow)
            .where(TextProfileRow.is_active, TextProfileRow.id != row.id)
            .values(is_active=False)
        )
        # The old active row goes first: the index allows one active row at a time.
        await session.flush()
        row.is_active = True
    await session.commit()
    logger.info("TEXT | active profile %s", row.key)
    return _stored(row)


# ── The policy in a job payload ───────────────────────────────────────────


def policy_payload(policy: TextPolicy) -> dict[str, Any]:
    """The job payload's ``engine.text`` for ``policy``."""
    profile = policy.profile
    return {
        "profile": {
            "key": profile.key,
            "name": profile.name,
            "builtin": profile.builtin,
            "rules": profile.full_rules(),
        },
        "extra_allowed": list(policy.extra_allowed),
    }


def _old_policy(mode: Any, allowed: Any) -> TextPolicy:
    """The policy an older ``{"mode", "allowed"}`` text value meant: no mode or
    ``title_only`` is Title only, ``textless`` is Textless, and ``custom`` is the title
    required with each allowed category optional."""
    if mode in (None, TITLE_ONLY):
        return DEFAULT_POLICY
    if mode == TEXTLESS:
        return TextPolicy(BUILTINS[TEXTLESS])
    if mode != "custom":
        raise TextProfileError(f"text mode {mode!r} is unknown")
    if not isinstance(allowed, list) or any(item not in OLD_CATEGORIES for item in allowed):
        raise TextProfileError("the allowed text categories are malformed")
    labels = ", ".join(["title", *allowed])
    rules = {"title": REQUIRED, **dict.fromkeys(allowed, OPTIONAL)}
    # The run's archive keeps the name, so the Review page says what this run allowed.
    return TextPolicy(TextProfile("custom", f"Custom ({labels})", False, checked_rules(rules)))


def policy_from_payload(text: Mapping[str, Any] | None) -> TextPolicy:
    """The policy a job payload's or an evaluation's ``engine.text`` holds, in either shape.
    Raises :class:`TextProfileError` for a value that is neither."""
    if text is None:
        return DEFAULT_POLICY
    if not isinstance(text, Mapping):
        raise TextProfileError("the text policy is malformed")
    if "profile" not in text:
        return _old_policy(text.get("mode"), text.get("allowed") or [])
    profile = text.get("profile")
    extra = text.get("extra_allowed") or []
    if not isinstance(profile, Mapping) or not isinstance(extra, list):
        raise TextProfileError("the text policy is malformed")
    key, name, builtin = profile.get("key"), profile.get("name"), profile.get("builtin")
    if not isinstance(key, str) or not isinstance(name, str) or not isinstance(builtin, bool):
        raise TextProfileError("the text profile is malformed")
    if not all(isinstance(item, str) for item in extra):
        raise TextProfileError("the additional allowed text is malformed")
    if builtin:
        if key not in BUILTINS:
            raise TextProfileError(f"built-in text profile {key!r} is unknown")
        return TextPolicy(TextProfile(key, name, True, dict(BUILTINS[key].rules)), tuple(extra))
    return TextPolicy(
        TextProfile(key, name, False, checked_rules(profile.get("rules") or {})), tuple(extra)
    )


def comparable(text: Mapping[str, Any] | None) -> tuple[Any, ...]:
    """A text value in a form two of them compare by: what the policy does. A built-in by
    its key, a custom profile by its rules, and the additional allowed text; never a name
    or an id. A value this code cannot read compares as itself, so it never equals one it
    can."""
    try:
        policy = policy_from_payload(text)
    except TextProfileError:
        return ("unreadable", repr(text))
    profile = policy.profile
    identity: tuple[Any, ...] = (
        ("builtin", profile.key)
        if profile.builtin
        else ("custom", tuple(sorted(checked_rules(profile.rules).items())))
    )
    return identity, tuple(sorted(policy.extra_allowed))


# ── What the page shows ───────────────────────────────────────────────────


def element_rules() -> list[tuple[str, Sequence[str]]]:
    """Each element and the rules it takes, in element order."""
    return [(element, ELEMENT_RULES[element]) for element in ELEMENTS]


def reliability_of(element: str) -> tuple[int, int] | None:
    return RELIABILITY.get(element)


def profile_reliability(profile: TextProfile) -> tuple[int, int] | None:
    return PROFILE_RELIABILITY.get(profile.key) if profile.builtin else None
