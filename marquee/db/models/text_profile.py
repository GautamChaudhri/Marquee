"""Text profiles: which text a poster may carry, by name (``marquee.library.text_profiles``).

``key`` is ``title_only`` or ``textless`` for the two built-ins and ``custom-<id>`` for the
rest. ``rules`` maps each element the profile allows to ``required`` or ``optional``; an
element it does not name is not allowed. Exactly one row is active (a partial unique index),
and a name is unique without regard to case.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Identity, Index, Text, func, text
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
