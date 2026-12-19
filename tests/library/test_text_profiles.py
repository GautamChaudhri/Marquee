"""The text profile store and its resolver, and how a policy is read from a job payload in
either shape. The store's tests run against a real PostgreSQL server (tests/conftest.py)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.db.engine import create_session_factory
from marquee.db.models import TextProfileRow
from marquee.library import engine_settings, text_profiles
from marquee.pipeline.text_profiles import BUILTINS, TextProfile, TextProfileError

STUDIO = {"title": "required", "studio": "optional"}


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


async def _id(session: AsyncSession, key: str) -> int:
    found = await session.scalar(select(TextProfileRow.id).where(TextProfileRow.key == key))
    assert found is not None
    return found


# ── The store ─────────────────────────────────────────────────────────────


@pytest.mark.db
async def test_a_migrated_database_has_the_two_built_ins_and_title_only_is_active(
    session: AsyncSession,
) -> None:
    found = await text_profiles.list_profiles(session)
    assert [(s.profile.key, s.profile.name, s.profile.builtin, s.active) for s in found] == [
        ("title_only", "Title only", True, True),
        ("textless", "Textless", True, False),
    ]
    policy = await text_profiles.resolve(session, movie_id=7)
    assert policy.profile.key == "title_only" and policy.extra_allowed == ()


@pytest.mark.db
async def test_create_change_and_delete_a_custom_profile(session: AsyncSession) -> None:
    made = await text_profiles.create(session, "  Title and studio ", STUDIO)
    assert made.profile.key == f"custom-{made.id}"
    assert made.profile.name == "Title and studio"
    assert dict(made.profile.rules) == STUDIO and not made.active
    changed = await text_profiles.change(
        session, made.id, rules={**STUDIO, "rating": "optional", "billing": "not_allowed"}
    )
    assert dict(changed.profile.rules) == {**STUDIO, "rating": "optional"}
    renamed = await text_profiles.change(session, made.id, name="Studio and rating")
    assert renamed.profile.name == "Studio and rating"
    assert dict(renamed.profile.rules) == {**STUDIO, "rating": "optional"}
    await text_profiles.delete(session, made.id)
    with pytest.raises(text_profiles.TextProfileNotFoundError):
        await text_profiles.get(session, made.id)


@pytest.mark.db
async def test_custom_profiles_list_after_the_built_ins_by_name(session: AsyncSession) -> None:
    for name in ("zeta", "Alpha", "beta"):
        await text_profiles.create(session, name, STUDIO)
    names = [s.profile.name for s in await text_profiles.list_profiles(session)]
    assert names == ["Title only", "Textless", "Alpha", "beta", "zeta"]


@pytest.mark.db
@pytest.mark.parametrize("taken", ["title only", "TEXTLESS", "Mine"])
async def test_a_name_is_unique_without_regard_to_case(session: AsyncSession, taken: str) -> None:
    await text_profiles.create(session, "mine", STUDIO)
    with pytest.raises(text_profiles.TextProfileConflictError):
        await text_profiles.create(session, taken, STUDIO)
    await session.rollback()
    other = await text_profiles.create(session, "Other", STUDIO)
    with pytest.raises(text_profiles.TextProfileConflictError):
        await text_profiles.change(session, other.id, name=taken)
    await session.rollback()
    # Its own name in another case is not a clash.
    assert (await text_profiles.change(session, other.id, name="OTHER")).profile.name == "OTHER"


@pytest.mark.db
@pytest.mark.parametrize("name", ["", "   ", "x" * 65, 5])
async def test_a_bad_name_is_refused(session: AsyncSession, name: object) -> None:
    with pytest.raises(TextProfileError):
        await text_profiles.create(session, name, STUDIO)


@pytest.mark.db
async def test_built_ins_cannot_be_changed_or_deleted(session: AsyncSession) -> None:
    for key in BUILTINS:
        profile_id = await _id(session, key)
        with pytest.raises(text_profiles.TextProfileConflictError):
            await text_profiles.change(session, profile_id, name="Mine")
        with pytest.raises(text_profiles.TextProfileConflictError):
            await text_profiles.delete(session, profile_id)
        await session.rollback()


@pytest.mark.db
async def test_the_active_profile_cannot_be_deleted_and_activation_moves(
    session: AsyncSession,
) -> None:
    made = await text_profiles.create(session, "Mine", STUDIO)
    await text_profiles.activate(session, made.id)
    with pytest.raises(text_profiles.TextProfileConflictError):
        await text_profiles.delete(session, made.id)
    await session.rollback()
    policy = await text_profiles.resolve(session)
    assert (policy.profile.key, dict(policy.profile.rules)) == (made.profile.key, STUDIO)
    await text_profiles.activate(session, await _id(session, "textless"))
    assert (await text_profiles.resolve(session)).profile.key == "textless"
    await text_profiles.delete(session, made.id)


@pytest.mark.db
async def test_two_activations_at_once_leave_one_active(db_engine: AsyncEngine) -> None:
    factory = create_session_factory(db_engine)
    async with factory() as session:
        first = (await text_profiles.create(session, "First", STUDIO)).id
        second = (await text_profiles.create(session, "Second", STUDIO)).id

    async def activate(profile_id: int) -> None:
        async with factory() as session:
            await text_profiles.activate(session, profile_id)

    for _ in range(5):
        await asyncio.gather(activate(first), activate(second))
        async with factory() as session:
            active = (
                await session.scalars(select(TextProfileRow.id).where(TextProfileRow.is_active))
            ).all()
        assert len(active) == 1 and active[0] in {first, second}


@pytest.mark.db
async def test_unknown_ids_are_not_found(session: AsyncSession) -> None:
    for call in (
        text_profiles.activate(session, 999),
        text_profiles.delete(session, 999),
        text_profiles.change(session, 999, name="x"),
    ):
        with pytest.raises(text_profiles.TextProfileNotFoundError):
            await call
        await session.rollback()


@pytest.mark.db
async def test_the_engine_payload_carries_the_resolved_policy(session: AsyncSession) -> None:
    made = await text_profiles.create(session, "Mine", STUDIO)
    await text_profiles.activate(session, made.id)
    payload = await engine_settings.payload(session, movie_id=3)
    assert payload["text"]["profile"]["key"] == made.profile.key
    assert payload["text"]["profile"]["rules"]["studio"] == "optional"
    assert payload["text"]["extra_allowed"] == []
    assert await session.scalar(select(func.count()).select_from(TextProfileRow)) == 3


# ── The policy in a payload, old and new shapes ───────────────────────────


def _custom(rules: dict[str, str], key: str = "custom-9", name: str = "Any") -> dict:
    policy = text_profiles.TextPolicy(TextProfile(key, name, False, rules))
    return text_profiles.policy_payload(policy)


def _builtin(key: str) -> dict:
    return text_profiles.policy_payload(text_profiles.TextPolicy(BUILTINS[key]))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ({"mode": None, "allowed": []}, _builtin("title_only")),
        ({"mode": "title_only", "allowed": []}, _builtin("title_only")),
        ({"mode": "textless", "allowed": []}, _builtin("textless")),
        ({"mode": "custom", "allowed": ["studio"]}, _custom(STUDIO)),
        ({"mode": "custom", "allowed": []}, _custom({"title": "required"})),
        (None, _builtin("title_only")),
    ],
)
def test_an_old_text_value_is_read_as_its_policy(old: dict | None, new: dict) -> None:
    assert text_profiles.comparable(old) == text_profiles.comparable(new)
    read = text_profiles.policy_from_payload(old)
    assert (
        read.profile.gate_payload() == text_profiles.policy_from_payload(new).profile.gate_payload()
    )


def test_policies_compare_by_what_they_do() -> None:
    # A rename or another id changes nothing.
    assert text_profiles.comparable(_custom(STUDIO, "custom-1", "A")) == text_profiles.comparable(
        _custom(STUDIO, "custom-2", "B")
    )
    # Other rules, or another built-in, do.
    assert text_profiles.comparable(_custom(STUDIO)) != text_profiles.comparable(
        _custom({**STUDIO, "studio": "required"})
    )
    assert text_profiles.comparable(_builtin("title_only")) != text_profiles.comparable(
        _builtin("textless")
    )
    # A custom profile with Title only's rules is not Title only: it runs the custom rules.
    assert text_profiles.comparable(_custom({"title": "required"})) != text_profiles.comparable(
        _builtin("title_only")
    )
    with_extra = {**_builtin("title_only"), "extra_allowed": ["coming soon"]}
    assert text_profiles.comparable(with_extra) != text_profiles.comparable(_builtin("title_only"))


def test_same_answers_by_the_policy_in_either_shape() -> None:
    fields = engine_settings.payload_of({})["fields"]
    current = {"fields": fields, "text": _custom(STUDIO, "custom-4", "Title and studio")}
    recorded = {"fields": fields, "text": {"mode": "custom", "allowed": ["studio"]}}
    assert engine_settings.same(recorded, current)
    assert engine_settings.same(
        {"fields": fields, "text": {"mode": None}}, engine_settings.payload_of({})
    )
    assert not engine_settings.same(
        {"fields": fields, "text": {"mode": "textless", "allowed": []}},
        engine_settings.payload_of({}),
    )


@pytest.mark.parametrize(
    "text",
    [
        "title_only",
        {"mode": "season"},
        {"mode": "custom", "allowed": ["format"]},
        {"profile": {"key": "x", "name": "x", "builtin": True}},
        {
            "profile": {
                "key": "custom-1",
                "name": "x",
                "builtin": False,
                "rules": {"other": "required"},
            }
        },
        {"profile": {"key": "custom-1", "name": 3, "builtin": False}},
        {"profile": {"key": "custom-1", "name": "x", "builtin": False}, "extra_allowed": "x"},
    ],
)
def test_a_text_value_that_is_neither_shape_is_refused(text: object) -> None:
    with pytest.raises(TextProfileError):
        text_profiles.policy_from_payload(text)  # type: ignore[arg-type]


def test_the_reliability_figures() -> None:
    assert text_profiles.reliability_of("studio") == (24, 25)
    assert text_profiles.reliability_of("tagline") == (9, 25)
    assert text_profiles.reliability_of("billing") == (12, 25)
    assert text_profiles.reliability_of("director") == (21, 25)
    for element in ("title", "rating", "format", "other"):
        assert text_profiles.reliability_of(element) is None
    assert text_profiles.profile_reliability(BUILTINS["textless"]) == (31, 36)
    assert text_profiles.profile_reliability(BUILTINS["title_only"]) is None
