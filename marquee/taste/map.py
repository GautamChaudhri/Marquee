"""The taste map's layout: every poster in the profile placed by likeness, in 2D and in 3D.

Pure: no database, no settings, no web. :func:`lay_out` takes the profile's embeddings
(liked rows, then disliked ones), one key per row, and optionally the previous map, and
returns for every row a 2D and a 3D position, a group, and its nearest rows.

The rules:

- **Fewer than** :data:`MIN_ROWS` **rows:** no map (:class:`TooFewRowsError`). Below
  :data:`UMAP_MIN_ROWS` the layout is PCA by SVD; from there UMAP, with a fixed seed. If the
  UMAP fit raises or gives a value that is not finite, the layout falls back to PCA and
  says why.
- **Two fits, tied together.** 2D and 3D are fitted separately, each centred and scaled so
  its largest absolute coordinate is 1. The 3D is then turned (rotation and mirror only)
  and scaled so its first two axes face the 2D as closely as they can (so its largest
  coordinate is near 1, not exactly 1), which is what makes the 2D/3D switch one smooth
  move. The depth axis's sign follows the previous map over
  shared rows when there is one, and otherwise puts the row deepest from the screen in front.
- **The map keeps its shape between rebuilds.** When at least half of the rows are in the
  previous map, the 2D fit starts from the previous 2D positions (a new row from the mean
  of its five nearest placed rows by cosine), runs a gentler optimisation
  (:data:`WARM_LEARNING_RATE`, :data:`WARM_EPOCHS`) so it does not re-flow the start, and the
  result is turned to face the previous 2D over the shared rows.
- **Groups** (from :data:`GROUP_MIN_ROWS` rows): Ward linkage on the normalised embeddings;
  every row gets one, numbered by size, largest first. Below that, every group is -1.
- **Nearest:** each row's :data:`NEAREST` nearest other rows by cosine, with the
  similarities.
- Deterministic, and finite: a NaN or infinity anywhere raises :class:`LayoutError`.

UMAP and scikit-learn are imported only inside the functions that use them: they are slow
to import, and UMAP compiles on first use. Whoever calls this sets ``NUMBA_CACHE_DIR`` first.
"""

from __future__ import annotations

import logging
import math
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from marquee.logging import PlainMessageError, detail_of

logger = logging.getLogger(__name__)

MIN_ROWS = 5
UMAP_MIN_ROWS = 20
GROUP_MIN_ROWS = 12
NEAREST = 8
SEED = 42
START_NEIGHBOURS = 5

# A fit that starts from the previous map runs a gentler optimisation: at UMAP's full learning
# rate and epochs it re-flows the start and the map moves about a sixth of its width per
# rebuild; gently, it moves about a twentieth and stays as accurate as a fresh fit.
WARM_LEARNING_RATE = 0.05
WARM_EPOCHS = 100

METHOD_UMAP = "umap"
METHOD_PCA = "pca"

Fit = Callable[[np.ndarray, int, "np.ndarray | None"], np.ndarray]
"""``fit(embeddings, n_components, start)``: a layout with one row per embedding. ``start``
is the starting positions, or ``None`` for the method's own start."""


NOT_VALID = "Poster measurements not valid. Rebuild the taste profile."


class LayoutError(PlainMessageError, ValueError):
    """The layout cannot be made from this input; the message says why."""


class TooFewRowsError(LayoutError):
    """Fewer rows than a map needs."""


def too_few(rows: int) -> str:
    """Why a taste profile of this many posters has no map."""
    return f"Posters in the taste profile: {rows} · Minimum for a map: {MIN_ROWS}"


@dataclass(frozen=True)
class Previous:
    """The map this one may start from: its rows' keys and positions."""

    keys: Sequence[str]
    pos2: np.ndarray
    pos3: np.ndarray


@dataclass(frozen=True)
class Layout:
    method: str
    fallback: str | None
    """Why the layout is PCA when UMAP was asked for, else ``None``."""
    started_from_previous: bool
    pos2: np.ndarray
    """(n, 2) float64, largest absolute coordinate 1."""
    pos3: np.ndarray
    """(n, 3) float64; its first two axes face ``pos2``."""
    groups: np.ndarray
    """(n,) int64: 0 is the largest group; -1 everywhere when there are no groups."""
    nearest: np.ndarray
    """(n, k) int64: the rows nearest each row, nearest first; never the row itself."""
    nearest_similarity: np.ndarray
    """(n, k) float64: their cosine similarities."""


def normalise(embeddings: np.ndarray) -> np.ndarray:
    """Rows scaled to length 1, as float64. A zero or non-finite row is an error."""
    x = np.asarray(embeddings, dtype=np.float64)
    if x.ndim != 2:
        raise LayoutError(NOT_VALID, f"embeddings must be a 2-D array, not {x.shape}")
    if not np.isfinite(x).all():
        raise LayoutError(NOT_VALID, "an embedding holds a NaN or an infinity")
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    if (norms == 0).any():
        raise LayoutError(NOT_VALID, "an embedding is all zeros")
    return x / norms


def _unit_scale(y: np.ndarray) -> np.ndarray:
    """Centred, largest absolute coordinate 1."""
    y = y - y.mean(axis=0)
    peak = float(np.abs(y).max())
    return y / peak if peak > 0 else y


def pca_fit(x: np.ndarray, n_components: int, start: np.ndarray | None = None) -> np.ndarray:
    """PCA by SVD, with each component's sign fixed (its largest loading positive)."""
    centred = x - x.mean(axis=0)
    _u, _s, vt = np.linalg.svd(centred, full_matrices=False)
    vt = vt[:n_components]
    signs = np.sign(vt[np.arange(len(vt)), np.argmax(np.abs(vt), axis=1)])
    signs[signs == 0] = 1.0
    y = centred @ (vt * signs[:, None]).T
    if y.shape[1] < n_components:  # fewer independent rows than components
        y = np.pad(y, ((0, 0), (0, n_components - y.shape[1])))
    return y


def umap_fit(x: np.ndarray, n_components: int, start: np.ndarray | None = None) -> np.ndarray:
    """UMAP with the map's settings and seed; ``start`` replaces UMAP's spectral start, and a
    fit from a start is the gentler one (``WARM_LEARNING_RATE``, ``WARM_EPOCHS``)."""
    import umap

    gentle = {} if start is None else {"learning_rate": WARM_LEARNING_RATE, "n_epochs": WARM_EPOCHS}
    with warnings.catch_warnings():
        # A fixed seed makes UMAP run on one thread, and it says so every time.
        warnings.simplefilter("ignore")
        y = umap.UMAP(
            n_components=n_components,
            n_neighbors=min(15, len(x) - 1),
            min_dist=0.1,
            metric="cosine",
            random_state=SEED,
            init="spectral" if start is None else np.asarray(start, dtype=np.float32),
            **gentle,
        ).fit_transform(x)
    y = np.asarray(y, dtype=np.float64)
    if not np.isfinite(y).all():
        raise LayoutError(NOT_VALID, "the UMAP layout holds a NaN or an infinity")
    return y


def _procrustes(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    """The orthogonal turn ``r`` (rotation or mirror) that brings ``source @ r`` closest to
    ``target``, both centred."""
    u, _singular, vt = np.linalg.svd(source.T @ target)
    return u @ vt


def _cosine_neighbours(x: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    similarity = x @ x.T
    n = len(x)
    np.fill_diagonal(similarity, -np.inf)
    index = np.arange(n)
    nearest = np.empty((n, k), dtype=np.int64)
    values = np.empty((n, k), dtype=np.float64)
    for i in range(n):
        # Most similar first; equal similarities by row index, so the order is fixed.
        order = np.lexsort((index, -similarity[i]))[:k]
        nearest[i] = order
        values[i] = similarity[i, order]
    return nearest, np.clip(values, -1.0, 1.0)


def _start_2d(
    x: np.ndarray, keys: Sequence[str], previous: Previous
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """The 2D fit's start from the previous map, the rows in it, and their old places; or
    ``None`` when fewer than half the rows are in it."""
    where = {key: i for i, key in enumerate(previous.keys)}
    shared = np.asarray([i for i, key in enumerate(keys) if key in where], dtype=np.int64)
    if len(shared) * 2 < len(keys) or len(shared) == 0:
        return None
    old = np.asarray([where[keys[i]] for i in shared], dtype=np.int64)
    pos2 = np.asarray(previous.pos2, dtype=np.float64)
    start = np.zeros((len(keys), 2))
    start[shared] = pos2[old]
    known = set(shared.tolist())
    for i in range(len(keys)):
        if i in known:
            continue
        similarity = x[shared] @ x[i]
        nearest = shared[np.lexsort((shared, -similarity))[:START_NEIGHBOURS]]
        start[i] = start[nearest].mean(axis=0)
    return start, shared, pos2[old]


def _groups(x: np.ndarray) -> np.ndarray:
    n = len(x)
    if n < GROUP_MIN_ROWS:
        return np.full(n, -1, dtype=np.int64)
    from sklearn.cluster import AgglomerativeClustering

    k = min(8, max(3, round(math.sqrt(n / 2))))
    labels = AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(x)
    # Largest first; equal sizes by their smallest row index.
    order = sorted(range(k), key=lambda g: (-int((labels == g).sum()), int(np.argmax(labels == g))))
    renumber = {old: new for new, old in enumerate(order)}
    return np.asarray([renumber[int(label)] for label in labels], dtype=np.int64)


def _depth_sign(pos3: np.ndarray, keys: Sequence[str], previous: Previous | None) -> float:
    if previous is not None:
        where = {key: i for i, key in enumerate(previous.keys)}
        pairs = [(i, where[key]) for i, key in enumerate(keys) if key in where]
        if pairs:
            mine = pos3[[i for i, _ in pairs], 2]
            theirs = np.asarray(previous.pos3, dtype=np.float64)[[j for _, j in pairs], 2]
            agreement = float(mine @ theirs)
            if agreement != 0:
                return 1.0 if agreement > 0 else -1.0
    deepest = int(np.argmax(np.abs(pos3[:, 2])))  # the first of equals
    return -1.0 if pos3[deepest, 2] < 0 else 1.0


def lay_out(
    embeddings: np.ndarray,
    keys: Sequence[str],
    previous: Previous | None = None,
    *,
    fit: Fit = umap_fit,
) -> Layout:
    """The map of these rows. ``keys`` name the rows across maps (the previous map is
    matched by them); ``fit`` is UMAP unless a test replaces it."""
    x = normalise(embeddings)
    n = len(x)
    if len(keys) != n:
        raise LayoutError(NOT_VALID, f"{len(keys)} keys for {n} rows")
    if len(set(keys)) != n:
        raise LayoutError(NOT_VALID, "two rows share a key")
    if n < MIN_ROWS:
        raise TooFewRowsError(too_few(n))

    method, fallback, started = METHOD_PCA, None, False
    start = _start_2d(x, keys, previous) if previous is not None else None
    if n >= UMAP_MIN_ROWS:
        try:
            raw2 = fit(x, 2, None if start is None else start[0])
            raw3 = fit(x, 3, None)
            if not (np.isfinite(raw2).all() and np.isfinite(raw3).all()):
                raise LayoutError(NOT_VALID, "the fit gave a NaN or an infinity")
            method, started = METHOD_UMAP, start is not None
        except Exception as exc:  # any failure inside the fit falls back to PCA
            lines = (detail_of(exc) or str(exc)).strip().splitlines()
            fallback = f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__
            fallback = fallback[:300]
            logger.warning("MAP | the UMAP fit failed (%s); laying out with PCA", fallback)
    if method == METHOD_PCA:
        raw2, raw3 = pca_fit(x, 2), pca_fit(x, 3)

    pos2 = _unit_scale(np.asarray(raw2, dtype=np.float64))
    if started and start is not None:
        _, shared, old = start
        turn = _procrustes(pos2[shared] - pos2[shared].mean(0), old - old.mean(0))
        pos2 = _unit_scale(pos2 @ turn)

    pos3 = _unit_scale(np.asarray(raw3, dtype=np.float64))
    pos3 = pos3 @ _procrustes(pos3, np.column_stack([pos2, np.zeros(n)]))
    # Scaled so its first two axes sit on the 2D as closely as they can (least squares over
    # those two axes only: the depth is not the 2D's to match).
    flat = float((pos3[:, :2] ** 2).sum())
    if flat > 0:
        pos3 = pos3 * (float((pos3[:, :2] * pos2).sum()) / flat)
    pos3[:, 2] *= _depth_sign(pos3, keys, previous)

    nearest, similarity = _cosine_neighbours(x, min(NEAREST, n - 1))
    layout = Layout(
        method=method,
        fallback=fallback,
        started_from_previous=started,
        pos2=pos2,
        pos3=pos3,
        groups=_groups(x),
        nearest=nearest,
        nearest_similarity=similarity,
    )
    for name in ("pos2", "pos3", "nearest_similarity"):
        if not np.isfinite(getattr(layout, name)).all():
            raise LayoutError(NOT_VALID, f"the layout's {name} holds a NaN or an infinity")
    return layout
