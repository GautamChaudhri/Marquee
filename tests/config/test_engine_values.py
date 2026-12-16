"""The engine values a job sets reach the text reader's spawned worker processes."""

from __future__ import annotations

import multiprocessing
import os

import pytest

from marquee.config import pipeline as config_pipeline
from marquee.config.pipeline import (
    ENGINE_FIELDS,
    apply_engine_values,
    engine_values,
    pipeline_settings,
    pipeline_with,
    starting_pipeline_settings,
)


def _read_back(queue) -> None:
    # A spawned process imports the config afresh, as an OCR worker does.
    from marquee.config.pipeline import pipeline_settings

    queue.put({name: getattr(pipeline_settings, name) for name in ENGINE_FIELDS})


def _spawned_values() -> dict[str, object]:
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    process = context.Process(target=_read_back, args=(queue,))
    process.start()
    try:
        return queue.get(timeout=60)
    finally:
        process.join(timeout=60)


CHANGED = {
    "SCORER": "weighted",
    "WEIGHT_KNN_SIM": 0.31,
    "WEIGHT_OFFICIAL_FAMILY": 0.07,
    "GATE_MIN_WIDTH": 1000,
    "GATE_MIN_AESTHETIC": 5.0,
    "GATE_MIN_AESTHETIC_RESCUED": 3.0,
    "STACK_SIM_THRESHOLD": 0.9,
    "OCR_SMALL_COPY_RETRY": not starting_pipeline_settings.OCR_SMALL_COPY_RETRY,
    "OCR_SECOND_READ_RULE": not starting_pipeline_settings.OCR_SECOND_READ_RULE,
    "OCR_TITLE_PIECE_RULE": not starting_pipeline_settings.OCR_TITLE_PIECE_RULE,
}


def test_the_values_reach_a_spawned_worker_process():
    apply_engine_values(CHANGED)
    seen = _spawned_values()
    for name, value in CHANGED.items():
        assert seen[name] == value, name
    assert seen == engine_values(pipeline_settings)


def test_the_object_the_engine_holds_is_changed_in_place():
    held = config_pipeline.pipeline_settings
    returned = apply_engine_values({"GATE_MIN_WIDTH": 1500})
    assert returned is held
    assert held.GATE_MIN_WIDTH == 1500


def test_each_job_states_the_full_set_so_nothing_leaks_into_the_next():
    apply_engine_values(CHANGED)
    apply_engine_values({"WEIGHT_AESTHETIC": 0.2})
    expected = {**engine_values(starting_pipeline_settings), "WEIGHT_AESTHETIC": 0.2}
    assert engine_values(pipeline_settings) == expected
    assert _spawned_values() == expected


def test_nothing_given_is_the_starting_values_exactly():
    apply_engine_values(CHANGED)
    apply_engine_values({})
    assert engine_values(pipeline_settings) == engine_values(starting_pipeline_settings)
    assert _spawned_values() == engine_values(starting_pipeline_settings)


def test_the_starting_values_are_a_copy_a_job_does_not_change():
    before = engine_values(starting_pipeline_settings)
    apply_engine_values(CHANGED)
    assert engine_values(starting_pipeline_settings) == before
    assert starting_pipeline_settings is not pipeline_settings


def test_an_unknown_field_or_a_refused_value_changes_nothing():
    before = engine_values(pipeline_settings)
    with pytest.raises(ValueError, match="AI_MODEL"):
        apply_engine_values({"AI_MODEL": "other"})
    with pytest.raises(ValueError):
        apply_engine_values({"SCORER": "sometimes"})
    with pytest.raises(ValueError):
        apply_engine_values(dict.fromkeys(config_pipeline.ENGINE_WEIGHT_FIELDS, 0.0))
    assert engine_values(pipeline_settings) == before


def test_pipeline_with_leaves_this_process_alone():
    before = engine_values(pipeline_settings)
    copy = pipeline_with({"GATE_MIN_WIDTH": 2000, "WEIGHT_KNN_SIM": 0.4})
    assert copy.GATE_MIN_WIDTH == 2000
    assert copy.scorer_weights["knn_sim"] == 0.4
    assert engine_values(pipeline_settings) == before
    assert os.environ.get("GATE_MIN_WIDTH") != "2000"


def test_the_archive_reports_the_aesthetic_rescue_values():
    apply_engine_values({"GATE_MIN_AESTHETIC_RESCUED": 3.5})
    gates = pipeline_settings.snapshot()["gates"]
    assert gates["min_aesthetic_rescued"] == 3.5
    assert gates["aesthetic_rescue_knn"] == pipeline_settings.GATE_AESTHETIC_RESCUE_KNN
