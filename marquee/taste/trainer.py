"""Build the taste exemplar profile: embeddings + calibration distributions.

Beyond the CLIP (and optional negative) embeddings, the trainer now measures
every extended pipeline feature on each positive exemplar and stores the
raw distributions in the profile. Those distributions power
exemplar-calibrated normalization (``calibration.py``): at runtime a
candidate is scored by how typical each of its values is of *your* picks —
darkness, saturation, title size and placement, face/person composition,
illustrated-vs-photo leaning, even the aesthetic band you actually like.

Also stored when available:
  - **DINOv2 embeddings** of all exemplars (and negatives) for the
    ``dino_knn`` second style opinion, plus each exemplar's own k-NN
    similarity to the rest of the set (the empirical normalization range).
  - **Zero-shot axis values** per exemplar (from the CLIP embeddings).

Feature measurement matches the pipeline exactly: classic-CV features are
computed on width-500-standardized images (the pipeline sees w500
downloads), title geometry comes from the same OCR title-box matching, and
faces/persons use the same detectors. OCR is the slow part (~0.3-0.5s per
exemplar); skip it with ``--skip-ocr`` if you don't care about typography
geometry calibration.

Negative exemplars contribute embeddings only — taste bands are built from
what you like, not diluted by what you don't.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFile
from tqdm import tqdm

from marquee.cancellation import raise_if_cancelled
from marquee.config.pipeline import pipeline_settings
from marquee.logging import PlainMessageError
from marquee.ml.aesthetic import AestheticPredictor
from marquee.ml.artifact_codec import (
    save_npz_atomic,
    unicode_array,
    unicode_scalar,
)
from marquee.ml.calibration import (
    CALIB_NAMES_KEY,
    CALIB_VALUES_KEY,
    TasteCalibration,
)
from marquee.ml.dino import DinoImageEncoder
from marquee.ml.embedding import CLIPImageEncoder
from marquee.ml.face import FaceDetector
from marquee.ml.namespaces import TasteNamespace, get_namespace
from marquee.ml.person import PersonDetector
from marquee.ml.taste_store import DINO_SELF_KNN_KEY, weighted_topk_mean
from marquee.ml.visual_features import (
    composition_features,
    face_geometry,
    palette_features,
    quality_artifact_features,
    standardize_width,
    title_geometry,
)
from marquee.ml.zeroshot import ZeroShotAxes

ImageFile.LOAD_TRUNCATED_IMAGES = True
logger = logging.getLogger(__name__)

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
_YEAR_SUFFIX = re.compile(r"\s*\(\d{4}\)\s*$")
_HASH_ARRAY_KEY = "poster_sha256s"
READING_POSTERS = "Reading training posters"
MEASURING_POSTERS = "Measuring posters"
UNREADABLE_POSTERS = "Some training posters are unreadable. Replace or remove them, then rebuild."
ProgressCallback = Callable[[dict], None]


class TrainingFolderMissingError(PlainMessageError, FileNotFoundError):
    """The folder of training posters is not there."""


class TrainingPostersError(PlainMessageError, RuntimeError):
    """The training posters cannot make a profile; the message says why."""


class TrainingWeightsError(PlainMessageError, ValueError):
    """The build was given weights or a folder it cannot use."""

    def __init__(self, detail: str) -> None:
        super().__init__("Training poster weights not valid", detail)


def _emit_progress(callback: ProgressCallback | None, **payload) -> None:
    if callback is not None:
        callback(payload)


def scan_images(directory: Path) -> list[Path]:
    if not directory.exists():
        raise TrainingFolderMissingError(
            "Training posters folder missing", f"no folder at {directory}"
        )
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_EXTENSIONS
    )


def title_from_filename(path: Path) -> str:
    """'Movie Title (Year).jpg' -> 'Movie Title'."""
    return _YEAR_SUFFIX.sub("", path.stem).strip()


def _season_or_sentinel(value: Any) -> int:
    """Season number as a plain int, or -1 for anything that is not a season."""
    if isinstance(value, bool) or not isinstance(value, int):
        return -1
    return value if value >= 0 else -1


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Embedding extraction (CLIP / DINOv2, batched)
# ---------------------------------------------------------------------------


def extract_embeddings(
    paths: list[Path],
    encoder,
    *,
    label: str,
    progress_callback: ProgressCallback | None = None,
    stage: str | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[np.ndarray, list[Path]]:
    """Batch-embed images; returns embeddings + the paths that succeeded."""
    embeddings: list[np.ndarray] = []
    kept: list[Path] = []
    batch: list[Image.Image] = []
    batch_paths: list[Path] = []

    def flush() -> None:
        if not batch:
            return
        raise_if_cancelled(cancel_event)
        for vector in encoder.encode_batch(batch):
            embeddings.append(vector)
        kept.extend(batch_paths)
        _emit_progress(
            progress_callback,
            stage=stage or f"embedding {label}",
            processed=len(kept),
            total=len(paths),
            message=READING_POSTERS,
        )
        batch.clear()
        batch_paths.clear()

    _emit_progress(
        progress_callback,
        stage=stage or f"embedding {label}",
        processed=0,
        total=len(paths),
    )
    # The bar is for a terminal: without one it would fill the log with its redraws.
    for path in tqdm(paths, desc=f"Embedding {label}", unit="poster", disable=None):
        raise_if_cancelled(cancel_event)
        try:
            with Image.open(path) as image:
                batch.append(image.convert("RGB"))
            batch_paths.append(path)
        except Exception as exc:
            logger.warning("TASTE | skipped %s: %s", path.name, exc)
            continue
        if len(batch) >= 32:
            flush()
    flush()

    if not embeddings:
        raise TrainingPostersError(
            "No training poster could be read", f"none embedded from {paths[:1]}..."
        )
    return np.stack(embeddings).astype(np.float32), kept


# ---------------------------------------------------------------------------
# Per-exemplar extended feature measurement
# ---------------------------------------------------------------------------


def measure_exemplar_features(
    paths: list[Path],
    clip_embeddings: np.ndarray,
    *,
    aesthetic: AestheticPredictor,
    axes: ZeroShotAxes | None,
    face_detector: FaceDetector | None,
    person_detector: PersonDetector | None,
    run_ocr: bool,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[str], np.ndarray]:
    """Measure every calibratable feature on each positive exemplar.

    Returns (feature_names, (F, N) matrix) with NaN marking unmeasurable
    values (corrupt image, no title found, detector unavailable).
    """
    rows: list[dict[str, float]] = []
    raise_if_cancelled(cancel_event)

    started = time.perf_counter()
    logger.info("Taste calibration starting for %d exemplars", len(paths))
    ocr_filter_module = None
    if run_ocr:
        from marquee.pipeline import ocr_filter as ocr_filter_module  # noqa: PLC0415

    aesthetic_scores = aesthetic.score_batch(clip_embeddings)
    raise_if_cancelled(cancel_event)

    total = len(paths)
    _emit_progress(
        progress_callback,
        stage="calibration",
        substage="starting",
        processed=0,
        total=total,
        message=MEASURING_POSTERS,
    )
    ocr_logged = False
    for index, path in enumerate(
        tqdm(paths, desc="Measuring features", unit="poster", disable=None)
    ):
        raise_if_cancelled(cancel_event)
        display_index = index + 1
        features: dict[str, float] = {"aesthetic": float(aesthetic_scores[index])}
        item_label = path.name

        if axes is not None:
            _emit_progress(
                progress_callback,
                stage="calibration",
                substage="zeroshot",
                current_item=item_label,
                processed=index,
                total=total,
                message=MEASURING_POSTERS,
            )
            features.update(axes.scores(clip_embeddings[index]))

        try:
            _emit_progress(
                progress_callback,
                stage="calibration",
                substage="cv",
                current_item=item_label,
                processed=index,
                total=total,
                message=MEASURING_POSTERS,
            )
            image_bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if image_bgr is None:
                raise ValueError("unreadable image")
            standardized = standardize_width(image_bgr)
            features.update(palette_features(standardized))
            features.update(composition_features(standardized))
            features.update(quality_artifact_features(standardized))

            if face_detector is not None:
                _emit_progress(
                    progress_callback,
                    stage="calibration",
                    substage="face",
                    current_item=item_label,
                    processed=index,
                    total=total,
                    message=MEASURING_POSTERS,
                )
                boxes = face_detector.detect(standardized)
                features.update(face_geometry(boxes, standardized.shape[1], standardized.shape[0]))

            if person_detector is not None:
                _emit_progress(
                    progress_callback,
                    stage="calibration",
                    substage="person",
                    current_item=item_label,
                    processed=index,
                    total=total,
                    message=MEASURING_POSTERS,
                )
                features.update(person_detector.person_features(standardized))
        except Exception as exc:
            logger.warning("TASTE | features failed for %s: %s", path.name, exc)

        if ocr_filter_module is not None:
            try:
                if not ocr_logged:
                    logger.info("Taste calibration loading OCR on first exemplar")
                    ocr_logged = True
                _emit_progress(
                    progress_callback,
                    stage="calibration",
                    substage="ocr",
                    current_item=item_label,
                    processed=index,
                    total=total,
                    message=MEASURING_POSTERS,
                )
                title = title_from_filename(path)
                text_filter = ocr_filter_module.PosterTextFilter(title)
                result = text_filter.is_acceptable(path)
                with Image.open(path) as image:
                    width, height = image.size
                features.update(title_geometry(result.title_bbox, width, height))
            except Exception as exc:
                logger.warning("TASTE | title geometry failed for %s: %s", path.name, exc)

        rows.append(features)
        logger.info(
            "Taste calibration exemplar %d/%d complete: %s",
            display_index,
            total,
            item_label,
        )
        _emit_progress(
            progress_callback,
            stage="calibration",
            substage="complete",
            current_item=item_label,
            processed=display_index,
            total=total,
            message=MEASURING_POSTERS,
        )

    feature_names = sorted({name for row in rows for name in row})
    matrix = np.full((len(feature_names), len(paths)), np.nan, dtype=np.float64)
    for column, row in enumerate(rows):
        for feature_index, name in enumerate(feature_names):
            value = row.get(name)
            if value is not None and np.isfinite(value):
                matrix[feature_index, column] = float(value)
    logger.info(
        "Taste calibration completed for %d exemplars in %.1fs",
        total,
        time.perf_counter() - started,
    )
    return feature_names, matrix


def compute_dino_self_knn(dino_embeddings: np.ndarray, k: int) -> np.ndarray:
    """Each exemplar's mean top-k similarity to the *other* exemplars.

    This is the empirical distribution of "a poster that belongs in this
    taste profile" — its p5/p95 become the dino_knn normalization range.
    """
    sims = dino_embeddings @ dino_embeddings.T
    np.fill_diagonal(sims, -np.inf)
    return np.asarray(
        [weighted_topk_mean(row[np.isfinite(row)], k, weighting="mean") for row in sims],
        dtype=np.float64,
    )


def compute_centroid(embeddings: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Return a normalized centroid, honoring frozen bounded evidence weights."""
    if weights is None:
        centroid = embeddings.mean(axis=0)
    else:
        if weights.shape != (embeddings.shape[0],):
            raise TrainingWeightsError("taste exemplar weights do not match embeddings")
        if not np.all(np.isfinite(weights)) or np.any(weights <= 0) or np.any(weights > 1):
            raise TrainingWeightsError("taste exemplar weights must be finite and in (0, 1]")
        centroid = np.average(embeddings, axis=0, weights=weights)
    norm = float(np.linalg.norm(centroid))
    return (centroid / norm if norm > 1e-10 else centroid).astype(np.float32)


def _frozen_weights(paths: list[Path], weights: Mapping[str, float] | None) -> np.ndarray:
    """Map staged basenames back to their immutable bounded evidence weights."""
    values: list[float] = []
    for path in paths:
        value = 1.0 if weights is None else weights.get(path.name, 1.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TrainingWeightsError("taste exemplar weight must be numeric")
        weight = float(value)
        if not np.isfinite(weight) or not 0 < weight <= 1:
            raise TrainingWeightsError("taste exemplar weight must be finite and in (0, 1]")
        values.append(weight)
    return np.asarray(values, dtype=np.float32)


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def log_diagnostics(
    embeddings: np.ndarray,
    names: list[str],
    *,
    k: int,
    neg_embeddings: np.ndarray | None,
    calib_names: list[str] | None,
    calib_values: np.ndarray | None,
    dino_self_knn: np.ndarray | None,
) -> None:
    """What the new profile looks like, one log line each; only its warning asks for action."""
    centroid = compute_centroid(embeddings)
    centroid_sims = embeddings @ centroid
    similarity_matrix = embeddings @ embeddings.T
    np.fill_diagonal(similarity_matrix, -np.inf)
    neighbor_count = min(k, max(len(names) - 1, 1))
    nearest = np.partition(similarity_matrix, -neighbor_count, axis=1)[:, -neighbor_count:]
    knn_means = nearest.mean(axis=1)

    logger.info("TASTE | profile of %d posters, model %s", len(names), pipeline_settings.AI_MODEL)
    logger.info(
        "TASTE | centroid cosine: mean=%.4f std=%.4f", centroid_sims.mean(), centroid_sims.std()
    )
    logger.info(
        "TASTE | top-%d neighbor cosine: mean=%.4f std=%.4f",
        neighbor_count,
        knn_means.mean(),
        knn_means.std(),
    )

    if neg_embeddings is not None and len(neg_embeddings):
        pos_sims = neg_embeddings @ embeddings.T
        neg_sims = neg_embeddings @ neg_embeddings.T
        np.fill_diagonal(neg_sims, -np.inf)
        margins = []
        for row in range(len(neg_embeddings)):
            pos_score = weighted_topk_mean(pos_sims[row], k, weighting="mean")
            neg_score = weighted_topk_mean(
                neg_sims[row][np.isfinite(neg_sims[row])], k, weighting="mean"
            )
            margins.append(neg_score - pos_score)
        margins_arr = np.asarray(margins)
        logger.info(
            "TASTE | %d negative exemplars; separation (neg-knn minus pos-knn, higher = "
            "cleaner signal): mean=%.4f min=%.4f",
            len(neg_embeddings),
            margins_arr.mean(),
            margins_arr.min(),
        )
        if margins_arr.mean() <= 0:
            logger.warning(
                "TASTE | Negatives sit closer to your liked posters than to each "
                "other — the penalty will rarely fire. Add more/clearer negatives."
            )

    if dino_self_knn is not None and dino_self_knn.size:
        p5, p50, p95 = np.percentile(dino_self_knn, [5, 50, 95])
        logger.info(
            "TASTE | DINOv2 self k-NN: p5=%.4f median=%.4f p95=%.4f "
            "(runtime dino_knn normalization range = p5..p95)",
            p5,
            p50,
            p95,
        )

    if calib_names and calib_values is not None:
        calibration = TasteCalibration(calib_names, calib_values)
        logger.info("TASTE | calibration bands: %d active", len(calibration.calibrated_features))
        for line in calibration.describe():
            logger.info("TASTE | %s", line)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def rebuild_profile(
    *,
    training_dir: Path | None = None,
    negative_dir: Path | None = None,
    model: Path | None = None,
    output: Path | None = None,
    skip_ocr: bool = False,
    skip_dino: bool = False,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    namespace: TasteNamespace | None = None,
    positive_weights: Mapping[str, float] | None = None,
    negative_weights: Mapping[str, float] | None = None,
    asset_identity: Mapping[str, Mapping[str, Any]] | None = None,
) -> Path:
    """Build the taste profile from the training folders and save it.

    Callable entry point behind ``POST /api/taste/retrain`` and the CLI. All
    arguments default to the configured paths.

    ``asset_identity`` maps a staged filename to the subject it came from
    (``asset_kind``, ``series_title``, ``season_number``). The TV library scan
    supplies it so the built profile stays attributable per poster.
    """
    from argparse import Namespace

    ns = namespace or get_namespace("movies")
    args = Namespace(
        training_dir=training_dir,
        negative_dir=negative_dir,
        model=model or pipeline_settings.CLIP_MODEL_PATH,
        output=output or ns.profile_path,
        skip_ocr=skip_ocr,
        skip_dino=skip_dino,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
        namespace=ns,
        positive_weights=positive_weights,
        negative_weights=negative_weights,
        asset_identity=asset_identity,
    )
    return _run_build(args)


def _run_build(args) -> Path:
    ns = getattr(args, "namespace", None) or get_namespace("movies")
    negative_dir = args.negative_dir
    if args.training_dir is None:
        raise TrainingWeightsError(
            "canonical profile builds require an explicit frozen training directory"
        )
    kind_subdirs = ("movie",) if ns.library == "movies" else ("show", "season")
    # Staged-in identity, keyed by filename: what subject each poster came from.
    # The TV library scan supplies it; the flat CLI/fixture path leaves it empty
    # and the per-kind subdirectories below are the only source of the kind tag.
    asset_identity: Mapping[str, Mapping[str, Any]] = getattr(args, "asset_identity", None) or {}

    started = time.perf_counter()
    progress_callback = getattr(args, "progress_callback", None)
    cancel_event = getattr(args, "cancel_event", None)
    raise_if_cancelled(cancel_event)
    _emit_progress(
        progress_callback,
        stage="starting",
        processed=0,
        total=0,
        message="Starting",
    )
    logger.info("Taste profile rebuild starting")
    encoder = CLIPImageEncoder(args.model)
    raise_if_cancelled(cancel_event)

    path_to_kind: dict[Path, str] = {}
    paths = []
    subdirs_found = False
    for kind in kind_subdirs:
        subdir = args.training_dir / kind
        if subdir.is_dir():
            subdirs_found = True
            kpaths = scan_images(subdir)
            paths.extend(kpaths)
            for p in kpaths:
                path_to_kind[p] = kind
    if not subdirs_found:
        paths = scan_images(args.training_dir)
        for p in paths:
            path_to_kind[p] = kind_subdirs[0]

    embeddings, kept_paths = extract_embeddings(
        paths,
        encoder,
        label="positives (CLIP)",
        progress_callback=progress_callback,
        stage="clip",
        cancel_event=cancel_event,
    )
    positive_weights = _frozen_weights(kept_paths, getattr(args, "positive_weights", None))
    raise_if_cancelled(cancel_event)
    logger.info("Taste profile CLIP embeddings complete: %d exemplars", len(kept_paths))

    neg_embeddings: np.ndarray | None = None
    neg_paths: list[Path] = []
    if negative_dir is not None and scan_images(negative_dir):
        neg_paths_all = scan_images(negative_dir)
        neg_embeddings, neg_paths = extract_embeddings(
            neg_paths_all,
            encoder,
            label="negatives (CLIP)",
            progress_callback=progress_callback,
            stage="clip-negatives",
            cancel_event=cancel_event,
        )
    negative_weights = _frozen_weights(neg_paths, getattr(args, "negative_weights", None))

    # ── DINOv2 space (optional) ──────────────────────────────────────
    dino_embeddings: np.ndarray | None = None
    neg_dino: np.ndarray | None = None
    dino_self_knn: np.ndarray | None = None
    dino_model_name: str | None = None
    dino_encoder = DinoImageEncoder()
    raise_if_cancelled(cancel_event)
    if args.skip_dino:
        logger.info("TASTE | DINOv2 skipped (--skip-dino)")
    elif not dino_encoder.available:
        logger.warning(
            "TASTE | DINOv2 model not found — profile will have no dino_knn "
            "support. Build it with: marquee models fetch"
        )
    else:
        dino_embeddings, dino_kept = extract_embeddings(
            kept_paths,
            dino_encoder,
            label="positives (DINOv2)",
            progress_callback=progress_callback,
            stage="dino",
            cancel_event=cancel_event,
        )
        if dino_kept != kept_paths:
            raise TrainingPostersError(
                UNREADABLE_POSTERS, "DINOv2 embedded a different exemplar set than CLIP"
            )
        dino_model_name = dino_encoder.model_name
        dino_self_knn = compute_dino_self_knn(dino_embeddings, pipeline_settings.K_NEIGHBORS)
        logger.info("Taste profile DINO embeddings complete: %d exemplars", len(dino_kept))
        if neg_paths:
            neg_dino, neg_dino_kept = extract_embeddings(
                neg_paths,
                dino_encoder,
                label="negatives (DINOv2)",
                progress_callback=progress_callback,
                stage="dino-negatives",
                cancel_event=cancel_event,
            )
            if neg_dino_kept != neg_paths:
                raise TrainingPostersError(
                    UNREADABLE_POSTERS, "DINOv2 embedded a different negative set than CLIP"
                )

    # ── Extended feature distributions over positives ────────────────
    aesthetic = AestheticPredictor()
    axes = ZeroShotAxes.load()
    face_detector = FaceDetector()
    if not face_detector.model_path.exists():
        logger.warning("TASTE | Face model missing — face geometry not calibrated")
        face_detector = None
    person_detector: PersonDetector | None = PersonDetector()
    if not person_detector.available:
        logger.warning("TASTE | Person model missing — person features not calibrated")
        person_detector = None

    calib_names, calib_values = measure_exemplar_features(
        kept_paths,
        embeddings,
        aesthetic=aesthetic,
        axes=axes,
        face_detector=face_detector,
        person_detector=person_detector,
        run_ocr=not args.skip_ocr,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
    )
    raise_if_cancelled(cancel_event)

    # ── Save ─────────────────────────────────────────────────────────
    _emit_progress(
        progress_callback,
        stage="saving",
        substage="profile",
        processed=len(kept_paths),
        total=len(kept_paths),
        message="Saving the taste profile",
    )
    # Identity wins over the subdirectory when the caller supplied it, so a poster
    # stays attributable to its series and season number after the build. -1 is the
    # "not a season" sentinel: show posters and movies both carry it.
    asset_kinds = [
        str(asset_identity.get(p.name, {}).get("asset_kind") or path_to_kind.get(p, "movie"))
        for p in kept_paths
    ]
    series_titles = [
        str(asset_identity.get(p.name, {}).get("series_title") or "") for p in kept_paths
    ]
    season_numbers = [
        int(_season_or_sentinel(asset_identity.get(p.name, {}).get("season_number")))
        for p in kept_paths
    ]
    payload: dict[str, np.ndarray] = {
        "embeddings": embeddings,
        "poster_names": unicode_array([p.name for p in kept_paths]),
        "asset_kinds": unicode_array(asset_kinds),
        _HASH_ARRAY_KEY: unicode_array([_file_sha256(path) for path in kept_paths]),
        "embedding_weights": positive_weights,
        "centroid_emb": compute_centroid(embeddings, positive_weights),
        "model_name": unicode_scalar(pipeline_settings.AI_MODEL),
        CALIB_NAMES_KEY: unicode_array(calib_names),
        CALIB_VALUES_KEY: calib_values,
    }
    if any(series_titles):
        payload["series_titles"] = unicode_array(series_titles)
        payload["season_numbers"] = np.asarray(season_numbers, dtype=np.int32)
    if neg_embeddings is not None and len(neg_embeddings):
        payload["neg_embeddings"] = neg_embeddings
        payload["neg_poster_names"] = unicode_array([p.name for p in neg_paths])
        payload["neg_embedding_weights"] = negative_weights
    if dino_embeddings is not None:
        payload["dino_embeddings"] = dino_embeddings
        payload["dino_model_name"] = unicode_scalar(dino_model_name)
        payload[DINO_SELF_KNN_KEY] = dino_self_knn
        if neg_dino is not None:
            payload["neg_dino_embeddings"] = neg_dino
    save_npz_atomic(args.output, payload)
    raise_if_cancelled(cancel_event)
    negatives = 0 if neg_embeddings is None else len(neg_embeddings)
    logger.info(
        "TASTE | saved %d exemplars (+%d negatives, dino=%s, %d calibration features) to %s",
        len(kept_paths),
        negatives,
        "yes" if dino_embeddings is not None else "no",
        len(calib_names),
        args.output,
    )

    log_diagnostics(
        embeddings,
        [p.name for p in kept_paths],
        k=pipeline_settings.K_NEIGHBORS,
        neg_embeddings=neg_embeddings,
        calib_names=calib_names,
        calib_values=calib_values,
        dino_self_knn=dino_self_knn,
    )
    elapsed = time.perf_counter() - started
    logger.info("Taste profile rebuild completed in %.1fs", elapsed)
    _emit_progress(
        progress_callback,
        stage="completed",
        substage=None,
        current_item=None,
        processed=len(kept_paths),
        total=len(kept_paths),
        message="Completed",
    )
    return Path(args.output)
