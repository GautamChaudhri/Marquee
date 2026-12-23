"""The taste map's layout: sizes, determinism, finiteness, the facing, the kept shape, groups,
and nearest rows. Most tests stub the fit; the few that run real UMAP share one compile."""

from __future__ import annotations

import subprocess
import sys
import textwrap

import numpy as np
import pytest

from marquee.taste import map as taste_map


def _clumps(rows: int, clumps: int = 4, seed: int = 3, dim: int = 512) -> np.ndarray:
    """Rows around a few centres, so the layout has something to find."""
    rng = np.random.default_rng(seed)
    centres = rng.standard_normal((clumps, dim))
    which = np.arange(rows) % clumps
    return centres[which] + rng.standard_normal((rows, dim)) * 0.6


def _keys(rows: int, prefix: str = "pos") -> list[str]:
    return [f"{prefix}:{i:064x}" for i in range(rows)]


def _stub(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
    """A fit with no dependency: the first PCA axes, so tests of everything around the fit
    run fast."""
    return taste_map.pca_fit(x, n)


def _median_move(before: np.ndarray, after: np.ndarray) -> float:
    """Median distance a row moved, as a share of the map's width."""
    width = float(np.ptp(before, axis=0).max())
    return float(np.median(np.linalg.norm(after - before, axis=1)) / width)


def test_fewer_than_five_rows_is_no_map() -> None:
    with pytest.raises(taste_map.TooFewRowsError):
        taste_map.lay_out(_clumps(4), _keys(4))


@pytest.mark.parametrize("rows", [5, 11])
def test_a_small_profile_is_laid_out_by_pca_with_no_groups(rows: int) -> None:
    def never(*_: object) -> np.ndarray:
        raise AssertionError("UMAP is not used below 20 rows")

    layout = taste_map.lay_out(_clumps(rows), _keys(rows), fit=never)
    assert layout.method == taste_map.METHOD_PCA
    assert layout.fallback is None
    assert layout.pos2.shape == (rows, 2) and layout.pos3.shape == (rows, 3)
    assert (layout.groups == -1).all()
    assert layout.nearest.shape == (rows, min(8, rows - 1))


def test_twelve_to_nineteen_rows_are_pca_with_groups() -> None:
    layout = taste_map.lay_out(_clumps(15), _keys(15))
    assert layout.method == taste_map.METHOD_PCA
    assert set(layout.groups.tolist()) == {0, 1, 2}  # k = max(3, round(sqrt(7.5)))


def test_twenty_rows_or_more_use_the_fit() -> None:
    calls: list[tuple[int, bool]] = []

    def fit(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
        calls.append((n, start is not None))
        return taste_map.pca_fit(x, n)

    layout = taste_map.lay_out(_clumps(40), _keys(40), fit=fit)
    assert layout.method == taste_map.METHOD_UMAP
    assert calls == [(2, False), (3, False)]


def test_a_fit_that_raises_falls_back_to_pca_and_says_why() -> None:
    def broken(*_: object) -> np.ndarray:
        raise RuntimeError("numba could not compile\nsecond line")

    layout = taste_map.lay_out(_clumps(30), _keys(30), fit=broken)
    assert layout.method == taste_map.METHOD_PCA
    assert layout.fallback == "RuntimeError: numba could not compile"
    assert np.isfinite(layout.pos2).all()


def test_a_fit_that_returns_nan_never_reaches_the_output() -> None:
    def nan(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
        out = taste_map.pca_fit(x, n)
        out[0, 0] = np.nan
        return out

    layout = taste_map.lay_out(_clumps(30), _keys(30), fit=nan)
    assert layout.method == taste_map.METHOD_PCA
    assert layout.fallback == "LayoutError: the fit gave a NaN or an infinity"
    assert np.isfinite(layout.pos2).all() and np.isfinite(layout.pos3).all()


def test_bad_input_is_refused() -> None:
    rows = _clumps(10)
    rows[2, 5] = np.inf
    with pytest.raises(taste_map.LayoutError, match="NaN or an infinity"):
        taste_map.lay_out(rows, _keys(10))
    with pytest.raises(
        taste_map.LayoutError,
        match=r"^Poster measurements not valid. Rebuild the taste profile.\n.*all zeros",
    ):
        taste_map.lay_out(np.zeros((6, 8)), _keys(6))
    with pytest.raises(taste_map.LayoutError, match="share a key"):
        taste_map.lay_out(_clumps(6), ["a"] * 6)
    with pytest.raises(taste_map.LayoutError, match="keys for"):
        taste_map.lay_out(_clumps(6), _keys(5))


def test_both_layouts_are_centred_and_scaled_and_the_3d_faces_the_2d() -> None:
    rng = np.random.default_rng(1)
    flat = rng.standard_normal((40, 2))
    flat -= flat.mean(axis=0)
    depth = rng.standard_normal(40) * 0.3
    depth -= flat @ np.linalg.lstsq(flat, depth, rcond=None)[0] + depth.mean()
    turn, _ = np.linalg.qr(rng.standard_normal((3, 3)))

    def fit(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
        # The 3D is the 2D with a little depth, turned about at random and mirrored.
        return flat if n == 2 else np.column_stack([flat, depth]) @ turn * 5.0

    layout = taste_map.lay_out(_clumps(40), _keys(40), fit=fit)
    assert np.abs(layout.pos2).max() == pytest.approx(1.0)
    assert np.allclose(layout.pos2.mean(axis=0), 0.0, atol=1e-12)
    assert np.allclose(layout.pos3.mean(axis=0), 0.0, atol=1e-12)
    # Turned back, the 3D's first two axes are the 2D exactly.
    assert np.allclose(layout.pos3[:, :2], layout.pos2, atol=1e-9)


def test_the_depth_is_never_mirrored_by_chance() -> None:
    first = taste_map.lay_out(_clumps(30), _keys(30), fit=_stub)
    deepest = int(np.argmax(np.abs(first.pos3[:, 2])))
    assert first.pos3[deepest, 2] > 0
    # Against a previous map whose depth runs the other way, the new map follows it.
    flipped = first.pos3 * np.asarray([1.0, 1.0, -1.0])
    previous = taste_map.Previous(_keys(30), first.pos2, flipped)
    again = taste_map.lay_out(_clumps(30), _keys(30), previous, fit=_stub)
    assert np.allclose(again.pos3, flipped)


def test_groups_cover_every_row_numbered_by_size() -> None:
    rows = 72
    layout = taste_map.lay_out(_clumps(rows, clumps=6), _keys(rows), fit=_stub)
    groups = layout.groups
    assert (groups >= 0).all()
    k = min(8, max(3, round(np.sqrt(rows / 2))))
    assert sorted(set(groups.tolist())) == list(range(k))
    sizes = np.bincount(groups)
    assert (np.diff(sizes) <= 0).all()


def test_nearest_never_lists_the_row_itself_and_runs_most_similar_first() -> None:
    x = _clumps(30)
    layout = taste_map.lay_out(x, _keys(30), fit=_stub)
    unit = x / np.linalg.norm(x, axis=1, keepdims=True)
    for i, (row, sims) in enumerate(zip(layout.nearest, layout.nearest_similarity, strict=True)):
        assert i not in row.tolist()
        assert len(set(row.tolist())) == 8
        assert (np.diff(sims) <= 1e-12).all()
        assert np.allclose(sims, unit[row] @ unit[i])
        others = np.delete(unit @ unit[i], [i, *row.tolist()])
        assert others.max() <= sims.min() + 1e-12


def test_a_previous_map_sharing_fewer_than_half_the_rows_is_not_a_start() -> None:
    starts: list[np.ndarray | None] = []

    def fit(x: np.ndarray, n: int, start: np.ndarray | None) -> np.ndarray:
        if n == 2:
            starts.append(start)
        return taste_map.pca_fit(x, n)

    first = taste_map.lay_out(_clumps(30), _keys(30), fit=fit)
    previous = taste_map.Previous(_keys(30)[:14], first.pos2[:14], first.pos3[:14])
    layout = taste_map.lay_out(_clumps(30), _keys(30), previous, fit=fit)
    assert layout.started_from_previous is False
    assert starts[-1] is None
    previous = taste_map.Previous(_keys(30)[:15], first.pos2[:15], first.pos3[:15])
    layout = taste_map.lay_out(_clumps(30), _keys(30), previous, fit=fit)
    assert layout.started_from_previous is True
    start = starts[-1]
    assert start is not None and np.allclose(start[:15], first.pos2[:15])


# Real UMAP from here: numba compiles once per process, then each fit is a fraction of a second.


def _sheet(rows: int, seed: int = 5) -> np.ndarray:
    """Rows on a bent sheet: two hidden dimensions in 512, which 2D and 3D both unfold."""
    rng = np.random.default_rng(seed)
    hidden = rng.uniform(-1, 1, (rows, 2))
    straight, bent = rng.standard_normal((2, 512)), rng.standard_normal((2, 512))
    noise = rng.standard_normal((rows, 512)) * 0.2
    return hidden @ straight * 3 + np.cos(hidden * 2) @ bent + noise + rng.standard_normal(512) * 5


def test_real_umap_is_finite_and_faces_its_2d() -> None:
    layout = taste_map.lay_out(_sheet(80), _keys(80))
    assert layout.method == taste_map.METHOD_UMAP and layout.fallback is None
    for array in (layout.pos2, layout.pos3, layout.nearest_similarity):
        assert np.isfinite(array).all()
    assert _median_move(layout.pos2, layout.pos3[:, :2]) < 0.2


def test_real_umap_keeps_its_shape_when_rows_are_added() -> None:
    x = _clumps(64, seed=11)
    keys = _keys(64)
    held = np.arange(56, 64)
    before = taste_map.lay_out(x[:56], keys[:56])
    previous = taste_map.Previous(keys[:56], before.pos2, before.pos3)
    after = taste_map.lay_out(x, keys, previous)
    assert after.started_from_previous is True
    kept = np.setdiff1d(np.arange(64), held)
    assert _median_move(before.pos2, after.pos2[kept]) < 0.15

    # On rows that form a continuum, as the real posters do, the gentler warm fit holds the
    # shape closely (measured 0.054; UMAP's default optimisation moved it 0.098).
    sheet = _sheet(88, seed=7)
    keys = _keys(88)
    before = taste_map.lay_out(sheet[:80], keys[:80])
    previous = taste_map.Previous(keys[:80], before.pos2, before.pos3)
    after = taste_map.lay_out(sheet, keys, previous)
    assert after.started_from_previous is True
    assert _median_move(before.pos2, after.pos2[:80]) < 0.08


def test_a_warm_start_fits_gently(monkeypatch: pytest.MonkeyPatch) -> None:
    import umap

    seen: list[dict] = []

    class Recorder:
        def __init__(self, **kw: object) -> None:
            seen.append(kw)

        def fit_transform(self, x: np.ndarray) -> np.ndarray:
            return taste_map.pca_fit(x, int(seen[-1]["n_components"]))  # type: ignore[call-overload]

    monkeypatch.setattr(umap, "UMAP", Recorder)
    taste_map.umap_fit(_clumps(30), 2, None)
    taste_map.umap_fit(_clumps(30), 2, np.zeros((30, 2)))
    assert "learning_rate" not in seen[0] and "n_epochs" not in seen[0]
    assert seen[1]["learning_rate"] == taste_map.WARM_LEARNING_RATE == 0.05
    assert seen[1]["n_epochs"] == taste_map.WARM_EPOCHS == 100


_DETERMINISM = textwrap.dedent(
    """
    import hashlib, sys
    import numpy as np
    from marquee.taste import map as taste_map
    rng = np.random.default_rng(3)
    centres = rng.standard_normal((4, 512))
    x = centres[np.arange(48) % 4] + rng.standard_normal((48, 512)) * 0.6
    keys = [f"pos:{i}" for i in range(48)]
    layout = taste_map.lay_out(x, keys)
    # And a warm-started, gently fitted map that adds rows to the first.
    y = np.vstack([x, centres[np.arange(6) % 4] + rng.standard_normal((6, 512)) * 0.6])
    previous = taste_map.Previous(keys, layout.pos2, layout.pos3)
    warm = taste_map.lay_out(y, keys + [f"pos:{i}" for i in range(48, 54)], previous)
    assert warm.started_from_previous
    digest = hashlib.sha256()
    for array in (layout.pos2, layout.pos3, layout.groups, layout.nearest,
                  layout.nearest_similarity, warm.pos2, warm.pos3):
        digest.update(np.ascontiguousarray(array).tobytes())
    sys.stdout.write(layout.method + " " + digest.hexdigest())
    """
)


def test_real_umap_gives_byte_identical_coordinates_in_two_processes() -> None:
    outputs = [
        subprocess.run(
            [sys.executable, "-c", _DETERMINISM],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        ).stdout.strip()
        for _ in range(2)
    ]
    assert outputs[0].startswith("umap ")
    assert outputs[0] == outputs[1]
