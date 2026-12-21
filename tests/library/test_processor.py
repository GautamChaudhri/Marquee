"""The Processor setting: the worker's recorded detection, the choices the page offers, and
what a choice gives here. Against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting
from marquee.library import app_settings, processor
from marquee.ml.backends import Detection

GPU = {
    "nvidia": Detection(True, "GeForce RTX 3070", "found NVIDIA GeForce RTX 3070"),
    "cpu": Detection(True, "a processor", "always"),
}
NO_GPU = {
    "nvidia": Detection(False, None, "no NVIDIA GPU visible (NVML found none)"),
    "cpu": Detection(True, "a processor", "always"),
}


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


def test_the_setting_is_auto_with_nothing_saved_and_has_no_environment_variable() -> None:
    spec = app_settings.SPECS["processor"]
    assert spec.env is None and spec.default == "auto"
    assert spec.choices == ("auto", "nvidia", "cpu")


def test_the_choices_on_a_host_with_a_gpu() -> None:
    info = processor.info_of("auto", processor.parse(processor.record_of(GPU)))
    assert [(c.value, c.label, c.available) for c in info.choices] == [
        ("auto", "Automatic", True),
        ("nvidia", "NVIDIA GPU (GeForce RTX 3070)", True),
        ("cpu", "CPU", True),
    ]
    assert (info.effective, info.error, info.gpu_name) == (
        "NVIDIA GPU (GeForce RTX 3070)",
        None,
        "GeForce RTX 3070",
    )


def test_on_a_host_without_a_usable_gpu_only_the_cpu_is_offered() -> None:
    info = processor.info_of("auto", processor.parse(processor.record_of(NO_GPU)))
    offered = {c.value: c.available for c in info.choices}
    assert offered == {"auto": True, "nvidia": False, "cpu": True}
    assert info.effective == "CPU" and info.gpu_name is None
    chosen = processor.info_of("nvidia", processor.parse(processor.record_of(NO_GPU)))
    assert chosen.effective is None
    assert chosen.error == NO_GPU["nvidia"].reason


def test_before_any_worker_reported_nothing_is_claimed() -> None:
    info = processor.info_of("auto", None)
    assert not info.reported and info.effective is None and info.error is None
    assert {c.value: c.available for c in info.choices}["nvidia"] is False


def test_a_record_this_code_cannot_read_is_none_and_unknown_backends_are_left_out() -> None:
    assert processor.parse("nonsense") is None
    found = processor.parse({"backends": {"openvino": {"usable": True}, "cpu": {"usable": True}}})
    assert found is not None and list(found.backends) == ["cpu"] and found.checked_at is None


@pytest.mark.db
async def test_the_worker_records_and_the_page_reads(session: AsyncSession) -> None:
    assert await processor.recorded(session) is None
    await processor.record_detection(session, NO_GPU)
    await processor.record_detection(session, GPU)
    found = await processor.recorded(session)
    assert found is not None and found.backends == GPU
    await app_settings.save(session, {"processor": "cpu"})
    info = await processor.info(session)
    assert (info.value, info.effective) == ("cpu", "CPU")


@pytest.mark.db
async def test_the_detection_row_is_not_a_setting(session: AsyncSession) -> None:
    await processor.record_detection(session, GPU)
    values = await app_settings.read_all(session)
    assert processor.DETECTION_KEY not in values and values["processor"] == "auto"


@pytest.mark.db
async def test_a_stored_choice_this_code_refuses_falls_back_to_auto(
    session: AsyncSession,
) -> None:
    await app_settings.save(session, {"processor": "cpu"})
    await session.execute(
        update(AppSetting).where(AppSetting.key == "processor").values(value="openvino")
    )
    await session.commit()
    assert await processor.choice(session) == "auto"
