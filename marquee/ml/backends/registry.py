"""The backends Marquee supports, the Processor setting's choices, and the one this process
runs on.

``auto`` is the first usable backend in :data:`AUTO_ORDER`, so a host with a usable NVIDIA
GPU uses it and any other host the CPU. A named backend that is not usable here is an
error, never a silent fall-back: the owner chose it.

A process runs on one backend for its whole life. The worker's GPU child is started on the
backend its job needs (:func:`activate`), and the worker replaces the child when a later job
needs another. A process that never activated one (a command, a test) uses ``auto``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from marquee.ml.backends.base import Backend, Detection
from marquee.ml.backends.cpu import CpuBackend
from marquee.ml.backends.nvidia import NvidiaBackend

logger = logging.getLogger(__name__)

BACKENDS: dict[str, Backend] = {
    backend.name: backend for backend in (NvidiaBackend(), CpuBackend())
}
"""Every supported backend by its setting value."""
AUTO = "auto"
PROCESSOR_CHOICES: tuple[str, ...] = (AUTO, *BACKENDS)
"""The Processor setting's values: ``auto``, then each backend."""
AUTO_ORDER: tuple[str, ...] = ("nvidia", "cpu")
"""What ``auto`` tries, in order. The CPU is last and always usable."""


class BackendUnavailableError(RuntimeError):
    """The Processor setting names a backend this host cannot run; the message is written for
    the page."""

    plain_message = True


_active: Backend | None = None


def get(name: str) -> Backend:
    try:
        return BACKENDS[name]
    except KeyError:
        raise ValueError(
            f"unknown processor {name!r}; one of {', '.join(PROCESSOR_CHOICES)}"
        ) from None


def detect_all() -> dict[str, Detection]:
    """Every backend's detection, by name."""
    return {name: backend.detect() for name, backend in BACKENDS.items()}


def resolve(choice: str, detections: dict[str, Detection] | None = None) -> Backend:
    """The backend the Processor setting ``choice`` means on this host.

    ``detections`` (from :func:`detect_all`, perhaps another process's) saves detecting
    again; a backend it leaves out is detected here.
    """
    found = dict(detections or {})

    def detection(name: str) -> Detection:
        if name not in found:
            found[name] = BACKENDS[name].detect()
        return found[name]

    if choice == AUTO:
        for name in AUTO_ORDER:
            if detection(name).usable:
                return BACKENDS[name]
        raise AssertionError("the CPU backend is always usable")
    backend = get(choice)
    seen = detection(choice)
    if not seen.usable:
        raise BackendUnavailableError(f"{backend.label} is chosen but not usable ({seen.reason})")
    return backend


@dataclass(frozen=True)
class Selection:
    """What the Processor setting chose and the backend it gives here. When the chosen
    backend is not usable, ``backend`` is the CPU (so that checks can still run) and
    ``error`` says why; a job must not run on it."""

    choice: str
    backend: Backend
    error: str | None = None

    @property
    def described(self) -> str:
        """``Automatic: NVIDIA GPU``, ``CPU``: the setting and what it gave, for a line."""
        if self.choice == AUTO:
            return f"Automatic: {self.backend.label}"
        return get(self.choice).label


def select(choice: str, detections: dict[str, Detection] | None = None) -> Selection:
    """:func:`resolve`, never raising: an unusable choice is a selection with its error."""
    try:
        return Selection(choice, resolve(choice, detections))
    except BackendUnavailableError as exc:
        return Selection(choice, BACKENDS["cpu"], str(exc))


def activate(name: str) -> Backend:
    """Run this process on backend ``name`` from now on."""
    global _active
    backend = get(name)
    backend.prepare()
    _active = backend
    logger.info("Processor: %s", backend.label)
    return backend


def active() -> Backend:
    """The backend this process runs on; ``auto``'s, the first time, if none was activated."""
    if _active is None:
        return activate(resolve(AUTO).name)
    return _active


def reset() -> None:
    """Forget the active backend (tests)."""
    global _active
    _active = None
