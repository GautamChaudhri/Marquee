from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from marquee.logging import detail_of
from marquee.ml.artifact_codec import unicode_array, unicode_scalar
from marquee.ml.embedding import create_onnx_session
from marquee.ml.taste_store import NumpyTasteStore, TasteProfileError


def _profile(path: Path, model: str = "clip-vit-b-32") -> Path:
    rows = np.eye(3, 512, dtype=np.float32)
    np.savez(
        path,
        model_name=unicode_scalar(model),
        embeddings=rows,
        centroid_emb=rows.mean(axis=0),
        poster_names=unicode_array(["a.png", "b.png", "c.png"]),
    )
    return path


def test_a_missing_profile_says_what_to_do_and_keeps_its_path_for_the_log(tmp_path: Path) -> None:
    store = NumpyTasteStore(tmp_path / "gone.npz", expected_model_name="clip-vit-b-32")
    with pytest.raises(FileNotFoundError) as missing:
        _ = store.size
    assert str(missing.value) == "Taste profile missing. Build it on the Taste page."
    assert str(tmp_path) in detail_of(missing.value)


def test_a_profile_of_another_model_or_without_detail_rows_is_refused(tmp_path: Path) -> None:
    path = _profile(tmp_path / "profile.npz")
    other = NumpyTasteStore(path, expected_model_name="clip-vit-l-14")
    with pytest.raises(TasteProfileError) as refused:
        _ = other.size
    assert str(refused.value) == (
        "The taste profile was made with another model. Rebuild it on the Taste page."
    )
    store = NumpyTasteStore(path, expected_model_name="clip-vit-b-32")
    with pytest.raises(TasteProfileError) as incomplete:
        store.dino_style_score(np.zeros(384, dtype=np.float32))
    assert str(incomplete.value) == "Taste profile incomplete. Rebuild it on the Taste page."


def test_a_missing_model_file_is_named_without_its_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as missing:
        create_onnx_session(tmp_path / "clip.onnx")
    assert str(missing.value) == "Model file missing (CLIP). Restart the Marquee container."
