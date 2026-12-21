"""What a compute backend declares: how it is found, how the models and the text reader run
on it, its performance defaults, and its own doctor checks.

A backend is one kind of processor the engine can run on (an NVIDIA GPU, the CPU). Adding
one is a new module beside this one, an entry in :mod:`marquee.ml.backends.registry`, an
extra in ``pyproject.toml``, and an image; nothing in the engine changes. The ONNX side and
the text reader are declared apart, because a backend may run the models on its device and
the text reader on the CPU.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

CheckStatus = Literal["PASS", "WARN", "FAIL"]

SessionProvider = str | tuple[str, dict[str, Any]]
"""One entry of ONNX Runtime's ``providers`` list: a name, or a name with its options."""


@dataclass(frozen=True)
class Detection:
    """Whether a backend can run on this host, and what it found."""

    usable: bool
    device_name: str | None
    """The device as the owner knows it (``GeForce RTX 3070``); ``None`` when none was
    found."""
    reason: str
    """Why it is usable or not, in words, for the doctor and the Settings page."""

    def as_record(self) -> dict[str, Any]:
        return {"usable": self.usable, "device_name": self.device_name, "reason": self.reason}


@dataclass(frozen=True)
class OcrPlan:
    """How many text-reader processes run, and the threads each one uses."""

    workers: int
    threads: int


BackendCheck = Callable[[], tuple[CheckStatus, str]]
"""A doctor check of a backend's own: its status and one line of detail."""


class Backend(ABC):
    """One processor the engine can run on."""

    name: str
    """The value of the Processor setting that picks it (``nvidia``, ``cpu``)."""
    label: str
    """What the Settings page and the doctor call it (``NVIDIA GPU``, ``CPU``)."""
    uses_gpu: bool
    """Whether its models run on a graphics card (the job class stays ``gpu`` either way)."""

    @abstractmethod
    def detect(self) -> Detection:
        """Whether it can run here. Cheap: it never loads a model or a device context."""

    def prepare(self) -> None:  # noqa: B027 - a backend with nothing to prepare keeps it
        """Anything the process must do before its first ONNX session (load libraries)."""

    @abstractmethod
    def onnx_providers(self) -> list[SessionProvider]:
        """ONNX Runtime's providers for every model, in order, with their options."""

    @abstractmethod
    def paddle_device(self) -> str:
        """The PaddlePaddle device the text reader runs on (``gpu:0``, ``cpu``)."""

    @abstractmethod
    def clip_batch_size(self) -> int:
        """CLIP (and DINOv2) images per ONNX run when ``CLIP_BATCH_SIZE`` is 0."""

    @abstractmethod
    def ocr_plan(self, cpu_count: int) -> OcrPlan:
        """Text-reader processes and threads each when ``OCR_WORKERS`` is 0."""

    def doctor_checks(self) -> dict[str, BackendCheck]:
        """Its own checks, by the row name the doctor shows. None by default."""
        return {}

    def display_name(self, detection: Detection) -> str:
        """``NVIDIA GPU (GeForce RTX 3070)``; the label alone when no device was named."""
        if detection.device_name:
            return f"{self.label} ({detection.device_name})"
        return self.label
