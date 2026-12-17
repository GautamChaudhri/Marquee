"""The checks of `marquee doctor` that touch CUDA, where both the doctor and the worker's
health-check job can reach them (``marquee.jobs`` may not import the doctor).

ONNX Runtime, the GPU, the text reader, and the CUDA kernel cache. The doctor runs them in
its own process as before; the Settings page's health check runs them as a job in the
worker's GPU child, never in the API process, which in Docker has no GPU and would hold GPU
memory for as long as it runs.
"""

from __future__ import annotations

import logging
import os
import time
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from marquee.config import pipeline_settings, settings

Status = Literal["PASS", "WARN", "FAIL"]

CLIP_PROBE_BATCH = 8
# A kernel cache this full of the driver's limit is reported as a warning.
CUDA_CACHE_NEAR_LIMIT = 0.9


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


def _scrub(text: str) -> str:
    """``text`` with every configured secret (passwords, tokens, keys) blanked out."""
    for value in settings.secret_values():
        text = text.replace(value, "***")
    return text


def _error_text(exc: BaseException) -> str:
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return _scrub(f"{type(exc).__name__}: {message}" if message else type(exc).__name__)


def _on_cpu_status() -> Status:
    """Engine work on the CPU: a warning in development, a failure in production, where
    Marquee runs on an NVIDIA GPU only."""
    return "FAIL" if settings.production else "WARN"


def check_onnx_runtime() -> CheckResult:
    try:
        import numpy as np
        import onnxruntime as ort

        from marquee.ml import hardware
        from marquee.ml.embedding import CLIPImageEncoder

        ort.set_default_logger_severity(3)
        requested = hardware.resolve_provider_request(pipeline_settings.EXECUTION_PROVIDER)
        session = hardware.create_onnx_session(pipeline_settings.CLIP_MODEL_PATH)
        active = session.get_providers()[0]
        # Through the engine's own entry point, which loops when the export has a
        # fixed batch size of one.
        encoder = CLIPImageEncoder(pipeline_settings.CLIP_MODEL_PATH, session=session)
        rng = np.random.default_rng(0)
        images = [
            rng.standard_normal((1, 3, 224, 224)).astype(np.float32)
            for _ in range(CLIP_PROBE_BATCH)
        ]
        encoder.encode_batch(images)  # warm-up
        start = time.perf_counter()
        vectors = encoder.encode_batch(images)
        elapsed_ms = (time.perf_counter() - start) * 1000
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("ONNX Runtime", "FAIL", f"cannot run CLIP: {_error_text(exc)}")

    if vectors.shape != (CLIP_PROBE_BATCH, 512) or not np.all(np.isfinite(vectors)):
        return CheckResult("ONNX Runtime", "FAIL", f"CLIP returned shape {vectors.shape}")
    ran = f"CLIP batch of {CLIP_PROBE_BATCH} in {elapsed_ms:.1f} ms; onnxruntime {ort.__version__}"
    status, detail = _provider_verdict(requested, active)
    return CheckResult("ONNX Runtime", status, f"{detail}; {ran}")


def _provider_verdict(requested: str | None, active: str) -> tuple[Status, str]:
    """What ONNX Runtime running on ``active`` means, when ``requested`` was asked for
    (``None``: EXECUTION_PROVIDER=auto)."""
    if active in ("CUDAExecutionProvider", "TensorrtExecutionProvider"):
        return "PASS", f"{active} active"
    if settings.production:
        return "FAIL", f"{active} is active, not CUDA; in production inference runs on the GPU"
    if requested is None:
        return _on_cpu_status(), f"fell back to {active} with EXECUTION_PROVIDER=auto"
    if requested == active:
        return "PASS", f"{active} active as requested"
    return "FAIL", f"{requested} requested but {active} is active"


def _nvidia_gpus() -> list[dict[str, object]]:
    from marquee.host_metrics import gpu_inventory

    return gpu_inventory()


def check_gpu() -> CheckResult:
    gpus = _nvidia_gpus()
    if not gpus:
        needed = "; production needs one" if settings.production else ""
        return CheckResult(
            "GPU", _on_cpu_status(), f"NVML unavailable or no NVIDIA GPU visible{needed}"
        )
    described = ", ".join(
        f"{gpu['name']} ({int(gpu['vram_total']) / 1024**3:.1f} GiB, "
        f"{int(gpu['vram_free']) / 1024**3:.1f} GiB free)"
        for gpu in gpus
    )
    return CheckResult("GPU", "PASS", described)


def check_ocr() -> CheckResult:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # ocr_filter imports marquee.ml.hardware, which points PaddleX at the data
            # directory's model folder; that must happen before paddleocr is imported.
            from marquee.pipeline import ocr_filter

            cuda_ok, diagnostic = ocr_filter._paddle_cuda_probe(allow_import=True)
            device = ocr_filter._resolve_ocr_device(
                paddle_cuda_available=cuda_ok, cuda_diagnostic=diagnostic
            )
            import paddle
            import paddleocr

            # Importing paddleocr sets up PaddleX's own logger, which narrates every
            # model load; only its errors belong in the doctor's output.
            logging.getLogger("paddlex").setLevel(logging.ERROR)
            ocr_filter._load_ocr()
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("OCR", "FAIL", f"PaddleOCR cannot load: {_error_text(exc)}")

    versions = f"paddlepaddle {paddle.__version__}, paddleocr {paddleocr.__version__}"
    reason = "OCR_DEVICE=cpu" if pipeline_settings.OCR_DEVICE == "cpu" else diagnostic
    status, detail = _ocr_verdict(device, bool(_nvidia_gpus()), reason)
    return CheckResult("OCR", status, f"{detail}; {versions}")


def _ocr_verdict(device: str, gpu_visible: bool, reason: str | None) -> tuple[Status, str]:
    """What PaddleOCR loading on ``device`` means; ``reason`` says why it is the CPU."""
    if device != "cpu":
        return "PASS", f"PaddleOCR loaded on {device}"
    why = f" ({reason})" if reason else ""
    if settings.production:
        return "FAIL", f"PaddleOCR loaded on CPU{why}; in production OCR runs on the GPU"
    if gpu_visible:
        return _on_cpu_status(), f"PaddleOCR loaded on CPU on a CUDA host{why}"
    return "PASS", "PaddleOCR loaded on cpu"


def _size(n: int) -> str:
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    raise AssertionError


def _tree_size(path: Path) -> int:
    total = 0
    for folder, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except FileNotFoundError:  # evicted while we walked
                continue
    return total


def check_cuda_kernel_cache() -> CheckResult:
    """The kernels the CUDA driver compiled for this card, against the driver's limit."""
    name = "CUDA kernel cache"
    cache = settings.cuda_kernel_cache_dir
    limit = settings.cuda_kernel_cache_limit
    if not cache.is_dir():
        return CheckResult(
            name,
            "PASS",
            f"{cache} is empty; the first GPU work compiles kernels for this card, "
            "which makes the first run about four times slower",
        )
    try:
        size = _tree_size(cache)
    except OSError as exc:
        return CheckResult(name, "WARN", f"cannot measure {cache}: {_error_text(exc)}")
    used = f"{cache}: {_size(size)} of a {_size(limit)} limit"
    if size >= limit * CUDA_CACHE_NEAR_LIMIT:
        return CheckResult(
            name,
            "WARN",
            f"{used}; past the limit the driver evicts kernels and runs slow down while it "
            "compiles them again (CUDA_CACHE_MAXSIZE raises it, to 4 GiB at most)",
        )
    return CheckResult(name, "PASS", used)


GPU_CHECKS = (check_onnx_runtime, check_gpu, check_ocr, check_cuda_kernel_cache)
"""The engine's checks, in the doctor's order."""


def run_gpu_checks() -> list[dict[str, Any]]:
    """Every check of :data:`GPU_CHECKS`, each caught, as JSON-able rows."""
    results = []
    for check in GPU_CHECKS:
        try:
            results.append(check())
        except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
            results.append(
                CheckResult(check.__name__, "FAIL", f"check crashed: {_error_text(exc)}")
            )
    return [asdict(result) for result in results]
