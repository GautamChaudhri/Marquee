"""Exemplar records: the posters the taste profile is built from, and their kept images.

Every exemplar keeps a copy of its image in the store, ``data/ml/exemplars/<sha256>.<ext>``,
written under a temporary name, renamed, then read back and checked, the way a poster backup
is. A profile is rebuilt from those copies alone, so it never depends on a run folder or a
media folder still holding the file.

The rules (decisions 3 and 8 of the M5b brief, 7 and 8 of the M6a brief):

- a movie has at most one active positive; a new one supersedes it and names it as the
  exemplar it replaced;
- a movie has at most :data:`MAX_ACTIVE_NEGATIVES` active negatives; one more ends the
  oldest, never one the same event made;
- every exemplar an act of feedback ends records that event (``ended_by_event_id``);
- revoking an event revokes the exemplars it created. Then a superseded exemplar of the
  movie whose ending event is revoked is eligible again: the newest eligible positive
  becomes active if the movie has none, and eligible negatives become active, newest
  first, up to the limit;
- the owner may stop learning from any active exemplar: a ``remove`` event ends it as
  ``removed`` and brings nothing back. Revoking that event makes it eligible again, by the
  same rule as a superseded one.

:func:`revision` is a hash of the active set: what a profile built now would be built from.
Nothing here commits; the caller owns the transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import Exemplar, Movie, PreferenceEvent
from marquee.db.models.taste import (
    POLARITY_NEGATIVE,
    POLARITY_POSITIVE,
    SOURCE_FEEDBACK,
    STATE_ACTIVE,
    STATE_REMOVED,
    STATE_REVOKED,
    STATE_SUPERSEDED,
)
from marquee.logging import PlainMessageError

logger = logging.getLogger(__name__)

MAX_ACTIVE_NEGATIVES = 8
APPROVAL_WEIGHT = 0.75
CHOICE_WEIGHT = 1.0
NEGATIVE_WEIGHT = 1.0
KEPT_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_KEPT = re.compile(r"[0-9a-f]{64}\.(png|jpg|jpeg|webp)")


class ExemplarError(PlainMessageError):
    """An exemplar's image is missing, cannot be kept, or is not the bytes its record names."""


# ── The kept images ───────────────────────────────────────────────────────


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def kept_name(sha256: str, suffix: str) -> str:
    """The kept image's name: its hash and its original suffix."""
    name = f"{sha256}{suffix.lower()}"
    if not _KEPT.fullmatch(name):
        raise ExemplarError(f"Training poster file not usable ({name})")
    return name


def kept_path(file_name: str, store: Path | None = None) -> Path:
    if not _KEPT.fullmatch(file_name):
        raise ExemplarError(f"Training poster file not usable ({file_name})")
    return (store or settings.exemplars_dir) / file_name


def read_kept(file_name: str, sha256: str, store: Path | None = None) -> bytes:
    """The kept image's bytes, proven to be the ones whose hash is ``sha256``. Blocking.

    Checked by hash, never by decoding: the engine makes Pillow accept a cut-off image.
    """
    path = kept_path(file_name, store)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise ExemplarError(f"Training poster file not usable ({file_name})")
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise ExemplarError(f"Training poster file missing ({file_name})") from exc
    actual = sha256_of(data)
    if actual != sha256 or not file_name.startswith(sha256):
        raise ExemplarError(
            f"Training poster file changed since it was recorded ({file_name})", f"hash {actual}"
        )
    return data


def keep(data: bytes, suffix: str, store: Path | None = None) -> str:
    """Keep ``data`` in the store and return its name. Blocking.

    Written under a temporary name, synced, renamed, then read back and checked. A file
    already there with the right hash is kept; one with the wrong hash is an error.
    """
    base = store or settings.exemplars_dir
    digest = sha256_of(data)
    name = kept_name(digest, suffix)
    target = base / name
    if target.exists() or target.is_symlink():
        read_kept(name, digest, base)
        return name
    base.mkdir(parents=True, exist_ok=True)
    temporary = base / f".{name}.part"
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    read_kept(name, digest, base)
    return name


def keep_file(path: Path, expected_sha256: str, store: Path | None = None) -> str:
    """Keep a copy of ``path``, which must hold the bytes whose hash is ``expected_sha256``."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise ExemplarError(f"Training poster file not usable ({path.name})")
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise ExemplarError(f"Training poster file missing ({path.name})") from exc
    if sha256_of(data) != expected_sha256:
        raise ExemplarError(f"Training poster file changed since it was recorded ({path.name})")
    return keep(data, path.suffix, store)


def staged_name_for(title: str, year: int | None, suffix: str) -> str:
    """The name the trainer sees for a feedback positive: ``<title> (<year>)<suffix>``.

    The trainer reads the title for OCR from it, so it is the title from the movies table,
    with ``/`` (which no file name may hold) replaced by a space.
    """
    name = " ".join(title.replace("/", " ").split()) or "Untitled"
    if year:
        name = f"{name} ({year})"
    return f"{name}{suffix.lower()}"


# ── The rules ─────────────────────────────────────────────────────────────


@dataclass
class Changes:
    """What one act of feedback did to the exemplars."""

    created: list[Exemplar] = field(default_factory=list)
    ended: list[Exemplar] = field(default_factory=list)
    reactivated: list[Exemplar] = field(default_factory=list)


async def lock_movie(session: AsyncSession, movie_id: int) -> Movie | None:
    """Lock the movie's row, so two acts of feedback on one movie happen one after the other."""
    return await session.scalar(select(Movie).where(Movie.id == movie_id).with_for_update())


async def active_positive(session: AsyncSession, movie_id: int) -> Exemplar | None:
    return await session.scalar(
        select(Exemplar).where(
            Exemplar.movie_id == movie_id,
            Exemplar.polarity == POLARITY_POSITIVE,
            Exemplar.state == STATE_ACTIVE,
        )
    )


async def active_negatives(session: AsyncSession, movie_id: int) -> list[Exemplar]:
    """The movie's active negatives, oldest first."""
    rows = await session.scalars(
        select(Exemplar)
        .where(
            Exemplar.movie_id == movie_id,
            Exemplar.polarity == POLARITY_NEGATIVE,
            Exemplar.state == STATE_ACTIVE,
        )
        .order_by(Exemplar.created_at, Exemplar.id)
    )
    return list(rows)


def _end(row: Exemplar, state: str, now: datetime, event_id: int | None) -> None:
    row.state = state
    row.ended_at = now
    row.ended_by_event_id = event_id


def _bring_back(row: Exemplar, changes: Changes) -> None:
    row.state = STATE_ACTIVE
    row.ended_at = None
    row.ended_by_event_id = None
    changes.reactivated.append(row)


async def set_positive(
    session: AsyncSession,
    changes: Changes,
    *,
    movie_id: int,
    weight: float,
    sha256: str,
    file_name: str,
    staged_name: str,
    event_id: int,
    source_file: str,
    now: datetime,
    provider: str = "tmdb",
    provider_ref: str | None = None,
) -> Exemplar:
    """The owner's newest choice becomes the movie's active positive; the one before it, if
    any, is superseded and named as the one it replaced."""
    old = await active_positive(session, movie_id)
    if old is not None:
        _end(old, STATE_SUPERSEDED, now, event_id)
        changes.ended.append(old)
        await session.flush()
    row = Exemplar(
        movie_id=movie_id,
        polarity=POLARITY_POSITIVE,
        weight=weight,
        source=SOURCE_FEEDBACK,
        event_id=event_id,
        state=STATE_ACTIVE,
        sha256=sha256,
        file_name=file_name,
        staged_name=staged_name,
        source_file=source_file,
        provider=provider,
        provider_ref=provider_ref,
        replaced_exemplar_id=old.id if old is not None else None,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    changes.created.append(row)
    return row


async def add_negative(
    session: AsyncSession,
    changes: Changes,
    *,
    movie_id: int,
    sha256: str,
    file_name: str,
    event_id: int,
    source_file: str,
    now: datetime,
    provider: str = "tmdb",
    provider_ref: str | None = None,
) -> Exemplar | None:
    """A disliked candidate becomes an active negative of the movie, unless that image
    already is one. Past :data:`MAX_ACTIVE_NEGATIVES`, the oldest ends, but never one this
    same event made: when only those are left, nothing is made (the caller asks for at most
    that many per event)."""
    negatives = await active_negatives(session, movie_id)
    if any(row.sha256 == sha256 for row in negatives):
        return None
    excess = max(0, len(negatives) + 1 - MAX_ACTIVE_NEGATIVES)
    older = [other for other in negatives if other.event_id != event_id]
    if excess > len(older):
        return None  # the event already made as many as a movie may hold
    row = Exemplar(
        movie_id=movie_id,
        polarity=POLARITY_NEGATIVE,
        weight=NEGATIVE_WEIGHT,
        source=SOURCE_FEEDBACK,
        event_id=event_id,
        state=STATE_ACTIVE,
        sha256=sha256,
        file_name=file_name,
        source_file=source_file,
        provider=provider,
        provider_ref=provider_ref,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    changes.created.append(row)
    for oldest in older[:excess]:
        _end(oldest, STATE_SUPERSEDED, now, event_id)
        changes.ended.append(oldest)
    return row


async def end_positive_with_image(
    session: AsyncSession,
    changes: Changes,
    *,
    movie_id: int,
    sha256: str,
    event_id: int,
    now: datetime,
) -> Exemplar | None:
    """A hated candidate whose bytes are the movie's active positive ends that positive."""
    row = await active_positive(session, movie_id)
    if row is None or row.sha256 != sha256:
        return None
    _end(row, STATE_SUPERSEDED, now, event_id)
    changes.ended.append(row)
    await session.flush()
    return row


def remove(row: Exemplar, changes: Changes, *, event_id: int, now: datetime) -> None:
    """End an active exemplar because the owner asked Marquee to stop learning from it.

    Nothing comes back in its place: a movie whose liked poster is removed has none."""
    if row.state != STATE_ACTIVE:
        raise ValueError(f"exemplar {row.id} is {row.state}, not active")
    _end(row, STATE_REMOVED, now, event_id)
    changes.ended.append(row)


async def revoke_event(
    session: AsyncSession, changes: Changes, *, event_id: int, now: datetime
) -> list[Exemplar]:
    """Revoke the exemplars an event created, then bring back what revoked events ended.

    Returns the exemplars this revoke ended (the ones that were still active), for the
    caller to name the revoke as what ended them once it is recorded. ``event_id`` counts as
    revoked here even before its revoke is recorded.
    """
    event = await session.get(PreferenceEvent, event_id)
    if event is None:
        return []
    rows = list(
        await session.scalars(
            select(Exemplar).where(Exemplar.event_id == event_id).order_by(Exemplar.id)
        )
    )
    newly_ended: list[Exemplar] = []
    for row in rows:
        if row.state == STATE_REVOKED:
            continue
        if row.state == STATE_ACTIVE:
            newly_ended.append(row)
        row.state = STATE_REVOKED
        row.ended_at = row.ended_at or now
        changes.ended.append(row)
    await session.flush()
    await _bring_back_eligible(session, changes, movie_id=event.movie_id, revoked_id=event_id)
    return newly_ended


async def _bring_back_eligible(
    session: AsyncSession, changes: Changes, *, movie_id: int, revoked_id: int
) -> None:
    """A superseded or removed exemplar of the movie whose ending event is revoked is
    eligible again:
    the newest eligible positive becomes active if the movie has none, and eligible
    negatives become active, newest first, up to :data:`MAX_ACTIVE_NEGATIVES`."""
    revoked = select(PreferenceEvent.revokes_event_id).where(
        PreferenceEvent.revokes_event_id.is_not(None)
    )
    eligible = list(
        await session.scalars(
            select(Exemplar)
            .where(
                Exemplar.movie_id == movie_id,
                Exemplar.state.in_((STATE_SUPERSEDED, STATE_REMOVED)),
                or_(
                    Exemplar.ended_by_event_id == revoked_id,
                    Exemplar.ended_by_event_id.in_(revoked),
                ),
            )
            .order_by(Exemplar.created_at.desc(), Exemplar.id.desc())
            .with_for_update()
        )
    )
    if not eligible:
        return
    if await active_positive(session, movie_id) is None:
        positive = next((row for row in eligible if row.polarity == POLARITY_POSITIVE), None)
        if positive is not None:
            _bring_back(positive, changes)
    negatives = await active_negatives(session, movie_id)
    held = {row.sha256 for row in negatives}
    room = MAX_ACTIVE_NEGATIVES - len(negatives)
    for row in eligible:
        if room <= 0:
            break
        if row.polarity != POLARITY_NEGATIVE or row.sha256 in held:
            continue
        _bring_back(row, changes)
        held.add(row.sha256)
        room -= 1
    await session.flush()


# ── The active set ────────────────────────────────────────────────────────


async def active(session: AsyncSession) -> list[Exemplar]:
    """Every active exemplar, positives first, then by id."""
    rows = await session.scalars(
        select(Exemplar)
        .where(Exemplar.state == STATE_ACTIVE)
        .order_by(Exemplar.polarity.desc(), Exemplar.id)
    )
    return list(rows)


def revision_of(rows: Iterable[Exemplar]) -> str:
    """SHA-256 over the active set: polarity, image hash, weight to six places, and staged
    name, sorted. Two sets that would build the same profile have the same revision."""
    items = sorted(
        (row.polarity, row.sha256, f"{row.weight:.6f}", row.staged_name or "")
        for row in rows
        if row.state == STATE_ACTIVE
    )
    payload = json.dumps(items, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(payload).hexdigest()


async def revision(session: AsyncSession) -> str:
    return revision_of(await active(session))
