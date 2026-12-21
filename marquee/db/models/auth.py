"""The administrator account, the API key, and the sessions signed in with them.

``accounts`` holds at most one row: the administrator's username and the scrypt hash of the
password (:mod:`marquee.library.account`), never the password. The browser signs in with
them; the API key is for scripts.

``api_keys`` holds one row: the key every ``/api`` request may present, encrypted with the
key in the data directory (:mod:`marquee.fs.secrets`), never the plain value;
``secret_hint`` is its last four characters, kept at save time so showing it never
decrypts. ``origin`` says where it came from: imported from the environment's ``API_KEY``,
generated at the first start without one, or regenerated since.

``auth_sessions`` holds one row per signed-in browser (or per sign-in with the key, from
before there were accounts): the SHA-256 of its token, never the
token, and when it expires. A session lasts 30 days and is not extended by use.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    LargeBinary,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from marquee.db.base import Base, TimestampMixin

ORIGIN_ENVIRONMENT = "environment"
ORIGIN_GENERATED = "generated"
ORIGIN_REGENERATED = "regenerated"
ORIGINS = (ORIGIN_ENVIRONMENT, ORIGIN_GENERATED, ORIGIN_REGENERATED)

# The one row's id.
API_KEY_ROW = 1
ACCOUNT_ROW = 1


class Account(TimestampMixin, Base):
    """The administrator: one row at most, made by the first visitor or ``marquee account
    create``."""

    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint(f"id = {ACCOUNT_ROW}", name="one_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    username: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ApiKey(TimestampMixin, Base):
    """The API key, encrypted. There is exactly one row once the API has started."""

    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint(f"id = {API_KEY_ROW}", name="one_row"),
        CheckConstraint(f"origin IN ({', '.join(repr(o) for o in ORIGINS)})", name="origin"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    secret: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret_hint: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    origin: Mapped[str] = mapped_column(Text, nullable=False)


class AuthSession(Base):
    """One signed-in browser: its token's SHA-256 and when it ends."""

    __tablename__ = "auth_sessions"
    __table_args__ = (CheckConstraint("octet_length(token_sha256) = 32", name="token_sha256"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    token_sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
