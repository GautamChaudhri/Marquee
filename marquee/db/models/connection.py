"""Connections to outside services (Radarr, TMDB, fanart.tv): their address, their secret, encrypted,
and the last check of them.

``secret`` holds the API key or token encrypted with the key in the data directory
(:mod:`marquee.fs.secrets`), never the plain value; ``secret_hint`` is its last four
characters, kept at save time so showing it never decrypts. The schema allows several rows
of a kind; the code allows one (:data:`marquee.library.connections.MAX_PER_KIND`).

The last check (a test of the stored row, or a library sync) writes ``checked_at``,
``status``, ``detail`` (short and scrubbed of secrets), ``app_version``, and for Radarr
``folders``: each root folder as Radarr reports it, with its state here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    LargeBinary,
    Text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from marquee.db.base import Base, TimestampMixin

KIND_RADARR = "radarr"
KIND_TMDB = "tmdb"
KIND_FANART = "fanart"
KINDS = (KIND_RADARR, KIND_TMDB, KIND_FANART)

STATUS_CONNECTED = "connected"
STATUS_UNREACHABLE = "unreachable"
STATUS_KEY_REFUSED = "key_refused"
STATUS_ERROR = "error"
STATUSES = (STATUS_CONNECTED, STATUS_UNREACHABLE, STATUS_KEY_REFUSED, STATUS_ERROR)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Connection(TimestampMixin, Base):
    """One outside service Marquee talks to, and how the last check of it went."""

    __tablename__ = "connections"
    __table_args__ = (
        CheckConstraint(_one_of("kind", KINDS), name="kind"),
        CheckConstraint(_one_of("status", STATUSES), name="status"),
        CheckConstraint("name <> ''", name="name"),
        CheckConstraint(f"(kind = '{KIND_RADARR}') = (address IS NOT NULL)", name="address"),
        CheckConstraint(f"kind = '{KIND_FANART}' OR extra_secret IS NULL", name="extra_secret"),
        CheckConstraint("(checked_at IS NULL) = (status IS NULL)", name="checked"),
        CheckConstraint(f"kind = '{KIND_RADARR}' OR verify_tls", name="verify_tls"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str | None] = mapped_column(Text)
    secret: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret_hint: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    extra_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    """fanart.tv's optional personal key, encrypted like ``secret`` (its project key)."""
    extra_secret_hint: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    verify_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    """Whether an ``https`` address's certificate is checked; only Radarr's can be false."""
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    app_version: Mapped[str | None] = mapped_column(Text)
    folders: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
