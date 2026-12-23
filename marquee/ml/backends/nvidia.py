"""The NVIDIA backend: ONNX Runtime's ``CUDAExecutionProvider`` and PaddlePaddle on ``gpu:0``.

Usable when this build can drive a card (ONNX Runtime has the CUDA provider and the
PaddlePaddle wheel is the CUDA build, as in the ``nvidia`` extra) and the driver shows at
least one NVIDIA GPU. Finding that out loads no CUDA context, so the worker and the doctor
can ask it at any time; whether the card then really works is the doctor's to prove.
"""

from __future__ import annotations

import ctypes
import logging
import os
from functools import lru_cache
from pathlib import Path

from marquee.config import settings
from marquee.host_metrics import gpu_inventory
from marquee.ml.backends.base import (
    Backend,
    BackendCheck,
    CheckStatus,
    Detection,
    OcrPlan,
    SessionProvider,
)

logger = logging.getLogger(__name__)

CLIP_BATCH = 32
"""CLIP and DINOv2 images per ONNX run on the GPU."""
OCR_MAX_WORKERS = 3
"""Each text-reader process holds its own copy of the reader in the card's memory; three
fit an 8 GB card beside the models."""
KERNEL_CACHE_NEAR_LIMIT = 0.9
"""A kernel cache this full of the driver's limit is reported as a warning."""

_CUDA_LIBRARIES = (
    "cuda_runtime/lib/libcudart.so.*",
    "cublas/lib/libcublasLt.so.*",
    "cublas/lib/libcublas.so.*",
    "cudnn/lib/libcudnn.so.*",
    "cufft/lib/libcufft.so.*",
    "curand/lib/libcurand.so.*",
)


def _onnx_has_cuda() -> bool:
    import onnxruntime as ort

    return "CUDAExecutionProvider" in ort.get_available_providers()


@lru_cache(maxsize=1)
def paddle_gpu_build() -> bool:
    """Whether the installed PaddlePaddle wheel is the CUDA build, read from its metadata
    (importing Paddle costs seconds)."""
    try:
        from importlib.metadata import distributions

        return any(
            (dist.metadata["Name"] or "").lower() == "paddlepaddle-gpu" for dist in distributions()
        )
    except Exception as exc:  # noqa: BLE001 - a metadata read must never break a page
        logger.debug("Could not read Paddle distribution metadata: %s", exc)
        return False


@lru_cache(maxsize=1)
def preload_cuda_libraries() -> bool:
    """Load the CUDA libraries of the ``nvidia-*-cu12`` wheels, globally.

    ONNX Runtime's CUDA build does not bundle CUDA: it opens cuBLAS and cuDNN by name when a
    session starts, and the loader never looks inside site-packages, where the wheels keep
    them. Loading them first with ``RTLD_GLOBAL`` makes them found.
    """
    try:
        import nvidia  # the namespace package every nvidia-*-cu12 wheel adds to
    except ImportError:
        return False
    loaded = False
    for package_root in nvidia.__path__:
        for pattern in _CUDA_LIBRARIES:
            for library in sorted(Path(package_root).glob(pattern)):
                try:
                    ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL)
                    loaded = True
                except OSError:  # a missing dependency: ONNX Runtime says which
                    logger.debug("Could not preload %s", library)
    if loaded:
        logger.info("Preloaded CUDA libraries from the nvidia wheels")
    return loaded


def _size(n: float) -> str:
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{int(n)} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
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


def check_kernel_cache() -> tuple[CheckStatus, str]:
    """The kernels the CUDA driver compiled for this card, against the driver's limit."""
    cache = settings.cuda_kernel_cache_dir
    limit = settings.cuda_kernel_cache_limit
    if not cache.is_dir():
        return (
            "PASS",
            f"{cache} is empty; the first GPU work compiles kernels for this card, "
            "which makes the first run about four times slower",
        )
    try:
        size = _tree_size(cache)
    except OSError as exc:
        return "WARN", f"cannot measure {cache}: {type(exc).__name__}"
    used = f"{cache}: {_size(size)} of a {_size(limit)} limit"
    if size >= limit * KERNEL_CACHE_NEAR_LIMIT:
        return (
            "WARN",
            f"{used}; past the limit the driver evicts kernels and runs slow down while it "
            "compiles them again (CUDA_CACHE_MAXSIZE raises it, to 4 GiB at most)",
        )
    return "PASS", used


NO_GPU_BUILD = "No GPU support in this installation"


class NvidiaBackend(Backend):
    name = "nvidia"
    label = "NVIDIA GPU"
    uses_gpu = True

    def detect(self) -> Detection:
        if not _onnx_has_cuda():
            logger.info("This build's ONNX Runtime has no CUDA provider")
            return Detection(False, None, NO_GPU_BUILD)
        if not paddle_gpu_build():
            logger.info("This build's PaddlePaddle is not the CUDA build")
            return Detection(False, None, NO_GPU_BUILD)
        gpus = gpu_inventory()
        if not gpus:
            return Detection(False, None, "No NVIDIA GPU found")
        names = ", ".join(str(gpu["name"]) for gpu in gpus)
        first = str(gpus[0]["name"]).removeprefix("NVIDIA ")
        return Detection(True, first, f"found {names}")

    def prepare(self) -> None:
        preload_cuda_libraries()

    def onnx_providers(self) -> list[SessionProvider]:
        # ONNX Runtime places on the CPU only the few nodes CUDA has no kernel for.
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]

    def paddle_device(self) -> str:
        return "gpu:0"

    def clip_batch_size(self) -> int:
        return CLIP_BATCH

    def ocr_plan(self, cpu_count: int) -> OcrPlan:
        workers = max(1, min(OCR_MAX_WORKERS, cpu_count // 4))
        return OcrPlan(workers=workers, threads=max(1, cpu_count // workers))

    def doctor_checks(self) -> dict[str, BackendCheck]:
        return {"CUDA kernel cache": check_kernel_cache}
