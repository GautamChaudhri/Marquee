"""Compute backends: the processors the engine runs on (an NVIDIA GPU, the CPU)."""

from __future__ import annotations

from marquee.ml.backends.base import Backend, Detection, OcrPlan
from marquee.ml.backends.registry import (
    AUTO,
    BACKENDS,
    PROCESSOR_CHOICES,
    BackendUnavailableError,
    Selection,
    activate,
    active,
    detect_all,
    get,
    resolve,
    select,
)

__all__ = [
    "AUTO",
    "BACKENDS",
    "PROCESSOR_CHOICES",
    "Backend",
    "BackendUnavailableError",
    "Detection",
    "OcrPlan",
    "Selection",
    "activate",
    "active",
    "detect_all",
    "get",
    "resolve",
    "select",
]
