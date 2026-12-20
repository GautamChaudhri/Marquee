"""Text profiles: which text a poster may carry, by name (``marquee.library.text_profiles``).

``key`` is ``title_only`` or ``textless`` for the two built-ins and ``custom-<id>`` for the
rest. ``rules`` maps each element the profile allows to ``required`` or ``optional``; an
element it does not name is not allowed. Exactly one row is active (a partial unique index),
and a name is unique without regard to case.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from marquee.db.base import Base, TimestampMixin

NAME_MAX = 64


class TextProfileRow(TimestampMixin, Base):
    """One text profile: its key, name, whether it is built in, its rules, and whether it
    is the active one."""

    __tablename__ = "text_profiles"
    __table_args__ = (
        CheckConstraint(
            f"char_length(name) BETWEEN 1 AND {NAME_MAX} AND name = btrim(name)", name="name"
        ),
        CheckConstraint("jsonb_typeof(rules) = 'object'", name="rules"),
        Index("ix_text_profiles_name", func.lower(text("name")), unique=True),
        Index(
            "ix_text_profiles_active", "is_active", unique=True, postgresql_where=text("is_active")
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    rules: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class MovieTextSettings(Base):
    """A movie's own text settings: the profile that overrides the active one for it (none:
    it follows the active profile) and its additional allowed text. One row a movie at most,
    and never a row with neither (``marquee.library.text_profiles``)."""

    __tablename__ = "movie_text_settings"
    __table_args__ = (
        CheckConstraint("jsonb_typeof(extra_allowed) = 'array'", name="extra_allowed"),
    )

    movie_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True
    )
    profile_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("text_profiles.id", ondelete="SET NULL"), index=True
    )
    extra_allowed: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
