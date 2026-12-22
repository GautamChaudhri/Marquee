"""The trainer runs in the worker too, so what it says goes through the log, never past it."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from marquee.taste import trainer


def test_building_a_profile_prints_nothing_past_the_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    for name in ("a", "b", "c"):
        Image.new("RGB", (8, 12), "red").save(tmp_path / f"{name}.png")
    (tmp_path / "broken.png").write_bytes(b"not an image")
    vectors = np.eye(3, 4, dtype=np.float32)
    encoder = type("Encoder", (), {"encode_batch": lambda self, images: vectors[: len(images)]})()
    monkeypatch.setattr(trainer.logger, "handlers", [])  # one a command's test left behind
    with caplog.at_level(logging.INFO, logger="marquee.taste.trainer"):
        embeddings, kept = trainer.extract_embeddings(
            sorted(tmp_path.iterdir()), encoder, label="positives"
        )
        trainer.log_diagnostics(
            embeddings,
            [path.name for path in kept],
            k=2,
            neg_embeddings=vectors[:2],
            calib_names=["aesthetic"],
            calib_values=np.ones((1, 3), dtype=np.float32),
            dino_self_knn=np.array([0.1, 0.2, 0.3]),
        )
    assert capfd.readouterr() == ("", "")
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warned[0].startswith("TASTE | skipped broken.png: ")
    said = " ".join(r.getMessage() for r in caplog.records)
    assert "profile of 3 posters" in said and "calibration bands: 0 active" in said


def test_the_command_run_by_hand_still_prints_what_the_trainer_finds(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee import cli

    monkeypatch.setattr(trainer.logger, "handlers", [])
    monkeypatch.setattr(trainer.logger, "level", trainer.logger.level)
    cli._show_trainer_lines()
    trainer.logger.info("TASTE | profile of 3 posters")
    trainer.logger.info("Taste calibration exemplar 1/3 complete")
    assert capsys.readouterr().out == "TASTE | profile of 3 posters\n"
