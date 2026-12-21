from __future__ import annotations

import pytest

from marquee.ml import backends
from marquee.ml.backends import Detection, registry


def _found(*, gpu: bool) -> dict[str, Detection]:
    return {
        "nvidia": Detection(gpu, "GeForce RTX 3070" if gpu else None, "found" if gpu else "none"),
        "cpu": Detection(True, None, "always"),
    }


@pytest.fixture(autouse=True)
def _nothing_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "_active", None)


def test_only_the_nvidia_gpu_and_the_cpu_are_supported() -> None:
    assert backends.PROCESSOR_CHOICES == ("auto", "nvidia", "cpu")
    assert set(backends.BACKENDS) == {"nvidia", "cpu"}


@pytest.mark.parametrize(
    "retired", ["openvino", "openvino-cpu", "intel", "coreml", "apple", "tensorrt", "cuda"]
)
def test_the_retired_tiers_and_aliases_are_gone(retired: str) -> None:
    with pytest.raises(ValueError, match="unknown processor"):
        backends.resolve(retired, _found(gpu=True))


def test_the_old_tier_api_is_gone() -> None:
    from marquee.ml import hardware

    for name in ("detect_hardware", "HardwareProfile", "choose_execution_providers"):
        assert not hasattr(hardware, name)


def test_auto_is_the_gpu_when_usable_else_the_cpu() -> None:
    assert backends.resolve("auto", _found(gpu=True)).name == "nvidia"
    assert backends.resolve("auto", _found(gpu=False)).name == "cpu"


def test_a_named_backend_is_used_as_chosen() -> None:
    assert backends.resolve("cpu", _found(gpu=True)).name == "cpu"
    assert backends.resolve("nvidia", _found(gpu=True)).name == "nvidia"


def test_a_chosen_gpu_that_is_not_usable_is_an_error_never_a_quiet_cpu() -> None:
    with pytest.raises(backends.BackendUnavailableError, match="NVIDIA GPU is chosen"):
        backends.resolve("nvidia", _found(gpu=False))
    selection = backends.select("nvidia", _found(gpu=False))
    assert selection.backend.name == "cpu"
    assert selection.error is not None and "none" in selection.error


def test_a_selection_says_what_the_choice_gave() -> None:
    assert backends.select("auto", _found(gpu=True)).described == "Automatic: NVIDIA GPU"
    assert backends.select("auto", _found(gpu=False)).described == "Automatic: CPU"
    assert backends.select("cpu", _found(gpu=True)).described == "CPU"


def test_a_process_runs_on_auto_until_one_is_activated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "detect_all", lambda: _found(gpu=False))
    monkeypatch.setattr(backends.get("nvidia"), "detect", lambda: _found(gpu=False)["nvidia"])
    assert backends.active().name == "cpu"
    backends.activate("nvidia")
    assert backends.active().name == "nvidia"


def test_each_backend_declares_its_own_devices_and_defaults() -> None:
    nvidia, cpu = backends.get("nvidia"), backends.get("cpu")
    assert nvidia.onnx_providers()[0] == "CUDAExecutionProvider"
    assert cpu.onnx_providers() == ["CPUExecutionProvider"]
    assert (nvidia.paddle_device(), cpu.paddle_device()) == ("gpu:0", "cpu")
    assert nvidia.uses_gpu and not cpu.uses_gpu
    for backend in (nvidia, cpu):
        plan = backend.ocr_plan(14)
        assert plan.workers >= 1 and plan.threads >= 1
        assert backend.clip_batch_size() >= 1
    assert list(nvidia.doctor_checks()) == ["CUDA kernel cache"]
    assert cpu.doctor_checks() == {}
