"""Engine settings the owner edits on the Settings page's Engine tab: store and resolver.

A chosen set of engine values (the learned correction, the eleven ranking weights, three
filters, design grouping, and the text reader's three rules) is kept in the same
``app_settings`` table as the page's other settings, under keys of their own, and read here.
A value the page saved wins; with none saved, the environment's value or the code's default
applies, so with nothing saved a run is exactly as before. The text a poster may carry is
not one of these values: it is the run's text profile, which
:func:`marquee.library.text_profiles.resolve` chooses and :func:`payload` hands over with
them.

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
from marquee.db.models import AppSetting, MovieTextSettings
from marquee.library import text_profiles
from marquee.library.app_settings import SAVE_LOCK, SettingError, one_of

logger = logging.getLogger(__name__)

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
    weights, which set eleven), and its bounds."""

    key: str
    field: str | None
    kind: Literal["choice", "weights", "int", "float", "bool"]
    choices: tuple[str, ...] = ()
    low: float = 0
    high: float = 0


SPECS: dict[str, Spec] = {
    spec.key: spec
    for spec in (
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


LABELS: dict[str, str] = {
    "engine_learned_correction": "Learned correction",
    "engine_weights": "Ranking weights",
    "engine_min_width": "Minimum width",
    "engine_min_aesthetic": "Minimum aesthetic score",
    "engine_min_aesthetic_rescued": "Minimum aesthetic score, strong taste match",
    "engine_group_similarity": "Design grouping",
    "engine_small_copy_retry": "Smaller-copy retry",
    "engine_second_read_rule": "Second-read rule",
    "engine_title_piece_rule": "Title-piece rule",
}
"""Each setting's name on the Engine tab, for the message of a refused value."""


def _number(key: str, value: Any, *, whole: bool) -> float | int:
    label = LABELS[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SettingError(key, f"{label}: {'Whole number' if whole else 'Number'}")
    if whole and not isinstance(value, int):
        raise SettingError(key, f"{label}: Whole number")
    if value != value or value in (float("inf"), float("-inf")):
        raise SettingError(key, f"{label}: Number")
    return value


def validate(key: str, value: Any) -> Any:
    """``value`` as stored if it is allowed for ``key``; otherwise :class:`SettingError`."""
    spec = SPECS.get(key)
    if spec is None:
        raise SettingError(key, "Unknown setting")
    label = LABELS[key]
    if spec.kind == "choice":
        if value not in spec.choices:
            raise SettingError(key, f"{label}: {one_of(spec.choices)}")
        return value
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise SettingError(key, f"{label}: On or off")
        return value
    if spec.kind == "weights":
        if not isinstance(value, dict) or set(value) != set(WEIGHT_FIELD):
            raise SettingError(key, f"{label}: One value for each weight")
        weights = {}
        for name in WEIGHT_FIELD:
            number = float(_number(key, value[name], whole=False))
            if not WEIGHT_LOW <= number <= WEIGHT_HIGH:
                raise SettingError(key, f"{label}: {WEIGHT_LOW:g} to {WEIGHT_HIGH:g} each")
            weights[name] = number
        if not any(weight > 0 for weight in weights.values()):
            raise SettingError(key, f"{label}: At least one above 0")
        return weights
    number = _number(key, value, whole=spec.kind == "int")
    if not spec.low <= number <= spec.high:
        raise SettingError(key, f"{label}: {spec.low:g} to {spec.high:g}")
    return number if spec.kind == "int" else float(number)


# ── Values: the page's form and the engine's fields ───────────────────────


def _values_of(source: PipelineSettings) -> dict[str, Any]:
    """The page's values, as a ``PipelineSettings`` holds them."""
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
    return _values_of(code)


def fallbacks() -> dict[str, Any]:
    """The values with nothing saved: the environment's, else the code's defaults."""
    return _values_of(starting_pipeline_settings)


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


def payload_of(
    saved: Mapping[str, Any],
    policy: text_profiles.TextPolicy = text_profiles.DEFAULT_POLICY,
) -> dict[str, Any]:
    """What the GPU child is handed for a job: every engine field, and the text policy
    (:func:`marquee.library.text_profiles.policy_payload`)."""
    return {"fields": fields_of(saved), "text": text_profiles.policy_payload(policy)}


async def payload(session: AsyncSession, movie_id: int | None = None) -> dict[str, Any]:
    """The engine values for a job about to start, as :func:`payload_of` gives them, with
    the text policy the resolver gives for ``movie_id`` (``None``: a job for no one movie,
    an evaluation or a rebuild)."""
    saved = await stored(session)
    return payload_of(saved, await text_profiles.resolve(session, movie_id))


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
    """A job payload's ``engine`` in a form two of them compare by: the checked fields, and
    what its text policy does (:func:`marquee.library.text_profiles.comparable`: a built-in by
    its key, a custom profile by its rules, either shape, never a name or an id)."""
    checked = engine_values(pipeline_of(engine))
    text = (engine or {}).get("text")
    by_movie = (engine or {}).get(TEXT_BY_MOVIE) or {}
    movies = tuple(
        sorted((str(movie), text_profiles.comparable(value)) for movie, value in by_movie.items())
    )
    return tuple(sorted(checked.items())), text_profiles.comparable(text), movies


TEXT_BY_MOVIE = "text_by_movie"
"""A blind evaluation's record of each movie's text policy as the evaluation began, by the
movie's id as text. Its masked runs use their movie's (:func:`for_movie`)."""


async def evaluation_payload(session: AsyncSession, movie_ids: list[int]) -> dict[str, Any]:
    """The engine values a blind evaluation records: those in effect now, and each movie's
    text policy (:func:`marquee.library.text_profiles.resolve`) as the evaluation begins."""
    found = await payload(session)
    found[TEXT_BY_MOVIE] = {
        str(movie_id): text_profiles.policy_payload(policy)
        for movie_id, policy in (await text_profiles.policies(session, movie_ids)).items()
    }
    return found


def for_movie(engine: Mapping[str, Any], movie_id: int | None) -> dict[str, Any]:
    """An evaluation's recorded engine values as one of its masked runs uses them: with that
    movie's recorded text policy. An evaluation from before per-movie policies has one text
    policy for all its movies."""
    found = dict(engine)
    by_movie = found.get(TEXT_BY_MOVIE)
    if isinstance(by_movie, Mapping) and movie_id is not None and str(movie_id) in by_movie:
        found["text"] = by_movie[str(movie_id)]
    return found


async def current_for(session: AsyncSession, recorded: Mapping[str, Any] | None) -> dict[str, Any]:
    """The engine values in effect now, in the shape ``recorded`` (an evaluation's) has, so
    :func:`same` can compare them: with each of its movies' text policy now when it recorded
    them per movie. An older record ran every movie with one policy, so any movie with text
    settings of its own now makes it differ."""
    found = await payload(session)
    by_movie = (recorded or {}).get(TEXT_BY_MOVIE)
    if isinstance(by_movie, Mapping):
        ids = [int(movie) for movie in by_movie]
        found[TEXT_BY_MOVIE] = {
            str(movie_id): text_profiles.policy_payload(policy)
            for movie_id, policy in (await text_profiles.policies(session, ids)).items()
        }
    elif await session.scalar(select(func.count()).select_from(MovieTextSettings)):
        # A policy no record can hold: an older evaluation is never "the same" once any
        # movie has text settings of its own.
        found[TEXT_BY_MOVIE] = {"*": {"mode": "per-movie settings since"}}
    return found


def code_default_payload() -> dict[str, Any]:
    """The payload the code's defaults give: what the evaluations recorded before engine
    values were (null in their ``engine`` column) ran with."""
    fields = {name: PipelineSettings.model_fields[name].default for name in ENGINE_FIELDS}
    return {"fields": fields, "text": text_profiles.policy_payload(text_profiles.DEFAULT_POLICY)}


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
            "The minimum for a strong taste match must not exceed the minimum aesthetic score.",
        )
    try:
        pipeline_with(fields_of({**(await stored(session)), **checked}))
    except ValueError as exc:
        logger.warning("SETTINGS | the engine refused the values: %s", exc)
        raise SettingError(next(iter(checked)), "The engine refused these values") from exc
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
