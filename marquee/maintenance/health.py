"""The engine's checks of `marquee doctor`, where both the doctor and the worker's
health-check job can reach them (``marquee.jobs`` may not import the doctor).

ONNX Runtime, the GPU, the text reader, and the active backend's own checks (the CUDA kernel
cache for the NVIDIA GPU). They judge the processor the Processor setting chose
(:func:`use_processor`): a backend the owner chose, or ``auto`` found, passes when the
engine runs on it, the CPU included; a chosen GPU that is not usable fails. The doctor runs
them in its own process; the Settings page's health check runs them as a job in the
worker's GPU child, never in the API process, which in Docker has no GPU.
"""

from __future__ import annotations

import contextvars
import importlib
import logging
import time
import warnings
from dataclasses import asdict, dataclass
from typing import Any, Literal

from marquee.config import pipeline_settings, settings
from marquee.logging import with_detail
from marquee.ml import backends
from marquee.ml.backends import Selection

Status = Literal["PASS", "WARN", "FAIL"]

CLIP_PROBE_BATCH = 8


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
    text = with_detail(exc).strip()
    message = text.splitlines()[0] if text else ""
    return _scrub(f"{type(exc).__name__}: {message}" if message else type(exc).__name__)


_selection: contextvars.ContextVar[Selection | None] = contextvars.ContextVar(
    "_health_selection", default=None
)


def use_processor(choice: str, detections: dict[str, Any] | None = None) -> Selection:
    """Judge the checks against the Processor setting ``choice``, and run this process on
    the backend it gives (the CPU when the chosen one is not usable)."""
    selection = backends.select(choice, detections)
    backends.activate(selection.backend.name)
    _selection.set(selection)
    return selection


def _processor() -> Selection:
    found = _selection.get()
    if found is None:
        found = use_processor(backends.AUTO)
    return found


def _size(n: float) -> str:
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{int(n)} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    raise AssertionError


def _provider_name(entry: Any) -> str:
    return entry if isinstance(entry, str) else entry[0]


def check_onnx_runtime() -> CheckResult:
    selection = _processor()
    try:
        import numpy as np
        import onnxruntime as ort

        from marquee.ml import hardware
        from marquee.ml.embedding import CLIPImageEncoder

        ort.set_default_logger_severity(3)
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
    status, detail = provider_verdict(selection, active)
    return CheckResult("ONNX Runtime", status, f"{detail}; {ran}")


def provider_verdict(selection: Selection, active: str) -> tuple[Status, str]:
    """What ONNX Runtime running on ``active`` means for the processor ``selection``."""
    if selection.error is not None:
        return "FAIL", f"{selection.error}; {active} ran the check instead"
    expected = _provider_name(selection.backend.onnx_providers()[0])
    if active != expected:
        return "FAIL", f"{active} is active, not {expected} (Processor: {selection.described})"
    return "PASS", f"{active} active (Processor: {selection.described})"


def _nvidia_gpus() -> list[dict[str, object]]:
    from marquee.host_metrics import gpu_inventory

    return gpu_inventory()


def check_gpu() -> CheckResult:
    """The NVIDIA GPUs the driver shows. None found is information on a host that runs on
    the CPU, and a failure only when the Processor setting chose the GPU."""
    selection = _processor()
    gpus = _nvidia_gpus()
    if not gpus:
        if selection.choice == "nvidia":
            return CheckResult(
                "GPU", "FAIL", "none found; the Processor setting chooses the NVIDIA GPU"
            )
        return CheckResult("GPU", "PASS", f"none found; Processor: {selection.described}")
    described = ", ".join(
        f"{gpu['name']} ({int(gpu['vram_total']) / 1024**3:.1f} GiB, "
        f"{int(gpu['vram_free']) / 1024**3:.1f} GiB free)"
        for gpu in gpus
    )
    return CheckResult("GPU", "PASS", described)


def check_ocr() -> CheckResult:
    selection = _processor()
    device = selection.backend.paddle_device()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # ocr_filter imports marquee.ml.hardware, which points PaddleX at the data
            # directory's model folder; that must happen before paddleocr is imported.
            from marquee.ml.native_log import importing_paddle
            from marquee.pipeline import ocr_filter

            with importing_paddle():
                paddle = importlib.import_module("paddle")
                paddleocr = importlib.import_module("paddleocr")

            # Importing paddleocr sets up PaddleX's own logger, which narrates every
            # model load; only its errors belong in the doctor's output.
            logging.getLogger("paddlex").setLevel(logging.ERROR)
            ocr_filter._load_ocr(device)
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("OCR", "FAIL", f"PaddleOCR cannot load on {device}: {_error_text(exc)}")

    versions = f"paddlepaddle {paddle.__version__}, paddleocr {paddleocr.__version__}"
    status, detail = ocr_verdict(selection, device)
    return CheckResult("OCR", status, f"{detail}; {versions}")


def ocr_verdict(selection: Selection, device: str) -> tuple[Status, str]:
    """What PaddleOCR loading on ``device`` means for the processor ``selection``."""
    if selection.error is not None:
        return "FAIL", f"{selection.error}; PaddleOCR loaded on {device} instead"
    return "PASS", f"PaddleOCR loaded on {device} (Processor: {selection.described})"


def check_backend() -> list[CheckResult]:
    """The active backend's own checks (the CUDA kernel cache for the NVIDIA GPU; none for
    the CPU)."""
    results = []
    for name, check in _processor().backend.doctor_checks().items():
        try:
            status, detail = check()
        except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
            status, detail = "FAIL", f"check crashed: {_error_text(exc)}"
        results.append(CheckResult(name, status, _scrub(detail)))
    return results


GPU_CHECKS = (check_onnx_runtime, check_gpu, check_ocr, check_backend)
"""The engine's checks, in the doctor's order. :func:`check_backend` gives a list."""


def run_gpu_checks(choice: str = backends.AUTO) -> list[dict[str, Any]]:
    """Every check of :data:`GPU_CHECKS` judged against the Processor setting ``choice``,
    each caught, as JSON-able rows."""
    use_processor(choice)
    results: list[CheckResult] = []
    for check in GPU_CHECKS:
        try:
            found = check()
            results.extend(found if isinstance(found, list) else [found])
        except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
            results.append(
                CheckResult(check.__name__, "FAIL", f"check crashed: {_error_text(exc)}")
            )
    return [asdict(result) for result in results]
