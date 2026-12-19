"""Text profiles: named, saved rules for the text a poster may carry.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-19

One table, ``text_profiles``, with the two built-ins (Title only, active, and Textless). The
text mode the Engine tab saved before (``engine_text_mode`` and ``engine_text_allowed`` in
``app_settings``) becomes a profile: a saved ``custom`` mode becomes a custom profile with
the title required and each saved category optional, named "Title and studio" for the one
case the page could save ("Title and …" in the element order for another list, and "Title,
custom" for none), and it is made the active one. Both rows are then deleted.

The downgrade puts back what the old store can hold: when the active profile is a custom one
whose rules are the title required and studio marks optional or not allowed, and nothing
else, it saves ``engine_text_mode`` = ``custom`` and ``engine_text_allowed`` with ``studio``
or empty. It cannot put back anything else: any other profile, every profile's name, and an
active Textless or other custom profile, which the old page could not save; with those the
old code runs Title only. Then it drops the table.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MODE = "engine_text_mode"
_ALLOWED = "engine_text_allowed"
_CATEGORIES = ("tagline", "billing", "director", "studio", "rating")
"""The categories the old ``custom`` mode could allow besides the title, in element order."""


def _name(allowed: list[str]) -> str:
    if not allowed:
        return "Title, custom"
    return "Title and " + ", ".join(allowed)


def upgrade() -> None:
    op.create_table(
        "text_profiles",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "rules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(name) BETWEEN 1 AND 64 AND name = btrim(name)",
            name=op.f("ck_text_profiles_name"),
        ),
        sa.CheckConstraint("jsonb_typeof(rules) = 'object'", name=op.f("ck_text_profiles_rules")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_text_profiles")),
        sa.UniqueConstraint("key", name=op.f("uq_text_profiles_key")),
    )
    op.create_index("ix_text_profiles_name", "text_profiles", [sa.text("lower(name)")], unique=True)
    op.create_index(
        "ix_text_profiles_active",
        "text_profiles",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    conn = op.get_bind()
    insert = sa.text(
        "INSERT INTO text_profiles (key, name, builtin, rules, is_active) "
        "VALUES (:key, :name, :builtin, CAST(:rules AS jsonb), :active) RETURNING id"
    )
    conn.execute(
        insert,
        {
            "key": "title_only",
            "name": "Title only",
            "builtin": True,
            "rules": json.dumps({"title": "required"}),
            "active": True,
        },
    )
    conn.execute(
        insert,
        {"key": "textless", "name": "Textless", "builtin": True, "rules": "{}", "active": False},
    )
    saved = dict(
        conn.execute(
            sa.text("SELECT key, value FROM app_settings WHERE key IN (:mode, :allowed)"),
            {"mode": _MODE, "allowed": _ALLOWED},
        ).all()
    )
    if saved.get(_MODE) == "custom":
        chosen = saved.get(_ALLOWED)
        given = set(chosen) if isinstance(chosen, list) else set()
        allowed = [category for category in _CATEGORIES if category in given]
        rules = {"title": "required", **dict.fromkeys(allowed, "optional")}
        conn.execute(sa.text("UPDATE text_profiles SET is_active = false"))
        new_id = conn.execute(
            insert,
            {
                "key": "custom-new",
                "name": _name(allowed),
                "builtin": False,
                "rules": json.dumps(rules),
                "active": True,
            },
        ).scalar_one()
        conn.execute(
            sa.text("UPDATE text_profiles SET key = :key WHERE id = :id"),
            {"key": f"custom-{new_id}", "id": new_id},
        )
    conn.execute(
        sa.text("DELETE FROM app_settings WHERE key IN (:mode, :allowed)"),
        {"mode": _MODE, "allowed": _ALLOWED},
    )


def downgrade() -> None:
    conn = op.get_bind()
    active = conn.execute(
        sa.text("SELECT builtin, rules FROM text_profiles WHERE is_active")
    ).first()
    if active is not None and not active.builtin:
        rules = dict(active.rules or {})
        studio = rules.pop("studio", None)
        if rules == {"title": "required"} and studio in (None, "optional"):
            put = sa.text(
                "INSERT INTO app_settings (key, value) VALUES (:key, CAST(:value AS jsonb)) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
            )
            conn.execute(put, {"key": _MODE, "value": json.dumps("custom")})
            conn.execute(put, {"key": _ALLOWED, "value": json.dumps(["studio"] if studio else [])})
    op.drop_index("ix_text_profiles_active", table_name="text_profiles")
    op.drop_index("ix_text_profiles_name", table_name="text_profiles")
    op.drop_table("text_profiles")
