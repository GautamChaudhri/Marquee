"""The CPU backend: ONNX Runtime's ``CPUExecutionProvider`` and PaddlePaddle on ``cpu``.

Always usable, on any x86_64 processor (Intel or AMD, with or without integrated graphics):
it uses nothing vendor-specific. The defaults were measured on a 14-core i5-13600KF
(see the compute-backends report).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from marquee.ml.backends.base import Backend, Detection, OcrPlan, SessionProvider

CLIP_BATCH = 8
"""CLIP and DINOv2 images per ONNX run on the CPU."""
OCR_MAX_WORKERS = 4
"""Text-reader processes at most: each holds its own copy of the reader (about 1 GiB), so
more of them cost memory a 16 GB host does not have, and past this the cores are shared
anyway."""


@lru_cache(maxsize=1)
def _cpu_model(cpuinfo: Path = Path("/proc/cpuinfo")) -> str | None:
    try:
        with cpuinfo.open(encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip() or None
    except OSError:
        return None
    return None


class CpuBackend(Backend):
    name = "cpu"
    label = "CPU"
    uses_gpu = False

    def detect(self) -> Detection:
        return Detection(usable=True, device_name=_cpu_model(), reason="the CPU is always usable")

    def onnx_providers(self) -> list[SessionProvider]:
        return ["CPUExecutionProvider"]

    def paddle_device(self) -> str:
        return "cpu"

    def clip_batch_size(self) -> int:
        return CLIP_BATCH

    def ocr_plan(self, cpu_count: int) -> OcrPlan:
        # Each reader process runs Paddle's threaded kernels: split the cores between them
        # rather than oversubscribe them.
        workers = max(1, min(OCR_MAX_WORKERS, cpu_count // 3))
        return OcrPlan(workers=workers, threads=max(1, cpu_count // workers))
