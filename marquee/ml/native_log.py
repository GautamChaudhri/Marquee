"""Keep what the engine's libraries print about themselves out of Marquee's log.

ONNX Runtime and PaddlePaddle write to the error stream past Python's logging: in colour, or
in a form of their own, and about nothing a person running Marquee can act on. Only lines
known to say nothing are dropped, or a library's level is raised to errors; an error from
either library still shows.
"""

from __future__ import annotations

import os
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_THREAD_NOTES = (
    "WARNING: OMP_NUM_THREADS set to ",
    "PLEASE USE OMP_NUM_THREADS WISELY.",
)
"""What Paddle prints on import when it may use more than one thread, as Marquee tells it to."""


class _WithoutThreadNotes:
    """An error stream that leaves out Paddle's thread notes and passes on everything else.

    A log handler Paddle makes while it is imported keeps this stream for good, so it must
    go on writing to the real one afterwards.
    """

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._dropped = False

    def write(self, text: str) -> int:
        if text.startswith(_THREAD_NOTES):
            self._dropped = not text.endswith("\n")
            return len(text)
        if self._dropped and text == "\n":  # ``print`` writes a line's end on its own
            self._dropped = False
            return len(text)
        self._dropped = False
        return self._stream.write(text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


@contextmanager
def importing_paddle() -> Iterator[None]:
    """Around the first import of PaddlePaddle in a process.

    Its C++ code then logs errors only (it reads the level once, when first imported), its
    advice to install a compiler cache is ignored, and its thread notes are left out.
    """
    os.environ.setdefault("GLOG_minloglevel", "2")
    warnings.filterwarnings("ignore", message="No ccache found")
    before = sys.stderr
    sys.stderr = _WithoutThreadNotes(before)
    try:
        yield
    finally:
        sys.stderr = before


def quiet_onnx_runtime() -> None:
    """ONNX Runtime logs errors only, for every session made from now on."""
    import onnxruntime as ort

    ort.set_default_logger_severity(3)
