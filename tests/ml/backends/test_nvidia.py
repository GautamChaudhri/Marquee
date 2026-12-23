from __future__ import annotations

import logging
from pathlib import Path

import pytest

from marquee.ml.backends import nvidia

RTX = {"index": 0, "name": "NVIDIA GeForce RTX 3070", "vram_total": 8, "vram_free": 7}


def _host(monkeypatch: pytest.MonkeyPatch, *, onnx: bool, paddle: bool, gpus: list) -> None:
    monkeypatch.setattr(nvidia, "_onnx_has_cuda", lambda: onnx)
    monkeypatch.setattr(nvidia, "paddle_gpu_build", lambda: paddle)
    monkeypatch.setattr(nvidia, "gpu_inventory", lambda: gpus)


def test_usable_with_the_cuda_builds_and_a_card(monkeypatch: pytest.MonkeyPatch) -> None:
    _host(monkeypatch, onnx=True, paddle=True, gpus=[RTX])
    found = nvidia.NvidiaBackend().detect()
    assert found.usable and found.device_name == "GeForce RTX 3070"
    assert nvidia.NvidiaBackend().display_name(found) == "NVIDIA GPU (GeForce RTX 3070)"


@pytest.mark.parametrize(
    ("onnx", "paddle", "gpus", "reason", "logged"),
    [
        (
            False,
            True,
            [RTX],
            "No GPU support in this installation",
            "ONNX Runtime has no CUDA provider",
        ),
        (
            True,
            False,
            [RTX],
            "No GPU support in this installation",
            "PaddlePaddle is not the CUDA build",
        ),
        (True, True, [], "No NVIDIA GPU found", ""),
    ],
)
def test_not_usable_says_why(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    onnx: bool,
    paddle: bool,
    gpus: list,
    reason: str,
    logged: str,
) -> None:
    caplog.set_level(logging.INFO)
    _host(monkeypatch, onnx=onnx, paddle=paddle, gpus=gpus)
    found = nvidia.NvidiaBackend().detect()
    assert not found.usable and found.device_name is None and reason in found.reason
    assert logged in caplog.text


def test_the_kernel_cache_against_its_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "cuda-jit"
    monkeypatch.setattr(nvidia.settings, "CUDA_CACHE_PATH", cache)
    monkeypatch.setattr(nvidia.settings, "CUDA_CACHE_MAXSIZE", 10_000)
    status, detail = nvidia.check_kernel_cache()
    assert status == "PASS" and "first run about four times slower" in detail
    (cache / "sm_86").mkdir(parents=True)
    (cache / "sm_86" / "kernel").write_bytes(b"x" * 2048)
    assert nvidia.check_kernel_cache() == ("PASS", f"{cache}: 2.0 KiB of a 9.8 KiB limit")
    (cache / "index").write_bytes(b"x" * 7000)
    status, detail = nvidia.check_kernel_cache()
    assert status == "WARN" and "evicts kernels" in detail


@pytest.mark.gpu
def test_this_host_s_gpu_is_found_and_both_runtimes_can_use_it() -> None:
    """On a machine with a CUDA GPU and the nvidia extra: detection agrees with the runtimes."""
    import onnxruntime as ort

    from marquee.pipeline.ocr_filter import _paddle_cuda_probe

    found = nvidia.NvidiaBackend().detect()
    if not found.usable:
        pytest.skip(f"no usable NVIDIA GPU here: {found.reason}")
    assert found.device_name
    assert "CUDAExecutionProvider" in ort.get_available_providers()
    usable, diagnostic = _paddle_cuda_probe(allow_import=True)
    assert usable, diagnostic
