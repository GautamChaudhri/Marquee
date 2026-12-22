"""What the engine's libraries print about themselves stays out of the log; errors do not."""

from __future__ import annotations

import io
import logging
import subprocess
import sys
import warnings

import pytest

from marquee.ml.native_log import importing_paddle


def test_paddle_s_notes_are_left_out_and_everything_else_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.delenv("GLOG_minloglevel", raising=False)
    with warnings.catch_warnings():
        with importing_paddle():
            print("WARNING: OMP_NUM_THREADS set to 4, not 1. The computation", file=sys.stderr)
            print("PLEASE USE OMP_NUM_THREADS WISELY.", file=sys.stderr)
            print("WARNING: a library is missing", file=sys.stderr)
            print(file=sys.stderr)
            handler = logging.StreamHandler()  # one Paddle makes keeps the stream it found
        assert sys.stderr is stream
        handler.emit(logging.LogRecord("paddle", 40, "", 0, "it failed", None, None))
        with pytest.warns(UserWarning, match="something else"):
            warnings.warn("something else", stacklevel=1)
    assert stream.getvalue() == "WARNING: a library is missing\n\nit failed\n"


_REAL = """
import warnings
from marquee.ml.native_log import importing_paddle, quiet_onnx_runtime
with importing_paddle():
    import paddle
warnings.warn("another warning")
quiet_onnx_runtime()
import onnxruntime
try:
    onnxruntime.InferenceSession(b"not a model")
except Exception as exc:
    print(type(exc).__name__)
"""


def test_importing_the_real_paddle_with_threads_prints_nothing_of_its_own() -> None:
    pytest.importorskip("paddle")
    import os

    done = subprocess.run(
        [sys.executable, "-c", _REAL],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "OMP_NUM_THREADS": "4"},
    )
    assert done.returncode == 0, done.stderr
    assert "OMP_NUM_THREADS" not in done.stderr and "ccache" not in done.stderr
    assert "another warning" in done.stderr
    assert done.stdout.strip() == "InvalidProtobuf"
