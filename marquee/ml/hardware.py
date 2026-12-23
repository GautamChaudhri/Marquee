"""How the engine's models and its text reader run in this process: the thin layer over the
active compute backend (:mod:`marquee.ml.backends`).

Every ONNX model (CLIP, DINOv2, the face and person detectors) gets its session from
:func:`create_onnx_session`, so all of them run on the same backend. The performance
defaults (CLIP batch, text-reader processes and their threads) are the backend's where the
engine's settings leave them at 0.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import onnxruntime as ort

from marquee.config import pipeline_settings, settings
from marquee.logging import PlainMessageError
from marquee.ml import backends
from marquee.ml.backends import Backend
from marquee.ml.model_manifest import ModelFileMissingError
from marquee.ml.native_log import quiet_onnx_runtime

logger = logging.getLogger(__name__)

# PaddlePaddle's default GPU allocator pre-reserves a large fraction of the card (7.65 GB
# reserved with 93 MB in use was seen on an 8 GB card), which starves a second Paddle
# process. ``auto_growth`` allocates on demand. It must be set before paddle is imported;
# this module is imported early and again in each spawned text-reader process.
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
# PaddleX reads its model cache folder once, when it is first imported. Point it at the data
# directory so the OCR weights live with every other model.
os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(settings.ocr_models_dir))

OCR_MAX_WORKERS = 16
"""An explicit ``OCR_WORKERS`` above this is taken as this (a guard against typos)."""


class MeasurementError(PlainMessageError, RuntimeError):
    """A model gave no usable measurement of a poster."""

    def __init__(self, detail: str) -> None:
        super().__init__("Poster measurement failed", detail)


def active_backend() -> Backend:
    """The backend this process runs on (:func:`marquee.ml.backends.active`)."""
    return backends.active()


def create_onnx_session(model_path: str | Path) -> ort.InferenceSession:
    """An ONNX Runtime session for ``model_path`` on the active backend."""
    path = Path(model_path)
    if not path.exists():
        raise ModelFileMissingError(path.stem, path)
    backend = active_backend()
    providers = backend.onnx_providers()
    quiet_onnx_runtime()
    session = ort.InferenceSession(str(path), providers=providers)
    # ONNX Runtime moves to the next provider by itself, and its own warning is not shown.
    wanted = providers[0] if isinstance(providers[0], str) else providers[0][0]
    active = session.get_providers()[0]
    if active != wanted:
        logger.warning("ONNX | %s runs on %s: %s did not start", path.name, active, wanted)
    logger.info("ONNX session for %s: providers=%s", path.name, session.get_providers())
    return session


def effective_clip_batch_size() -> int:
    """``CLIP_BATCH_SIZE``, or the active backend's default when it is 0."""
    configured = pipeline_settings.CLIP_BATCH_SIZE
    if configured > 0:
        return configured
    return active_backend().clip_batch_size()


def _cpu_count() -> int:
    return os.cpu_count() or 4


def auto_ocr_workers() -> int:
    """The text-reader processes the active backend runs when ``OCR_WORKERS`` is 0."""
    return active_backend().ocr_plan(_cpu_count()).workers


def effective_ocr_workers() -> int:
    """``OCR_WORKERS``, or the active backend's default when it is 0."""
    configured = pipeline_settings.OCR_WORKERS
    if configured > 0:
        return min(configured, OCR_MAX_WORKERS)
    return auto_ocr_workers()


def effective_ocr_omp_threads(workers: int) -> int:
    """Threads per text-reader process: the active backend's for its own process count,
    else so that processes x threads is about the core count."""
    plan = active_backend().ocr_plan(_cpu_count())
    if workers == plan.workers:
        return plan.threads
    return max(1, _cpu_count() // max(workers, 1))
