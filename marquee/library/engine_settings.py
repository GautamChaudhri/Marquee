"""Engine settings the owner edits on the Settings page's Engine tab: store and resolver.

A chosen set of engine values (the accepted poster text, the learned correction, the
eleven ranking weights, three filters, design grouping, and the text reader's three rules)
is kept in the same ``app_settings`` table as the page's other settings, under keys of their
own, and read here. A value the page saved wins; with none saved, the environment's value or
the code's default applies, so with nothing saved a run is exactly as before.

**How a value reaches a run.** The worker and the API never change their own engine
settings. When the worker starts a GPU job it reads :func:`payload` and hands it to the GPU
child with the job; the child lays it over its starting values for that job alone
(:func:`marquee.jobs.handlers.gpu.apply_engine`), on the engine's settings object and in
the environment the text reader's worker processes are spawned with. Every job states the
full set, so nothing one job set reaches the next. Where the worker or the API itself needs
one of these values (the scorer, the weights a residual is bound to), it asks
:func:`pipeline`.

A save is all or nothing, under phase 2's save lock: each value is checked against
:data:`SPECS` (the one place the bounds live; the API's schema uses the same ones), and the
bounds that join two values are checked on the effective result.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config.pipeline import (
    ENGINE_FIELDS,
    PipelineSettings,
    engine_values,
    pipeline_with,
    starting_pipeline_settings,
)
from marquee.db.models import AppSetting
from marquee.library.app_settings import SAVE_LOCK, SettingError

logger = logging.getLogger(__name__)

TEXT_MODES: tuple[str, ...] = ("title_only", "textless", "custom")
"""Every text mode the engine knows. :data:`OFFERED_TEXT_MODES` is what the page offers."""

OFFERED_TEXT_MODES: tuple[str, ...] = ("title_only", "custom")
"""The text modes the page offers and the store accepts. ``textless`` is left out: on its
scratch proof (eight titles chosen for their textless posters) 31 of the 36 accepted posters
looked at had no text, 86% against a bar of 90%; the reader does not read some stylised
titles (letter-spaced, a reversed letter) as text, so those posters pass as textless."""

TEXT_CATEGORIES: tuple[str, ...] = ("tagline", "studio", "director", "rating", "billing")
"""Every category the engine's ``custom`` profile can allow besides the title."""

OFFERED_TEXT_CATEGORIES: tuple[str, ...] = ("studio",)
"""The categories the page offers and the store accepts. Each was proven alone on the same
bytes as title only (posters Custom accepts and title only rejects, judged by eye; bar 90%):
studio 24 of 25 fit; tagline 9 of 25, director 21 of 25, and billing 12 of 25 missed it (the
reader labels release dates, festival laurels, format marks, and names as those
categories); rating yielded none in 155 movies."""

CORRECTION_MODES: tuple[str, ...] = ("auto", "off")
"""The learned correction: ``auto`` (``SCORER=auto``: a compatible residual ranks) or
``off`` (``SCORER=weighted``). ``residual`` (forced) is not offered."""

WEIGHT_FIELD: dict[str, str] = {
    "knn_sim": "WEIGHT_KNN_SIM",
    "taste_typicality": "WEIGHT_TASTE_TYPICALITY",
    "dino_knn": "WEIGHT_DINO_KNN",
    "aesthetic": "WEIGHT_AESTHETIC",
    "quality_artifacts": "WEIGHT_QUALITY_ARTIFACTS",
    "sharpness": "WEIGHT_SHARPNESS",
    "title_colorfulness": "WEIGHT_TITLE_COLORFULNESS",
    "face_area": "WEIGHT_FACE_AREA",
    "text_residual": "WEIGHT_TEXT_RESIDUAL",
    "official_family": "WEIGHT_OFFICIAL_FAMILY",
    "provenance": "WEIGHT_PROVENANCE",
}
"""The eleven weights the page edits, by the feature name the scorer and the Review page
use, and the ``PipelineSettings`` field each one is."""

WEIGHT_LOW = 0.0
WEIGHT_HIGH = 0.4


@dataclass(frozen=True)
class Spec:
    """One engine setting: its key, the ``PipelineSettings`` field it sets (none for the
    text mode, which builds the run's text profile), and its bounds."""

    key: str
    field: str | None
    kind: Literal["choice", "categories", "weights", "int", "float", "bool"]
    choices: tuple[str, ...] = ()
    low: float = 0
    high: float = 0


SPECS: dict[str, Spec] = {
    spec.key: spec
    for spec in (
        Spec("engine_text_mode", None, "choice", choices=OFFERED_TEXT_MODES),
        Spec("engine_text_allowed", None, "categories", choices=OFFERED_TEXT_CATEGORIES),
        Spec("engine_learned_correction", "SCORER", "choice", choices=CORRECTION_MODES),
        Spec("engine_weights", None, "weights", low=WEIGHT_LOW, high=WEIGHT_HIGH),
        Spec("engine_min_width", "GATE_MIN_WIDTH", "int", low=500, high=2000),
        Spec("engine_min_aesthetic", "GATE_MIN_AESTHETIC", "float", low=0, high=10),
        Spec("engine_min_aesthetic_rescued", "GATE_MIN_AESTHETIC_RESCUED", "float", low=0, high=10),
        Spec("engine_group_similarity", "STACK_SIM_THRESHOLD", "float", low=0.8, high=0.95),
        Spec("engine_small_copy_retry", "OCR_SMALL_COPY_RETRY", "bool"),
        Spec("engine_second_read_rule", "OCR_SECOND_READ_RULE", "bool"),
        Spec("engine_title_piece_rule", "OCR_TITLE_PIECE_RULE", "bool"),
    )
}
KEYS: tuple[str, ...] = tuple(SPECS)


def _number(key: str, value: Any, *, whole: bool) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SettingError(key, f"{key}: a {'whole ' if whole else ''}number")
    if whole and not isinstance(value, int):
        raise SettingError(key, f"{key}: a whole number")
    if value != value or value in (float("inf"), float("-inf")):
        raise SettingError(key, f"{key}: a number")
    return value


def validate(key: str, value: Any) -> Any:
    """``value`` as stored if it is allowed for ``key``; otherwise :class:`SettingError`."""
    spec = SPECS.get(key)
    if spec is None:
        raise SettingError(key, f"Unknown setting: {key}")
    if spec.kind == "choice":
        if value not in spec.choices:
            raise SettingError(key, f"{key}: one of {', '.join(spec.choices)}")
        return value
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise SettingError(key, f"{key}: true or false")
        return value
    if spec.kind == "categories":
        if not isinstance(value, list) or any(item not in spec.choices for item in value):
            raise SettingError(key, f"{key}: a list of {', '.join(spec.choices)}")
        chosen = set(value)
        return [item for item in spec.choices if item in chosen]
    if spec.kind == "weights":
        if not isinstance(value, dict) or set(value) != set(WEIGHT_FIELD):
            raise SettingError(key, f"{key}: one value for each of {', '.join(WEIGHT_FIELD)}")
        weights = {}
        for name in WEIGHT_FIELD:
            number = float(_number(key, value[name], whole=False))
            if not WEIGHT_LOW <= number <= WEIGHT_HIGH:
                raise SettingError(key, f"{key}: each from {WEIGHT_LOW} to {WEIGHT_HIGH}")
            weights[name] = number
        if not any(weight > 0 for weight in weights.values()):
            raise SettingError(key, f"{key}: at least one above 0")
        return weights
    number = _number(key, value, whole=spec.kind == "int")
    if not spec.low <= number <= spec.high:
        raise SettingError(key, f"{key}: from {spec.low:g} to {spec.high:g}")
    return number if spec.kind == "int" else float(number)


# ── Values: the page's form and the engine's fields ───────────────────────


def _values_of(source: PipelineSettings) -> dict[str, Any]:
    """The page's values that a ``PipelineSettings`` holds (all but the text mode)."""
    values: dict[str, Any] = {
        "engine_learned_correction": "off" if source.SCORER == "weighted" else "auto",
        "engine_weights": {
            name: float(getattr(source, field)) for name, field in WEIGHT_FIELD.items()
        },
    }
    for spec in SPECS.values():
        if spec.field is not None and spec.key != "engine_learned_correction":
            values[spec.key] = getattr(source, spec.field)
    return values


def defaults() -> dict[str, Any]:
    """The code's defaults: what "Reset to defaults" puts back."""
    code = PipelineSettings.model_construct(
        **{name: PipelineSettings.model_fields[name].default for name in ENGINE_FIELDS}
    )
    return {"engine_text_mode": "title_only", "engine_text_allowed": [], **_values_of(code)}


def fallbacks() -> dict[str, Any]:
    """The values with nothing saved: the environment's, else the code's defaults. With no
    text mode saved, the engine chooses the run's text profile itself (title only unless an
    old ``text_profiles.json`` says otherwise)."""
    return {
        "engine_text_mode": "title_only",
        "engine_text_allowed": [],
        **_values_of(starting_pipeline_settings),
    }


async def stored(session: AsyncSession) -> dict[str, Any]:
    """What the page saved. A row this code would refuse is left out, so its setting falls
    back instead of breaking a run."""
    rows = await session.execute(
        select(AppSetting.key, AppSetting.value).where(AppSetting.key.in_(KEYS))
    )
    found: dict[str, Any] = {}
    for key, value in rows:
        try:
            found[key] = validate(key, value)
        except SettingError as exc:
            logger.warning("SETTINGS | stored %s ignored: %s", key, exc)
    return found


async def read_all(session: AsyncSession) -> dict[str, Any]:
    """The effective values, as the page shows them: saved, else the fallback."""
    return {**fallbacks(), **(await stored(session))}


def fields_of(saved: Mapping[str, Any]) -> dict[str, Any]:
    """The full set of engine fields for a run: the starting values with the saved ones
    laid over them. A value not saved keeps its starting value exactly (a ``SCORER`` of
    ``residual`` from the environment included)."""
    fields = engine_values(starting_pipeline_settings)
    for key, value in saved.items():
        spec = SPECS[key]
        if key == "engine_learned_correction":
            fields["SCORER"] = "weighted" if value == "off" else "auto"
        elif key == "engine_weights":
            fields.update({WEIGHT_FIELD[name]: weight for name, weight in value.items()})
        elif spec.field is not None:
            fields[spec.field] = value
    return fields


def payload_of(saved: Mapping[str, Any]) -> dict[str, Any]:
    """What the GPU child is handed for a job: every engine field, and the text mode
    (``None`` when none is saved: the engine's own choice, as before)."""
    mode = saved.get("engine_text_mode")
    return {
        "fields": fields_of(saved),
        "text": {
            "mode": mode,
            "allowed": list(saved.get("engine_text_allowed") or []) if mode == "custom" else [],
        },
    }


async def payload(session: AsyncSession) -> dict[str, Any]:
    """The engine values for a job about to start, as :func:`payload_of` gives them."""
    return payload_of(await stored(session))


def pipeline_of(engine: Mapping[str, Any] | None) -> PipelineSettings:
    """A checked ``PipelineSettings`` copy for a job payload's ``engine`` (``None``: the
    starting values). This process's own settings are left alone."""
    return pipeline_with((engine or {}).get("fields") or {})


async def pipeline(session: AsyncSession) -> PipelineSettings:
    """The effective engine settings, for the worker's and the API's own reads (the
    scorer, the weights). Never the process's ``pipeline_settings``, which stays as it
    started."""
    return pipeline_of(await payload(session))


def _comparable(engine: Mapping[str, Any] | None) -> tuple[Any, ...]:
    """A job payload's ``engine`` in a form two of them compare by: the checked fields, the
    text mode (none is title only), and its categories when it is custom."""
    checked = engine_values(pipeline_of(engine))
    text = (engine or {}).get("text") or {}
    mode = text.get("mode") or "title_only"
    allowed = tuple(sorted(text.get("allowed") or [])) if mode == "custom" else ()
    return tuple(sorted(checked.items())), mode, allowed


def code_default_payload() -> dict[str, Any]:
    """The payload the code's defaults give: what the evaluations recorded before engine
    values were (null in their ``engine`` column) ran with."""
    fields = {name: PipelineSettings.model_fields[name].default for name in ENGINE_FIELDS}
    return {"fields": fields, "text": {"mode": None, "allowed": []}}


def same(recorded: Mapping[str, Any] | None, current: Mapping[str, Any]) -> bool:
    """Whether an evaluation's recorded engine values are the current ones. A ``None``
    record (an evaluation from before) ran with the code's defaults."""
    return _comparable(recorded if recorded is not None else code_default_payload()) == (
        _comparable(current)
    )


async def save(session: AsyncSession, changes: Mapping[str, Any]) -> dict[str, Any]:
    """Save ``changes`` (any subset of :data:`KEYS`) and return the effective values.

    All or nothing: an unknown key or a bad value raises :class:`SettingError` before
    anything is written, and so does a result whose aesthetic minimum with a strong taste
    match is above the plain one. It commits.
    """
    checked = {key: validate(key, value) for key, value in changes.items()}
    if not checked:
        return await read_all(session)
    await session.execute(select(func.pg_advisory_xact_lock(SAVE_LOCK)))
    after = {**(await read_all(session)), **checked}
    if after["engine_min_aesthetic_rescued"] > after["engine_min_aesthetic"]:
        raise SettingError(
            "engine_min_aesthetic_rescued",
            "engine_min_aesthetic_rescued: not above engine_min_aesthetic",
        )
    try:
        pipeline_with(fields_of({**(await stored(session)), **checked}))
    except ValueError as exc:
        raise SettingError(next(iter(checked)), f"The engine refuses these values: {exc}") from exc
    for key, value in checked.items():
        await session.execute(
            insert(AppSetting)
            .values(key=key, value=value)
            .on_conflict_do_update(
                index_elements=[AppSetting.key],
                set_={"value": value, "updated_at": func.now()},
            )
        )
    await session.commit()
    logger.info("SETTINGS | saved %s", ", ".join(sorted(checked)))
    return await read_all(session)


async def payload_with_own_engine() -> dict[str, Any]:
    """:func:`payload` with an engine of its own, for a command that runs the engine itself
    (``marquee taste seed``). With the database not answering, the starting values."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            found = await payload(session)
            await session.commit()
            return found
    except Exception as exc:
        logger.debug("SETTINGS | engine values not read from the database: %s", exc)
        return payload_of({})
    finally:
        await engine.dispose()
