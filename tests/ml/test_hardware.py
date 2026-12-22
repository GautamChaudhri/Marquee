from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from marquee.config.app import REPO_ROOT


def _paddlex_cache_home(data_dir: Path, **extra_env: str) -> str:
    env = {k: v for k, v in os.environ.items() if k != "PADDLE_PDX_CACHE_HOME"}
    env.update(MARQUEE_ENV_FILE="", DATA_DIR=str(data_dir), **extra_env)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, marquee.ml.hardware; print(os.environ['PADDLE_PDX_CACHE_HOME'])",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip().splitlines()[-1]


def test_paddlex_cache_points_at_the_data_directory(tmp_path: Path) -> None:
    assert _paddlex_cache_home(tmp_path) == str(tmp_path / "models" / "paddlex")


def test_paddlex_cache_respects_an_explicit_setting(tmp_path: Path) -> None:
    explicit = str(tmp_path / "elsewhere")
    assert _paddlex_cache_home(tmp_path, PADDLE_PDX_CACHE_HOME=explicit) == explicit


def test_the_counts_are_the_settings_else_the_active_backends(monkeypatch) -> None:
    from marquee.ml import backends, hardware

    monkeypatch.setattr(backends.registry, "_active", backends.get("nvidia"))
    monkeypatch.setattr("os.cpu_count", lambda: 16)
    monkeypatch.setattr(hardware.pipeline_settings, "OCR_WORKERS", 10)
    assert hardware.effective_ocr_workers() == 10
    monkeypatch.setattr(hardware.pipeline_settings, "OCR_WORKERS", 99)
    assert hardware.effective_ocr_workers() == hardware.OCR_MAX_WORKERS
    monkeypatch.setattr(hardware.pipeline_settings, "OCR_WORKERS", 0)
    assert hardware.effective_ocr_workers() == 3  # NVIDIA: min(3, 16 // 4)
    monkeypatch.setattr(hardware.pipeline_settings, "CLIP_BATCH_SIZE", 0)
    assert hardware.effective_clip_batch_size() == 32
    monkeypatch.setattr(backends.registry, "_active", backends.get("cpu"))
    plan = backends.get("cpu").ocr_plan(16)
    assert hardware.effective_ocr_workers() == plan.workers
    assert hardware.effective_ocr_omp_threads(plan.workers) == plan.threads
    assert hardware.effective_clip_batch_size() == backends.get("cpu").clip_batch_size()
    monkeypatch.setattr(hardware.pipeline_settings, "CLIP_BATCH_SIZE", 4)
    assert hardware.effective_clip_batch_size() == 4


def test_every_session_runs_on_the_active_backend(monkeypatch, tmp_path: Path) -> None:
    from marquee.ml import backends, hardware

    seen: list = []

    class Session:
        def __init__(self, path: str, providers: list) -> None:
            seen.append(providers)

        def get_providers(self) -> list:
            return ["CPUExecutionProvider"]

    model = tmp_path / "m.onnx"
    model.write_bytes(b"")
    monkeypatch.setattr(hardware.ort, "InferenceSession", Session)
    monkeypatch.setattr(backends.registry, "_active", backends.get("cpu"))
    hardware.create_onnx_session(model)
    assert seen == [["CPUExecutionProvider"]]


def test_a_session_that_fell_back_from_the_gpu_says_so(monkeypatch, tmp_path: Path, caplog) -> None:
    from marquee.ml import backends, hardware

    class Session:
        def __init__(self, path: str, providers: list) -> None:
            pass

        def get_providers(self) -> list:
            return ["CPUExecutionProvider"]

    model = tmp_path / "m.onnx"
    model.write_bytes(b"")
    monkeypatch.setattr(hardware.ort, "InferenceSession", Session)
    nvidia = backends.get("nvidia")
    monkeypatch.setattr(backends.registry, "_active", nvidia)
    monkeypatch.setattr(
        type(nvidia), "onnx_providers", lambda self: [("CUDAExecutionProvider", {}), "CPU"]
    )
    with caplog.at_level(logging.WARNING, logger="marquee.ml.hardware"):
        hardware.create_onnx_session(model)
    assert [record.getMessage() for record in caplog.records if record.levelname == "WARNING"] == [
        "ONNX | m.onnx runs on CPUExecutionProvider: CUDAExecutionProvider did not start"
    ]
