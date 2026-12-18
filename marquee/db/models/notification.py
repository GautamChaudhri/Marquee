"""Notifications: where they go, the outbox of messages, and what the watchers remember.

``notification_targets`` holds at most one destination of each kind; the one kind is a
general webhook (untested with a real receiver; deferred). Its whole address is a secret: ``address`` is encrypted with the key in the data
directory (:mod:`marquee.fs.secrets`); ``hint`` is its last four characters, kept at save
time so showing it never decrypts. ``last_at`` and ``last_outcome`` are the last attempt to
send to it, in plain words, never the answer's body.

``notifications`` is the outbox: one row a message a destination, written in the
transaction that ends a job and sent afterwards by whichever process claims it first.
``key`` makes an event's message unique for its destination, so recording it twice sends
it once. ``data`` keeps what a message is built from, for one that gathers several (the
posters a batch's policy deploys wrote).

``notification_watch`` is what the watchers remember between their passes: a connection's
failed checks in a row, and whether a problem's first message went out.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from marquee.db.base import Base, TimestampMixin

TARGET_WEBHOOK = "webhook"
TARGET_KINDS = (TARGET_WEBHOOK,)

MESSAGE_PENDING = "pending"
MESSAGE_SENT = "sent"
MESSAGE_FAILED = "failed"
MESSAGE_DROPPED = "dropped"
MESSAGE_STATES = (MESSAGE_PENDING, MESSAGE_SENT, MESSAGE_FAILED, MESSAGE_DROPPED)

TONE_PROBLEM = "problem"
TONE_RECOVERED = "recovered"
TONE_INFO = "info"
TONES = (TONE_PROBLEM, TONE_RECOVERED, TONE_INFO)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class NotificationTarget(TimestampMixin, Base):
    __tablename__ = "notification_targets"
    __table_args__ = (
        UniqueConstraint("kind"),
        CheckConstraint(_one_of("kind", TARGET_KINDS), name="kind"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    """The whole address, encrypted: never the plain value."""
    hint: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outcome: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # never the address
        return f"<NotificationTarget id={self.id} kind={self.kind}>"


class Notification(TimestampMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("target_id", "key"),
        CheckConstraint(_one_of("state", MESSAGE_STATES), name="state"),
        CheckConstraint(_one_of("tone", TONES), name="tone"),
        CheckConstraint("attempts >= 0", name="attempts"),
        Index("ix_notifications_due", "next_attempt_at", postgresql_where="state = 'pending'"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    target_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("notification_targets.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    tone: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    state: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text(f"'{MESSAGE_PENDING}'")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:
        return f"<Notification id={self.id} event={self.event} state={self.state}>"


class NotificationWatch(Base):
    __tablename__ = "notification_watch"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
