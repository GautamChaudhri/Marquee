"""The Settings page's Engine tab: the processor the engine runs on, the engine values,
whether the newest blind evaluation measured them, and the estimate for other ranking
weights. Needs the API key.

A save changes nothing that runs now: it applies to runs started after it, and starts no
run, rebuild, or evaluation.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api.schemas.engine_settings import (
    EngineEstimate,
    EngineEstimateRequest,
    EngineEvaluation,
    EngineFigures,
    EngineSettingsInfo,
    EngineSettingsUpdate,
    EngineValues,
    LearnedCorrectionProgress,
    ProcessorChoice,
    ProcessorInfo,
    ProcessorUpdate,
)
from marquee.api.sessions import Session
from marquee.library import app_settings, engine_settings, processor
from marquee.taste import estimate, evaluation, residuals

router = APIRouter(tags=["settings"])

PREFIX = "engine_"


def _values(values: dict[str, Any]) -> EngineValues:
    return EngineValues(**{key.removeprefix(PREFIX): value for key, value in values.items()})


def _figures(found: estimate.Figures) -> EngineFigures:
    return EngineFigures(**found.to_dict())


async def _info(session: AsyncSession) -> EngineSettingsInfo:
    values = await engine_settings.read_all(session)
    newest = await evaluation.latest_succeeded(session)
    current = await engine_settings.current_for(session, newest.engine if newest else None)
    found = None
    measured = False
    if newest is not None:
        view = await evaluation.view(session, newest)
        found = EngineEvaluation(
            id=newest.id, figures=_figures(estimate.evaluation_figures(view.summary))
        )
        measured = engine_settings.same(newest.engine, current)
    state = await residuals.state(session)
    info = EngineSettingsInfo(
        values=_values(values),
        defaults=_values(engine_settings.defaults()),
        measured=measured,
        evaluation=found,
        learned_correction=LearnedCorrectionProgress(
            answered=state["subjects"], needed=state["min_subjects"], in_use=state["in_use"]
        ),
    )
    await session.commit()
    return info


@router.get("/settings/engine")
async def get_engine_settings(session: Session) -> EngineSettingsInfo:
    """The engine values in effect and the code's defaults, whether the newest succeeded
    blind evaluation ran with them, its headline, and the learned correction's progress."""
    return await _info(session)


@router.put("/settings/engine")
async def put_engine_settings(body: EngineSettingsUpdate, session: Session) -> EngineSettingsInfo:
    """Save any subset of the engine values, all or nothing. It applies to runs started
    after the save; nothing is started. 422 names the value refused."""
    changes = {
        f"{PREFIX}{key}": value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None
    }
    try:
        await engine_settings.save(session, changes)
    except app_settings.SettingError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return await _info(session)


@router.post("/settings/engine/estimate")
async def post_engine_estimate(body: EngineEstimateRequest, session: Session) -> EngineEstimate:
    """The newest succeeded blind evaluation scored again with these ranking weights, and
    with the code's defaults. Writes nothing. 409 when no evaluation can be used."""
    try:
        loaded = await estimate.newest(session)
    except estimate.EstimateError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    fixed = (await engine_settings.pipeline(session)).scorer_weights
    await session.commit()
    asked = {**fixed, **body.weights.model_dump()}
    defaults = {**fixed, **engine_settings.defaults()["engine_weights"]}
    return EngineEstimate(
        evaluation_id=loaded.evaluation_id,
        weights=_figures(estimate.figures(loaded, asked)),
        defaults=_figures(estimate.figures(loaded, defaults)),
        missing=loaded.missing,
    )


def _processor_info(found: processor.Info) -> ProcessorInfo:
    return ProcessorInfo(
        value=found.value,  # type: ignore[arg-type]
        choices=[
            ProcessorChoice(value=c.value, label=c.label, available=c.available)  # type: ignore[arg-type]
            for c in found.choices
        ],
        effective=found.effective,
        error=found.error,
        gpu_name=found.gpu_name,
        reported=found.reported,
        checked_at=found.checked_at,
    )


@router.get("/settings/processor")
async def get_processor(session: Session) -> ProcessorInfo:
    """The Processor setting, the choices this host offers by the worker's last report, and
    what the choice gives here."""
    found = await processor.info(session)
    await session.commit()
    return _processor_info(found)


@router.put("/settings/processor")
async def put_processor(body: ProcessorUpdate, session: Session) -> ProcessorInfo:
    """Choose the processor. It applies from the next GPU job: the worker replaces its GPU
    process when that job needs another. 422 for one the worker found unusable here."""
    found = await processor.info(session)
    chosen = next(choice for choice in found.choices if choice.value == body.processor)
    if not chosen.available:
        await session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"processor: {chosen.label} is not usable on this host",
        )
    try:
        await app_settings.save(session, {processor.KEY: body.processor})
    except app_settings.SettingError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    found = await processor.info(session)
    await session.commit()
    return _processor_info(found)
