"""The checks that touch CUDA, where the doctor and the worker's job both reach them."""

from __future__ import annotations

import pytest

from marquee.maintenance import health


def test_the_four_checks_in_the_doctors_order() -> None:
    assert [check.__name__ for check in health.GPU_CHECKS] == [
        "check_onnx_runtime",
        "check_gpu",
        "check_ocr",
        "check_backend",
    ]


def test_a_check_that_crashes_is_a_failed_row_and_the_rest_still_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> health.CheckResult:
        raise RuntimeError("no card")

    def fine() -> health.CheckResult:
        return health.CheckResult("GPU", "PASS", "a card")

    boom.__name__ = "check_onnx_runtime"

    def several() -> list[health.CheckResult]:
        return [health.CheckResult("CUDA kernel cache", "PASS", "small")]

    monkeypatch.setattr(health, "GPU_CHECKS", (boom, fine, several))
    monkeypatch.setattr(health, "use_processor", lambda choice: None)
    assert health.run_gpu_checks("cpu") == [
        {
            "name": "check_onnx_runtime",
            "status": "FAIL",
            "detail": "check crashed: RuntimeError: no card",
        },
        {"name": "GPU", "status": "PASS", "detail": "a card"},
        {"name": "CUDA kernel cache", "status": "PASS", "detail": "small"},
    ]
