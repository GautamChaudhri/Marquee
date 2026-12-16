"""The engine settings store: what the page saves reaches a run, nothing saved is today's run
exactly, and a save is all or nothing. Against a real PostgreSQL server (tests/conftest.py)."""

from __future__ import annotations

import ast
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config.pipeline import (
    ENGINE_FIELDS,
    PipelineSettings,
    engine_values,
    starting_pipeline_settings,
)
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting
from marquee.library import app_settings, engine_settings

PACKAGE = Path(engine_settings.__file__).resolve().parents[1]
DEFAULT_WEIGHTS = engine_settings.defaults()["engine_weights"]


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


def _weights(**changes: float) -> dict[str, float]:
    return {**DEFAULT_WEIGHTS, **changes}


def test_the_keys_and_the_fields_they_set() -> None:
    assert engine_settings.KEYS == (
        "engine_text_mode",
        "engine_text_allowed",
        "engine_learned_correction",
        "engine_weights",
        "engine_min_width",
        "engine_min_aesthetic",
        "engine_min_aesthetic_rescued",
        "engine_group_similarity",
        "engine_small_copy_retry",
        "engine_second_read_rule",
        "engine_title_piece_rule",
    )
    fields = {spec.field for spec in engine_settings.SPECS.values()} - {None}
    weight_fields = set(engine_settings.WEIGHT_FIELD.values())
    assert fields | weight_fields == set(ENGINE_FIELDS)
    assert "WEIGHT_RESOLUTION" not in weight_fields
    assert "WEIGHT_LANG_MATCH" not in weight_fields


def test_the_defaults_are_the_codes() -> None:
    found = engine_settings.defaults()
    assert found["engine_weights"] == {
        "knn_sim": 0.2,
        "taste_typicality": 0.18,
        "dino_knn": 0.03,
        "aesthetic": 0.1,
        "quality_artifacts": 0.1,
        "sharpness": 0.06,
        "title_colorfulness": 0.04,
        "face_area": 0.19,
        "text_residual": 0.14,
        "official_family": 0.18,
        "provenance": 0.04,
    }
    assert found["engine_text_mode"] == "title_only"
    assert found["engine_learned_correction"] == "auto"
    assert (found["engine_min_width"], found["engine_min_aesthetic"]) == (500, 4.5)
    assert found["engine_min_aesthetic_rescued"] == 2.0
    assert found["engine_group_similarity"] == 0.88
    assert found["engine_small_copy_retry"] is True
    assert found["engine_second_read_rule"] is True
    assert found["engine_title_piece_rule"] is False


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("engine_text_mode", "season"),
        ("engine_text_allowed", ["title"]),
        ("engine_text_allowed", "studio"),
        ("engine_text_allowed", ["tagline"]),
        ("engine_text_allowed", ["billing"]),
        ("engine_learned_correction", "residual"),
        ("engine_weights", {"knn_sim": 0.2}),
        ("engine_weights", _weights(knn_sim=0.41)),
        ("engine_weights", _weights(knn_sim=-0.01)),
        ("engine_weights", _weights(knn_sim=True)),
        ("engine_weights", dict.fromkeys(DEFAULT_WEIGHTS, 0.0)),
        ("engine_weights", {**DEFAULT_WEIGHTS, "resolution": 0.1}),
        ("engine_min_width", 499),
        ("engine_min_width", 2001),
        ("engine_min_width", 1000.5),
        ("engine_min_aesthetic", 10.5),
        ("engine_min_aesthetic", "5"),
        ("engine_min_aesthetic_rescued", -1),
        ("engine_group_similarity", 0.79),
        ("engine_group_similarity", 0.96),
        ("engine_small_copy_retry", 1),
        ("engine_title_piece_rule", None),
        ("engine_unknown", 1),
        ("deploy_policy", "off"),
    ],
)
def test_a_bad_value_or_an_unknown_key_is_refused(key: str, value: object) -> None:
    with pytest.raises(app_settings.SettingError):
        engine_settings.validate(key, value)


def test_categories_are_kept_in_the_pages_order_once() -> None:
    assert engine_settings.validate("engine_text_allowed", ["studio", "studio"]) == [
        "studio",
    ]


def test_only_the_engine_and_the_store_read_the_engine_values() -> None:
    """The worker and the API never read the engine values off their own settings object:
    those are the starting values. They ask the store, so a saved value reaches them."""
    allowed_dirs = {PACKAGE / "config", PACKAGE / "pipeline", PACKAGE / "ml"}
    allowed = {
        PACKAGE / "jobs" / "handlers" / "gpu.py",  # the GPU child, after it set the values
        PACKAGE / "taste" / "trainer.py",  # runs in the GPU child
    }
    names = {*ENGINE_FIELDS, "scorer_weights"}
    found: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path in allowed or any(folder in path.parents for folder in allowed_dirs):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in names
                and isinstance(node.value, ast.Name)
                and node.value.id == "pipeline_settings"
            ):
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno} {node.attr}")
    assert found == []


def test_nothing_saved_is_the_starting_values_exactly() -> None:
    payload = engine_settings.payload_of({})
    assert payload["fields"] == engine_values(starting_pipeline_settings)
    assert payload["text"] == {"mode": None, "allowed": []}
    assert engine_values(engine_settings.pipeline_of(payload)) == engine_values(
        starting_pipeline_settings
    )


def test_saved_values_become_engine_fields() -> None:
    payload = engine_settings.payload_of(
        {
            "engine_learned_correction": "off",
            "engine_weights": _weights(knn_sim=0.3),
            "engine_min_width": 1000,
            "engine_title_piece_rule": True,
            "engine_text_mode": "custom",
            "engine_text_allowed": ["studio"],
        }
    )
    fields = payload["fields"]
    assert fields["SCORER"] == "weighted"
    assert fields["WEIGHT_KNN_SIM"] == 0.3
    assert fields["GATE_MIN_WIDTH"] == 1000
    assert fields["OCR_TITLE_PIECE_RULE"] is True
    assert payload["text"] == {"mode": "custom", "allowed": ["studio"]}
    assert engine_settings.payload_of({"engine_text_allowed": ["studio"]})["text"] == {
        "mode": None,
        "allowed": [],
    }


def test_measured_compares_values_not_times() -> None:
    current = engine_settings.payload_of({})
    assert engine_settings.same(current, current)
    changed = engine_settings.payload_of({"engine_min_width": 1000})
    assert not engine_settings.same(current, changed)
    reverted = engine_settings.payload_of({"engine_min_width": current["fields"]["GATE_MIN_WIDTH"]})
    assert engine_settings.same(current, reverted)
    # A saved title only is the same run as no text mode saved.
    assert engine_settings.same(
        current, engine_settings.payload_of({"engine_text_mode": "title_only"})
    )


def test_an_evaluation_from_before_counts_as_the_codes_defaults() -> None:
    code = {name: PipelineSettings.model_fields[name].default for name in ENGINE_FIELDS}
    saved_defaults = engine_settings.payload_of({})
    saved_defaults["fields"] = code
    assert engine_settings.same(None, saved_defaults)
    other = {**code, "GATE_MIN_WIDTH": 1000}
    assert not engine_settings.same(None, {"fields": other, "text": {"mode": None}})


@pytest.mark.db
async def test_nothing_saved_falls_back(session: AsyncSession) -> None:
    assert await engine_settings.read_all(session) == engine_settings.fallbacks()
    assert await engine_settings.payload(session) == engine_settings.payload_of({})


@pytest.mark.db
async def test_a_saved_value_wins_and_only_engine_keys_are_stored(
    session: AsyncSession,
) -> None:
    found = await engine_settings.save(
        session, {"engine_min_width": 1000, "engine_weights": _weights(face_area=0.3)}
    )
    assert found["engine_min_width"] == 1000
    assert found["engine_weights"]["face_area"] == 0.3
    rows = {row.key: row.value for row in await session.scalars(select(AppSetting))}
    await session.commit()
    assert set(rows) == {"engine_min_width", "engine_weights"}
    pipeline = await engine_settings.pipeline(session)
    assert pipeline.GATE_MIN_WIDTH == 1000
    assert pipeline.scorer_weights["face_area"] == 0.3
    # Phase 2's settings are not engine settings, and the reverse.
    assert set(await app_settings.read_all(session)) == set(app_settings.KEYS)


@pytest.mark.db
async def test_a_save_is_all_or_nothing(session: AsyncSession) -> None:
    with pytest.raises(app_settings.SettingError):
        await engine_settings.save(session, {"engine_min_width": 1000, "engine_min_aesthetic": 11})
    await session.rollback()
    assert await engine_settings.stored(session) == {}


@pytest.mark.db
async def test_the_joined_aesthetic_bound_is_checked_on_the_result(
    session: AsyncSession,
) -> None:
    with pytest.raises(app_settings.SettingError, match="not above"):
        await engine_settings.save(session, {"engine_min_aesthetic_rescued": 5.0})
    await session.rollback()
    await engine_settings.save(session, {"engine_min_aesthetic": 6.0})
    found = await engine_settings.save(session, {"engine_min_aesthetic_rescued": 5.0})
    assert found["engine_min_aesthetic_rescued"] == 5.0
    with pytest.raises(app_settings.SettingError, match="not above"):
        await engine_settings.save(session, {"engine_min_aesthetic": 4.0})
    await session.rollback()
    assert (await engine_settings.read_all(session))["engine_min_aesthetic"] == 6.0


@pytest.mark.db
async def test_a_stored_value_this_code_refuses_falls_back(session: AsyncSession) -> None:
    session.add(AppSetting(key="engine_min_width", value=50))
    session.add(AppSetting(key="engine_text_mode", value="season"))
    await session.commit()
    assert await engine_settings.read_all(session) == engine_settings.fallbacks()


def test_textless_is_not_offered_and_a_stored_one_falls_back() -> None:
    """Textless missed its bar on the scratch proof (86% of accepted posters textless against
    90%), so the store refuses it; the engine still knows it."""
    assert engine_settings.OFFERED_TEXT_MODES == ("title_only", "custom")
    assert "textless" in engine_settings.TEXT_MODES
    with pytest.raises(app_settings.SettingError):
        engine_settings.validate("engine_text_mode", "textless")


def test_only_the_proven_categories_are_offered() -> None:
    """Each category was proven alone against title only; only studio met the bar."""
    assert engine_settings.OFFERED_TEXT_CATEGORIES == ("studio",)
    for category in ("tagline", "director", "rating", "billing"):
        assert category in engine_settings.TEXT_CATEGORIES
        with pytest.raises(app_settings.SettingError):
            engine_settings.validate("engine_text_allowed", [category])
