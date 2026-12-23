"""The taste map's file: one per taste profile, built by the ``taste_map`` job, read by the API.

``cache/taste-map/<profile sha256>.npz``, written atomically through
:mod:`marquee.ml.artifact_codec` and never pickled. It holds a format number, the profile's
hash and model name, when it was built, by which method (and why it fell back, if it did),
which map it was started from, and per row of the profile (liked rows first, then disliked):
the poster's hash (liked rows; empty for disliked), the profile's name for the row, liked or
disliked, the 2D and 3D positions, the group, the nearest rows and their similarities, and
the measured values the page colours by (NaN where a row has none: disliked rows have none).

A file whose format number or model name is not the running code's reads as no map
(:func:`read` returns ``None``), never as an error. :func:`build` is what the job's own
process runs (:func:`build_in_child`); it is blocking and reads no settings.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

import numpy as np

from marquee.config import settings
from marquee.fs.boundary import FilesystemBoundaryError, boundary_for_roots
from marquee.logging import PlainMessageError, detail_of
from marquee.ml.artifact_codec import (
    ArtifactMigrationError,
    decode_unicode_list,
    decode_unicode_scalar,
    save_npz_atomic,
    unicode_array,
    unicode_scalar,
    validate_payload,
)
from marquee.taste import map as layout_module

logger = logging.getLogger(__name__)

FORMAT = 1
MEASURES = ("darkness", "global_colorfulness", "aesthetic", "face_count")
SUFFIX = ".npz"
TEMPORARY_SUFFIX = ".tmp.npz"
"""What :func:`marquee.ml.artifact_codec.save_npz_atomic` writes before its rename."""
_NAME = re.compile(r"([0-9a-f]{64})\.npz")


CHANGED = "The taste profile changed. Rebuild the map."
NOT_VALID = "Taste profile not valid. Rebuild it."


class MapFileError(PlainMessageError, ValueError):
    """The profile cannot be turned into a map file; the message says why."""


@dataclass(frozen=True)
class MapFile:
    profile_sha256: str
    model_name: str
    built_at: datetime
    method: str
    fallback: str | None
    started_from: str | None
    """The profile hash of the map this one started from, if it did."""
    poster_sha256s: list[str]
    poster_names: list[str]
    liked: np.ndarray
    pos2: np.ndarray
    pos3: np.ndarray
    groups: np.ndarray
    nearest: np.ndarray
    nearest_similarity: np.ndarray
    measures: dict[str, np.ndarray] = field(default_factory=dict)
    """Each of :data:`MEASURES`, one value per row, NaN where a row has none."""

    def __len__(self) -> int:
        return len(self.poster_names)

    def keys(self) -> list[str]:
        """Each row's key across maps: ``pos:<hash>`` for a liked row, ``neg:<name>`` for a
        disliked one."""
        return row_keys(self.poster_sha256s, self.poster_names, self.liked)


def row_keys(shas: list[str], names: list[str], liked: np.ndarray) -> list[str]:
    return [
        f"pos:{sha}" if is_liked else f"neg:{name}"
        for sha, name, is_liked in zip(shas, names, liked.tolist(), strict=True)
    ]


def map_path(profile_sha256: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", profile_sha256):
        raise MapFileError(CHANGED, f"{profile_sha256!r} is not a profile's SHA-256")
    return settings.taste_map_dir / f"{profile_sha256}{SUFFIX}"


def temporary_path(path: Path) -> Path:
    return path.with_name(path.name + ".tmp" + SUFFIX)


def _payload(data: MapFile) -> dict[str, np.ndarray]:
    return {
        "format": np.asarray(FORMAT, dtype=np.int64),
        "profile_sha256": unicode_scalar(data.profile_sha256),
        "model_name": unicode_scalar(data.model_name),
        "built_at": unicode_scalar(data.built_at.astimezone(UTC).isoformat()),
        "method": unicode_scalar(data.method),
        "fallback": unicode_scalar(data.fallback or ""),
        "started_from": unicode_scalar(data.started_from or ""),
        "poster_sha256s": unicode_array(data.poster_sha256s),
        "poster_names": unicode_array(data.poster_names),
        "liked": np.asarray(data.liked, dtype=bool),
        "coords_2d": np.asarray(data.pos2, dtype=np.float64),
        "coords_3d": np.asarray(data.pos3, dtype=np.float64),
        "groups": np.asarray(data.groups, dtype=np.int64),
        "nearest": np.asarray(data.nearest, dtype=np.int64),
        "nearest_similarity": np.asarray(data.nearest_similarity, dtype=np.float64),
        "measure_names": unicode_array(list(MEASURES)),
        "measure_values": np.vstack(
            [np.asarray(data.measures[name], dtype=np.float64) for name in MEASURES]
        ).reshape(len(MEASURES), len(data)),
    }


def write(path: Path, data: MapFile) -> Path:
    """Write the map atomically (a temporary name, then a rename). Blocking."""
    payload = _payload(data)
    validate_payload("taste_map", payload)
    return save_npz_atomic(path, payload)


def read(path: Path, *, model_name: str) -> MapFile | None:
    """The map in ``path``, or ``None`` when there is none, it is of another format or
    model, or it does not read. Blocking."""
    try:
        with np.load(path, allow_pickle=False) as data:
            payload = {key: data[key] for key in data.files}
        if "format" not in payload or int(payload["format"]) != FORMAT:
            return None
        validate_payload("taste_map", payload)
        if decode_unicode_scalar(payload["model_name"]) != model_name:
            return None
        names = decode_unicode_list(payload["measure_names"])
        values = np.asarray(payload["measure_values"], dtype=np.float64)
        measures = {
            name: values[names.index(name)] if name in names else np.full(values.shape[1], np.nan)
            for name in MEASURES
        }
        return MapFile(
            profile_sha256=decode_unicode_scalar(payload["profile_sha256"]),
            model_name=decode_unicode_scalar(payload["model_name"]),
            built_at=datetime.fromisoformat(decode_unicode_scalar(payload["built_at"])),
            method=decode_unicode_scalar(payload["method"]),
            fallback=decode_unicode_scalar(payload["fallback"]) or None,
            started_from=decode_unicode_scalar(payload["started_from"]) or None,
            poster_sha256s=decode_unicode_list(payload["poster_sha256s"]),
            poster_names=decode_unicode_list(payload["poster_names"]),
            liked=np.asarray(payload["liked"], dtype=bool),
            pos2=np.asarray(payload["coords_2d"], dtype=np.float64),
            pos3=np.asarray(payload["coords_3d"], dtype=np.float64),
            groups=np.asarray(payload["groups"], dtype=np.int64),
            nearest=np.asarray(payload["nearest"], dtype=np.int64),
            nearest_similarity=np.asarray(payload["nearest_similarity"], dtype=np.float64),
            measures=measures,
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, ArtifactMigrationError) as exc:
        logger.warning("MAP | %s does not read as a taste map: %s", path.name, type(exc).__name__)
        return None


def maps_on_disk() -> list[Path]:
    """Every map file, newest first (by modification time, then name)."""
    folder = settings.taste_map_dir
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        if _NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink():
            try:
                found.append((path.stat().st_mtime_ns, path.name, path))
            except FileNotFoundError:
                continue
    return [path for _, _, path in sorted(found, key=lambda t: (-t[0], t[1]))]


def newest_other(profile_sha256: str, *, model_name: str) -> tuple[Path, MapFile] | None:
    """The newest readable map of another profile than this one."""
    for path in maps_on_disk():
        if path.name == f"{profile_sha256}{SUFFIX}":
            continue
        found = read(path, model_name=model_name)
        if found is not None:
            return path, found
    return None


def prune(profile_sha256: str) -> list[str]:
    """Keep this profile's map and the newest one other; delete the rest. Blocking."""
    keep = f"{profile_sha256}{SUFFIX}"
    others = [path for path in maps_on_disk() if path.name != keep]
    removed: list[str] = []
    if len(others) <= 1:
        return removed
    boundary = boundary_for_roots(
        {"taste_map": settings.taste_map_dir}, access="read_write", purpose="taste map"
    )
    for path in others[1:]:
        try:
            boundary.delete_file(boundary.classify(path, require_file=True))
        except (FilesystemBoundaryError, OSError) as exc:
            logger.warning("MAP | could not remove an old map: %s", type(exc).__name__)
            continue
        removed.append(path.name)
    return removed


def discard_temporary(path: Path) -> None:
    """Remove what a stopped build may have left beside ``path``. Blocking."""
    leftover = temporary_path(path)
    if not leftover.exists() and not leftover.is_symlink():
        return
    boundary = boundary_for_roots(
        {"taste_map": settings.taste_map_dir}, access="read_write", purpose="taste map"
    )
    try:
        boundary.delete_file(boundary.classify(leftover, require_file=True))
    except (FilesystemBoundaryError, OSError) as exc:
        logger.warning("MAP | could not remove a partial map: %s", type(exc).__name__)


@dataclass(frozen=True)
class BuildRequest:
    profile_path: str
    profile_sha256: str
    model_name: str
    out_path: str
    previous_path: str | None = None
    numba_cache_dir: str | None = None


def _file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _measures(profile: dict[str, np.ndarray], liked: int, disliked: int) -> dict[str, np.ndarray]:
    values: dict[str, np.ndarray] = {}
    names = (
        decode_unicode_list(profile["calib_feature_names"])
        if "calib_feature_names" in profile
        else []
    )
    table = profile.get("calib_feature_values")
    for name in MEASURES:
        row = np.full(liked + disliked, np.nan)
        if table is not None and name in names:
            column = np.asarray(table, dtype=np.float64)
            if column.ndim == 2 and column.shape[1] == liked:
                row[:liked] = column[names.index(name)]
        row[~np.isfinite(row)] = np.nan
        values[name] = row
    return values


def build(
    request: BuildRequest,
    *,
    fit: layout_module.Fit = layout_module.umap_fit,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Read the profile, lay it out, and write the map. Blocking; reads no settings.

    The profile file must hold the profile named (checked by its hash). The previous map,
    when given and readable, is the start of the 2D fit. Returns what happened.
    """
    started = time.perf_counter()
    profile_path = Path(request.profile_path)
    if _file_sha256(profile_path) != request.profile_sha256:
        raise MapFileError(CHANGED, "the profile file does not hold the profile asked for")
    with np.load(profile_path, allow_pickle=False) as data:
        profile = {key: data[key] for key in data.files}
    model = decode_unicode_scalar(profile["model_name"]) if "model_name" in profile else ""
    if model != request.model_name:
        raise MapFileError(
            "The taste profile was made with another model. Rebuild it.",
            f"the profile is of model {model!r}, not {request.model_name!r}",
        )
    liked_rows = np.asarray(profile["embeddings"])
    shas = decode_unicode_list(profile["poster_sha256s"])
    names = decode_unicode_list(profile["poster_names"])
    if not (len(shas) == len(names) == len(liked_rows)):
        raise MapFileError(NOT_VALID, "the profile's liked rows do not line up")
    disliked_rows = np.asarray(profile.get("neg_embeddings", np.zeros((0, liked_rows.shape[1]))))
    disliked_names = (
        decode_unicode_list(profile["neg_poster_names"]) if "neg_poster_names" in profile else []
    )
    if len(disliked_names) != len(disliked_rows):
        raise MapFileError(NOT_VALID, "the profile's disliked rows do not line up")
    embeddings = np.vstack([liked_rows, disliked_rows]) if len(disliked_rows) else liked_rows
    all_shas = shas + [""] * len(disliked_names)
    all_names = names + disliked_names
    liked = np.asarray([True] * len(shas) + [False] * len(disliked_names), dtype=bool)
    keys = row_keys(all_shas, all_names, liked)

    previous = None
    started_from = None
    if request.previous_path is not None:
        old = read(Path(request.previous_path), model_name=request.model_name)
        if old is not None:
            previous = layout_module.Previous(old.keys(), old.pos2, old.pos3)
            started_from = old.profile_sha256
    result = layout_module.lay_out(embeddings, keys, previous, fit=fit)
    data = MapFile(
        profile_sha256=request.profile_sha256,
        model_name=request.model_name,
        built_at=now or datetime.now(UTC),
        method=result.method,
        fallback=result.fallback,
        started_from=started_from if result.started_from_previous else None,
        poster_sha256s=all_shas,
        poster_names=all_names,
        liked=liked,
        pos2=result.pos2,
        pos3=result.pos3,
        groups=result.groups,
        nearest=result.nearest,
        nearest_similarity=result.nearest_similarity,
        measures=_measures(profile, len(shas), len(disliked_names)),
    )
    write(Path(request.out_path), data)
    return {
        "rows": len(data),
        "liked": len(shas),
        "disliked": len(disliked_names),
        "method": result.method,
        "fallback": result.fallback,
        "started_from": data.started_from,
        "seconds": round(time.perf_counter() - started, 2),
    }


def build_in_child(conn: Connection, request: BuildRequest) -> None:
    """The map job's own process: point numba's cache at the data folder, build, and send
    ``("ok", facts)`` or ``("error", message, permanent, detail)``; the detail is the log's."""
    if request.numba_cache_dir:
        # Read by numba when it is first imported, which happens inside the fit.
        os.environ["NUMBA_CACHE_DIR"] = request.numba_cache_dir
    try:
        conn.send(("ok", build(request)))
    except (MapFileError, layout_module.LayoutError) as exc:
        conn.send(("error", str(exc)[:500], True, detail_of(exc)[:500]))
    except Exception as exc:  # the process's boundary: say what failed, then exit
        lines = str(exc).strip().splitlines()
        message = f"Unexpected error ({lines[0]})" if lines else "Unexpected error"
        conn.send(("error", message[:500], False, type(exc).__name__))
    finally:
        conn.close()
