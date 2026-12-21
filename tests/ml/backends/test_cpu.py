from __future__ import annotations

from pathlib import Path

from marquee.ml.backends import cpu


def test_the_cpu_is_always_usable_and_named(tmp_path: Path) -> None:
    info = tmp_path / "cpuinfo"
    info.write_text("processor\t: 0\nmodel name\t: AMD Ryzen 5 7600\n", encoding="ascii")
    assert cpu._cpu_model.__wrapped__(info) == "AMD Ryzen 5 7600"
    assert cpu._cpu_model.__wrapped__(tmp_path / "missing") is None
    assert cpu.CpuBackend().detect().usable


def test_the_reader_processes_share_the_cores() -> None:
    backend = cpu.CpuBackend()
    for cores in (1, 2, 4, 8, 14, 32, 64):
        plan = backend.ocr_plan(cores)
        assert 1 <= plan.workers <= cpu.OCR_MAX_WORKERS
        assert plan.workers * plan.threads <= max(cores, plan.workers)
