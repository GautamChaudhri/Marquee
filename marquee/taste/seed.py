"""`marquee taste seed`: build the first taste profile from the owner's library posters.

The seed plans from the database, so it needs a finished sync: every present movie with a
file is read at the folder Radarr reports for it. Its poster was picked by hand when the sync
recorded it as a library poster (a poster Marquee wrote is not a hand pick), so each one
that decodes becomes a positive exemplar at weight 1.0. A movie with no recorded poster is
ignored entirely, even when its folder holds another image. Byte-identical posters give one
exemplar; two folders with the same name and different posters keep the first in path order.

Each exemplar is staged as a lossless PNG 500 px wide (``standardize_width``), named after
its folder (``Die Hard (1988).png``), because the trainer measures exemplars the way the
pipeline measures candidates: at the TMDB ``w500`` working size, with the title read from the
file name. The staged set and ``movies.json`` (what was seeded, from where, for which
Radarr movie, with which checksum) stay in ``TASTE_SEEDING_DIR`` as the lasting record of the owner's picks: once
deploys replace library posters, the library itself stops being that record. That is
why the command refuses to scan again unless told to.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Any, Literal

import numpy as np
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import pipeline_settings
from marquee.db.models import (
    ARTWORK_POSTER,
    ORIGIN_LIBRARY,
    Artwork,
    Deployment,
    Movie,
    TasteProfile,
)
from marquee.db.models import Exemplar as ExemplarRow
from marquee.db.models.taste import (
    POLARITY_POSITIVE,
    PROFILE_SOURCE_SEED,
    SOURCE_SEED,
    STATE_ACTIVE,
)
from marquee.fs.paths import PathMapper, PathMappingError
from marquee.library import app_settings, library_folders, poster_name
from marquee.library.folders import MovieFolder, folder_label, read_movie_folder
from marquee.logging import PlainMessageError, with_detail
from marquee.ml.model_manifest import AESTHETIC_MODEL, AXES_FILE, FACE_MODEL, PERSON_MODEL

logger = logging.getLogger(__name__)

LIBRARY = "movies"
STANDARD_WIDTH = 500
"""``marquee.ml.visual_features.STANDARD_WIDTH``, the width every exemplar is staged at.
Repeated here so that this module imports no OpenCV: the worker reads the library and
imports the result, and only the GPU child decodes images (a test holds the two equal)."""
SEED_WEIGHT = 1.0
RECORD_FORMAT = 2
TITLE_BOX_FEATURE = "title_height_frac"

NOT_SYNCED = "Library not synced yet"
ALREADY_BUILT = (
    "The taste profile is already built from {records} training posters. Rebuild it instead."
)
POSTERS_BUT_NO_PROFILE = "Training posters: {records} · Taste profile: Not built"
PROGRESS_READING = "Reading library posters"
PROGRESS_BUILDING = "Building the profile"
"""The two messages a ``taste_seed`` job's progress carries; the web app tells its stages
apart by them."""

Mode = Literal["first", "rescan", "reuse"]
ProfileBuilder = Callable[[Path, Mapping[str, float]], Path]


class SeedError(PlainMessageError):
    """The seed cannot run as asked; the message says why and what to do. The detail is what
    the command line says in its place, with the file's name and the option to use."""


@dataclass(frozen=True)
class StagingWords:
    """What is said when a poster stops being the one planned while it is staged."""

    unreadable: str
    changed: str


BUILD_WORDS = StagingWords(
    "A library poster became unreadable during the build. Build the profile again.",
    "A library poster changed during the build. Build the profile again.",
)
READ_WORDS = StagingWords(
    "A library poster became unreadable during the read. Start jump start again.",
    "A library poster changed during the read. Start jump start again.",
)
"""For a read of the library that builds no profile (:func:`import_posters`)."""


@dataclass(frozen=True)
class LibraryMovie:
    """One present movie with a file, as the database records it and its folder shows it."""

    radarr_id: int
    tmdb_id: int | None
    imdb_id: str | None
    title: str
    year: int | None
    radarr_path: str
    folder: MovieFolder | None
    """``None`` when the folder is not there or cannot be read; ``problem`` says which."""
    poster_origin: str | None
    """The origin of the poster the sync recorded for it; ``None`` when it recorded none."""
    poster_file: str = poster_name.FALLBACK + poster_name.EXTENSION
    """The file name its poster goes by under the poster file name setting."""
    problem: str | None = None

    @property
    def label(self) -> str:
        return folder_label(self.radarr_path)


@dataclass(frozen=True)
class Exemplar:
    movie: LibraryMovie
    staged_name: str
    source_sha256: str
    source_width: int
    source_height: int

    @property
    def folder(self) -> MovieFolder:
        assert self.movie.folder is not None
        return self.movie.folder

    @property
    def enlarged(self) -> bool:
        return self.source_width < STANDARD_WIDTH


@dataclass(frozen=True)
class Skipped:
    movie: LibraryMovie
    reason: str


@dataclass
class SeedPlan:
    scanned: int = 0
    exemplars: list[Exemplar] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    duplicates: list[Skipped] = field(default_factory=list)
    same_name: list[Skipped] = field(default_factory=list)
    file_named: list[LibraryMovie] = field(default_factory=list)


@dataclass(frozen=True)
class ProfileSummary:
    path: Path
    exemplars: int
    has_dino: bool
    title_boxes: int


@dataclass(frozen=True)
class SeedPaths:
    seed_dir: Path
    profile: Path

    @property
    def staged_dir(self) -> Path:
        return self.seed_dir / LIBRARY

    @property
    def record(self) -> Path:
        return self.seed_dir / f"{LIBRARY}.json"

    def staged_set_exists(self) -> bool:
        return self.staged_dir.exists() or self.record.exists()

    @classmethod
    def from_settings(cls) -> SeedPaths:
        return cls(
            seed_dir=Path(pipeline_settings.TASTE_SEEDING_DIR),
            profile=Path(pipeline_settings.TASTE_PROFILE_PATH),
        )


def required_models() -> dict[str, Path]:
    """Every model the trainer uses. A profile built without one would be quietly weaker."""
    pth = Path(pipeline_settings.AESTHETIC_MODEL_PATH)
    return {
        "CLIP": Path(pipeline_settings.CLIP_MODEL_PATH),
        AESTHETIC_MODEL: pth if pth.suffix == ".npz" else pth.with_suffix(".npz"),
        FACE_MODEL: Path(pipeline_settings.FACE_MODEL_PATH),
        "DINOv2": Path(pipeline_settings.DINO_MODEL_PATH),
        PERSON_MODEL: Path(pipeline_settings.PERSON_MODEL_PATH),
        AXES_FILE: Path(pipeline_settings.ZEROSHOT_AXES_PATH),
    }


def missing_models(models: Mapping[str, Path] | None = None) -> list[str]:
    """The names of the models the trainer needs that are not on disk."""
    return [name for name, path in (models or required_models()).items() if not path.exists()]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


# ── The library, from the database ────────────────────────────────────────


def _read_folder(
    movie: Movie, mapper: PathMapper, name: str
) -> tuple[MovieFolder | None, str | None]:
    try:
        local = mapper.to_local(movie.radarr_path)
    except PathMappingError:
        return None, "its folder is under no movie root"
    try:
        return read_movie_folder(local, name, movie.file_relative_path), None
    except (FileNotFoundError, NotADirectoryError):
        return None, "its folder is not there"
    except OSError as exc:
        return None, f"its folder cannot be read ({exc.strerror or exc})"


async def load_library(session: AsyncSession, mapper: PathMapper) -> list[LibraryMovie]:
    """Every present movie with a file, with its folder read at the path Radarr reports, its
    poster looked for under the poster file name setting, and the origin of the poster the
    sync recorded. Raises :class:`SeedError` when the database holds no movie at all (no
    sync has run)."""
    if not await session.scalar(select(Movie.id).limit(1)):
        raise SeedError(NOT_SYNCED)
    pattern = await app_settings.read(session, "poster_file_name")
    rows = await session.execute(
        select(Movie, Artwork.origin)
        .outerjoin(
            Artwork, (Artwork.movie_id == Movie.id) & (Artwork.artwork_kind == ARTWORK_POSTER)
        )
        .where(Movie.is_present.is_(True), Movie.has_file.is_(True))
        .order_by(Movie.radarr_path)
    )
    out: list[LibraryMovie] = []
    for movie, origin in rows:
        try:
            name = poster_name.file_name(pattern, movie.file_relative_path)
        except poster_name.PosterNameError as exc:
            folder, problem = None, f"its poster cannot be named: {exc}"
            name = poster_name.FALLBACK + poster_name.EXTENSION
        else:
            folder, problem = await asyncio.to_thread(_read_folder, movie, mapper, name)
        out.append(
            LibraryMovie(
                radarr_id=movie.radarr_id,
                tmdb_id=movie.tmdb_id,
                imdb_id=movie.imdb_id,
                title=movie.title,
                year=movie.year,
                radarr_path=movie.radarr_path,
                folder=folder,
                poster_origin=origin,
                poster_file=name,
                problem=problem,
            )
        )
    return out


def read_library_from_settings() -> list[LibraryMovie]:
    """:func:`load_library` with the configured database and the library folders that
    apply (:mod:`marquee.library.library_folders`)."""
    from marquee.db.engine import create_engine, create_session_factory

    async def read() -> list[LibraryMovie]:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                try:
                    mapper = await library_folders.mapper(session)
                except PathMappingError as exc:
                    raise SeedError(str(exc)) from exc
                return await load_library(session, mapper)
        finally:
            await engine.dispose()

    return asyncio.run(read())


async def recorded_posters(session: AsyncSession) -> list[int]:
    """The movies a seed reads a poster of: every present movie with a file whose recorded
    poster is a library poster, by id, in the order :func:`plan_seed` reads them."""
    rows = await session.scalars(
        select(Movie.id)
        .join(Artwork, (Artwork.movie_id == Movie.id) & (Artwork.artwork_kind == ARTWORK_POSTER))
        .where(
            Movie.is_present.is_(True),
            Movie.has_file.is_(True),
            Artwork.origin == ORIGIN_LIBRARY,
        )
        .order_by(Movie.radarr_path)
    )
    return list(rows)


# ── Refusals (the command and the job ask the same) ───────────────────────


async def exemplar_refusal(session: AsyncSession) -> str | None:
    """Why no seed may run, in any form, or ``None``.

    Once exemplar records exist, the profile is built from them; a seed would overwrite it
    with one built from the staged set alone, losing every exemplar feedback added. Before
    the first profile they come from a jump start.
    """
    from marquee.taste import rebuild

    records = int(await session.scalar(select(func.count()).select_from(ExemplarRow)) or 0)
    if not records:
        return None
    if await rebuild.is_first(session):
        return POSTERS_BUT_NO_PROFILE.format(records=records)
    return ALREADY_BUILT.format(records=records)


async def library_written(session: AsyncSession) -> str | None:
    """Why the library must not be scanned for the owner's picks again, or ``None``.

    Once Marquee has written a poster, the library holds the AI's picks beside the owner's,
    so a scan could read Marquee's picks as the owner's. The command's ``--rescan`` and the
    job's scan are refused for it. The jump start's read is not: it takes only posters
    recorded as the library's own, of movies with no liked poster.
    """
    deployed = int(await session.scalar(select(func.count()).select_from(Deployment)) or 0)
    if deployed:
        return (
            f"Marquee has deployed {deployed} posters, so the library no longer holds only your own"
        )
    return None


# ── Selection ──────────────────────────────────────────────────────────────


def plan_seed(
    movies: Sequence[LibraryMovie], on_read: Callable[[LibraryMovie], None] | None = None
) -> SeedPlan:
    """Decide what seeds, reading each recorded library poster but writing nothing.

    ``on_read`` is called once for each movie whose recorded poster is a library poster
    (:func:`recorded_posters` lists them, in this order), after it was considered, whatever
    the outcome: a job reports its progress with it. It decides nothing.
    """
    plan = SeedPlan(scanned=len(movies))
    by_sha: dict[str, Exemplar] = {}
    by_name: dict[str, Exemplar] = {}
    for movie in sorted(movies, key=lambda m: m.radarr_path):
        _plan_one(plan, movie, by_sha, by_name)
        if on_read is not None and movie.poster_origin == ORIGIN_LIBRARY:
            on_read(movie)
    return plan


def _plan_one(
    plan: SeedPlan,
    movie: LibraryMovie,
    by_sha: dict[str, Exemplar],
    by_name: dict[str, Exemplar],
) -> None:
    folder = movie.folder
    if folder is None:
        plan.skipped.append(Skipped(movie, movie.problem or "its folder cannot be read"))
        return
    if folder.has_file_named_image:
        plan.file_named.append(movie)
    if folder.poster is None:
        others = f" (holds {len(folder.images)} other image(s))" if folder.images else ""
        plan.skipped.append(Skipped(movie, f"no {movie.poster_file}{others}"))
        return
    if movie.poster_origin is None:
        plan.skipped.append(Skipped(movie, f"{movie.poster_file} is not recorded; run a sync"))
        return
    if movie.poster_origin != ORIGIN_LIBRARY:
        plan.skipped.append(Skipped(movie, f"{movie.poster_file} was written by Marquee"))
        return
    import cv2

    image = cv2.imread(str(folder.poster), cv2.IMREAD_COLOR)
    if image is None:
        plan.skipped.append(Skipped(movie, f"{movie.poster_file} does not decode"))
        return
    sha = _sha256(folder.poster)
    if sha in by_sha:
        kept = by_sha[sha].movie
        plan.duplicates.append(Skipped(movie, f"byte-identical to {kept.label}"))
        return
    if folder.name in by_name:
        kept = by_name[folder.name].movie
        plan.same_name.append(Skipped(movie, f"same folder name as {kept.label}, different poster"))
        return
    height, width = image.shape[:2]
    exemplar = Exemplar(movie, f"{folder.name}.png", sha, int(width), int(height))
    by_sha[sha] = exemplar
    by_name[folder.name] = exemplar
    plan.exemplars.append(exemplar)


# ── Staging ────────────────────────────────────────────────────────────────


def _stage_one(exemplar: Exemplar, target_dir: Path, words: StagingWords) -> None:
    import cv2

    from marquee.ml.visual_features import standardize_width

    poster = exemplar.folder.poster
    assert poster is not None
    image = cv2.imread(str(poster), cv2.IMREAD_COLOR)
    if image is None:
        raise SeedError(
            words.unreadable,
            f"{poster} no longer decodes; run the seed again",
        )
    if _sha256(poster) != exemplar.source_sha256:
        raise SeedError(
            words.changed,
            f"{poster} changed while the seed was running; run it again",
        )
    standardized = standardize_width(image)
    target = target_dir / exemplar.staged_name
    if not cv2.imwrite(str(target), standardized):
        raise SeedError("Data folder not writable", f"could not write {target}")


def _record(plan: SeedPlan) -> dict[str, object]:
    def skipped(entries: list[Skipped]) -> list[dict[str, object]]:
        return [
            {"folder": e.movie.label, "radarr_id": e.movie.radarr_id, "reason": e.reason}
            for e in entries
        ]

    return {
        "format": RECORD_FORMAT,
        "library": LIBRARY,
        "seeded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "staged_width": STANDARD_WIDTH,
        "exemplars": [
            {
                "staged_name": e.staged_name,
                "source_path": str(e.folder.poster),
                "source_sha256": e.source_sha256,
                "source_width": e.source_width,
                "source_height": e.source_height,
                "folder": e.movie.label,
                "title": e.movie.title,
                "year": e.movie.year,
                "radarr_id": e.movie.radarr_id,
                "tmdb_id": e.movie.tmdb_id,
                "imdb_id": e.movie.imdb_id,
                "weight": SEED_WEIGHT,
            }
            for e in plan.exemplars
        ],
        "skipped": skipped(plan.skipped + plan.duplicates + plan.same_name),
        "file_named_images": [
            {
                "folder": m.label,
                "radarr_id": m.radarr_id,
                "images": [image.name for image in m.folder.file_named_images],  # type: ignore[union-attr]
                "has_poster": m.folder.poster is not None,  # type: ignore[union-attr]
            }
            for m in plan.file_named
        ],
    }


def stage(plan: SeedPlan, paths: SeedPaths, words: StagingWords = BUILD_WORDS) -> None:
    """Write every staged PNG and the record, then swap them into place together.

    Everything is written into a temporary folder first; the previous staged set (if any)
    is replaced only once every file is written.
    """
    paths.seed_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".staging-", dir=paths.seed_dir))
    try:
        new_dir = work / LIBRARY
        new_dir.mkdir()
        for exemplar in plan.exemplars:
            _stage_one(exemplar, new_dir, words)
        record = work / paths.record.name
        record.write_text(json.dumps(_record(plan), indent=2) + "\n", encoding="utf-8")

        old = work / "previous"
        old.mkdir()
        if paths.staged_dir.exists():
            os.replace(paths.staged_dir, old / LIBRARY)
        if paths.record.exists():
            os.replace(paths.record, old / paths.record.name)
        try:
            os.replace(new_dir, paths.staged_dir)
            os.replace(record, paths.record)
        except OSError:
            # Put the previous set back so a failed swap leaves what was there.
            for name in (LIBRARY, paths.record.name):
                if (old / name).exists():
                    target = paths.seed_dir / name
                    if target.is_dir():
                        shutil.rmtree(target)
                    elif target.exists():
                        target.unlink()
                    os.replace(old / name, target)
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def load_staged_weights(paths: SeedPaths) -> dict[str, float]:
    """The staged set's weights, from its record, checked against the files on disk."""
    if not paths.record.is_file() or not paths.staged_dir.is_dir():
        raise SeedError(
            "No prepared posters. Build the profile again.",
            f"no staged set in {paths.seed_dir}; run `marquee taste seed` first (without --reuse)",
        )
    record = json.loads(paths.record.read_text(encoding="utf-8"))
    weights = {e["staged_name"]: float(e["weight"]) for e in record["exemplars"]}
    on_disk = {p.name for p in paths.staged_dir.iterdir() if p.is_file()}
    if on_disk != set(weights):
        missing = sorted(set(weights) - on_disk)
        extra = sorted(on_disk - set(weights))
        raise SeedError(
            "Prepared posters do not match their record. Build the profile again.",
            f"{paths.staged_dir} does not match {paths.record.name}: "
            f"missing {missing[:5]}, unexpected {extra[:5]}; rerun with --rescan",
        )
    return weights


# ── Building ───────────────────────────────────────────────────────────────


def build_with_trainer(training_dir: Path, weights: Mapping[str, float]) -> Path:
    from marquee.taste.trainer import rebuild_profile

    return rebuild_profile(training_dir=training_dir, positive_weights=weights)


def summarize_profile(path: Path) -> ProfileSummary:
    from marquee.ml.artifact_codec import decode_unicode_list
    from marquee.ml.calibration import CALIB_NAMES_KEY, CALIB_VALUES_KEY

    with np.load(path, allow_pickle=False) as data:
        exemplars = int(data["embeddings"].shape[0])
        has_dino = "dino_embeddings" in data.files
        names = decode_unicode_list(data[CALIB_NAMES_KEY]) if CALIB_NAMES_KEY in data.files else []
        values = np.asarray(data[CALIB_VALUES_KEY]) if CALIB_VALUES_KEY in data.files else None
    title_boxes = 0
    if values is not None and TITLE_BOX_FEATURE in names:
        row = values[names.index(TITLE_BOX_FEATURE)]
        title_boxes = int(np.isfinite(row).sum())
    return ProfileSummary(path, exemplars, has_dino, title_boxes)


# ── The command ────────────────────────────────────────────────────────────


def _print_plan(plan: SeedPlan, echo: Callable[[str], None]) -> None:
    echo(f"read          {plan.scanned} movies with a file")
    echo(f"exemplars     {len(plan.exemplars)} at weight {SEED_WEIGHT}")
    sections = [
        ("skipped", plan.skipped),
        ("duplicates", plan.duplicates),
        ("same name", plan.same_name),
    ]
    for title, entries in sections:
        echo(f"{title:<13} {len(entries)}")
        for entry in entries:
            echo(f"  {entry.movie.label}: {entry.reason}")
    echo(f"named after the movie file, for the owner to rule on: {len(plan.file_named)}")
    for movie in plan.file_named:
        folder = movie.folder
        assert folder is not None
        images = ", ".join(image.name for image in folder.file_named_images)
        state = (
            f"also has {movie.poster_file}"
            if folder.poster
            else f"no {movie.poster_file}, so ignored"
        )
        echo(f"  {movie.label}: {images} ({state})")
    enlarged = [e for e in plan.exemplars if e.enlarged]
    echo(f"enlarged to {STANDARD_WIDTH} px wide: {len(enlarged)}")
    for exemplar in enlarged:
        echo(f"  {exemplar.movie.label}: {exemplar.source_width}x{exemplar.source_height}")


def run_seed(
    *,
    mode: Mode = "first",
    dry_run: bool = False,
    movies: Sequence[LibraryMovie] | Callable[[], Sequence[LibraryMovie]] | None = None,
    paths: SeedPaths | None = None,
    models: Mapping[str, Path] | None = None,
    build: ProfileBuilder = build_with_trainer,
    echo: Callable[[str], None] = print,
) -> int:
    """Run the seed and return the process exit code. Raises :class:`SeedError` on refusal.

    ``movies`` is the library to plan from, or what reads it; by default the configured
    database is read (:func:`read_library_from_settings`), and only when the plan needs it.
    """
    started = time.perf_counter()
    paths = paths or SeedPaths.from_settings()
    if dry_run and mode == "reuse":
        raise SeedError("--dry-run scans the library; it cannot be combined with --reuse")

    if not dry_run:
        if mode == "first" and paths.staged_set_exists():
            raise SeedError(
                f"a staged set already exists in {paths.seed_dir}. It is the record of the "
                "posters picked by hand, and a new scan could read deployed posters as picks. "
                "Use --reuse to rebuild the profile from it, or --rescan to scan the library "
                "again and replace it."
            )
        missing = missing_models(models)
        if missing:
            raise SeedError(
                f"missing {', '.join(missing)}; run `marquee models fetch` first. "
                "A profile built without them would be weaker."
            )

    if mode == "reuse":
        weights = load_staged_weights(paths)
        echo(f"reusing       {len(weights)} staged exemplars in {paths.staged_dir}")
    else:
        if movies is None:
            movies = read_library_from_settings
        plan = plan_seed(movies() if callable(movies) else movies)
        _print_plan(plan, echo)
        if dry_run:
            echo(f"dry run: nothing written; took {time.perf_counter() - started:.0f} s")
            return 0
        if not plan.exemplars:
            raise SeedError("no recorded library poster decoded; nothing to seed")
        stage(plan, paths)
        weights = {e.staged_name: SEED_WEIGHT for e in plan.exemplars}
        echo(
            f"staged        {len(weights)} PNG files, {STANDARD_WIDTH} px wide, in {paths.staged_dir}"
        )
        echo(f"record        {paths.record}")

    profile_path = build(paths.staged_dir, weights)
    summary = summarize_profile(profile_path)
    echo(
        f"title box     {summary.title_boxes} of {summary.exemplars} exemplars "
        f"(a finite {TITLE_BOX_FEATURE})"
    )
    echo(
        f"profile       {summary.path} ({summary.exemplars} exemplars, "
        f"DINOv2 embeddings: {'yes' if summary.has_dino else 'no'})"
    )
    echo(f"took          {time.perf_counter() - started:.0f} s")
    return 0


# ── The seed as records (from M5b on) ──────────────────────────────────────


@dataclass
class ImportReport:
    """What ``marquee taste import-seed`` found and did."""

    entries: int = 0
    problems: list[str] = field(default_factory=list)
    created: int = 0
    already: bool = False
    profile_sha256: str | None = None
    profile_id: int | None = None
    revision: str | None = None


def _staged_hashes(paths: SeedPaths, names: list[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for name in names:
        path = paths.staged_dir / name
        out[name] = _sha256(path) if path.is_file() and not path.is_symlink() else None
    return out


STAGED_FILE_MISSING = "the staged file is missing"


class _MovieIndex:
    """Matches a ``movies.json`` entry to its movie. A format-2 entry names its Radarr id. A
    format-1 entry (written before the seed read the database) names an IMDb id read from a
    file name, and the poster's path: it matches by the IMDb id, then by its folder (the last
    two parts of the folder, compared with each movie's Radarr path)."""

    def __init__(self, rows: Sequence[Any]) -> None:
        self.by_radarr: dict[int, int] = {}
        self.by_imdb: dict[str, list[int]] = {}
        self.by_folder: dict[str, list[int]] = {}
        for movie_id, radarr_id, imdb_id, radarr_path in rows:
            self.by_radarr[radarr_id] = movie_id
            if imdb_id:
                self.by_imdb.setdefault(imdb_id, []).append(movie_id)
            self.by_folder.setdefault(folder_label(radarr_path), []).append(movie_id)

    def match(self, entry: Any, record_format: object) -> tuple[int | None, str]:
        if not isinstance(entry, dict):
            return None, "the entry is not an object"
        if record_format != 1:
            radarr_id = entry.get("radarr_id")
            found = self.by_radarr.get(radarr_id) if isinstance(radarr_id, int) else None
            return (
                (found, "") if found is not None else (None, f"no movie has Radarr id {radarr_id}")
            )
        imdb_id = entry.get("imdb_id")
        by_imdb = self.by_imdb.get(imdb_id, []) if isinstance(imdb_id, str) else []
        if len(by_imdb) == 1:
            return by_imdb[0], ""
        if len(by_imdb) > 1:
            return None, f"{len(by_imdb)} movies have IMDb id {imdb_id}"
        source = entry.get("source_path")
        folder = folder_label(PurePath(source).parent) if isinstance(source, str) else None
        by_folder = self.by_folder.get(folder, []) if folder else []
        if len(by_folder) == 1:
            return by_folder[0], ""
        if len(by_folder) > 1:
            return None, f"{len(by_folder)} movies have the folder {folder}"
        if folder is None:
            return None, f"no movie has IMDb id {imdb_id}"
        return None, f"no movie has IMDb id {imdb_id} or the folder {folder}"


async def _read_record(paths: SeedPaths, report: ImportReport) -> tuple[list[Any], object] | None:
    """``movies.json``'s entries and format, or ``None`` with the problem in the report."""
    try:
        record = json.loads(await asyncio.to_thread(paths.record.read_text, encoding="utf-8"))
        entries = list(record["exemplars"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report.problems.append(f"{paths.record} cannot be read: {exc}")
        return None
    report.entries = len(entries)
    return entries, record.get("format", 1) if isinstance(record, dict) else 1


async def _match_entries(
    session: AsyncSession, entries: list[Any], record_format: object, report: ImportReport
) -> dict[str, int]:
    """Each staged file's movie. What does not match, and a weight no exemplar can have, goes
    into the report."""
    names = [str(entry.get("staged_name")) for entry in entries]
    movies = _MovieIndex(
        (
            await session.execute(
                select(Movie.id, Movie.radarr_id, Movie.imdb_id, Movie.radarr_path)
            )
        ).all()
    )
    movie_of: dict[str, int] = {}
    for name, entry in zip(names, entries, strict=True):
        found, problem = movies.match(entry, record_format)
        if found is None:
            report.problems.append(f"{name}: {problem}")
        else:
            movie_of[name] = found
    seen: dict[int, str] = {}
    for name, movie_id in movie_of.items():
        if movie_id in seen:
            report.problems.append(f"{name} and {seen[movie_id]} are both movie {movie_id}")
        seen[movie_id] = name
    if len(set(names)) != len(names):
        report.problems.append("movies.json names one staged file twice")
    for entry in entries:
        weight = entry.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, int | float) or not 0 < weight <= 1:
            report.problems.append(
                f"{entry.get('staged_name')}: weight {weight!r} is not in (0, 1]"
            )
    return movie_of


async def _exemplar_rows(
    paths: SeedPaths,
    entries: Iterable[Any],
    movie_of: Mapping[str, int],
    hashes: Mapping[str, str | None],
) -> list[ExemplarRow]:
    """Keep each entry's staged file in the exemplar store, and make its active positive."""
    from marquee.taste import exemplars

    now = datetime.now(UTC)
    created: list[ExemplarRow] = []
    for entry in entries:
        name = str(entry.get("staged_name"))
        digest = hashes[name]
        assert digest is not None
        kept = await asyncio.to_thread(exemplars.keep_file, paths.staged_dir / name, digest)
        created.append(
            ExemplarRow(
                movie_id=movie_of[name],
                polarity=POLARITY_POSITIVE,
                weight=float(entry["weight"]),
                source=SOURCE_SEED,
                state=STATE_ACTIVE,
                sha256=digest,
                file_name=kept,
                staged_name=name,
                created_at=now,
            )
        )
    return created


async def import_seed(session: AsyncSession, *, paths: SeedPaths | None = None) -> ImportReport:
    """Make the staged seed the first exemplar records, and register the profile built from it.

    Each entry of ``movies.json`` is matched to its movie (:class:`_MovieIndex`); its staged file is
    kept in the exemplar store and becomes an active positive (source ``seed``, the record's
    weight, the name it was staged under). The profile file is then registered as it is. It
    never builds a profile and never writes ``TASTE_PROFILE_PATH``.

    If anything does not match, it writes nothing and lists what is wrong in the report.
    A second import changes nothing and says so. The caller commits.
    """
    from marquee.taste import exemplars, rebuild

    paths = paths or SeedPaths.from_settings()
    report = ImportReport()
    if (record := await _read_record(paths, report)) is None:
        return report
    entries, record_format = record

    existing = list(await session.scalars(select(ExemplarRow).order_by(ExemplarRow.id)))
    registered = await session.scalar(
        select(TasteProfile).where(TasteProfile.source == PROFILE_SOURCE_SEED)
    )
    seeded = [row for row in existing if row.source == SOURCE_SEED]
    if existing or registered is not None:
        if registered is not None and len(seeded) == len(entries):
            report.already = True
            report.created = 0
            report.profile_sha256 = registered.sha256
            report.profile_id = registered.id
            report.revision = registered.revision
        else:
            report.problems.append(
                f"exemplar records already exist ({len(existing)}, {len(seeded)} from the seed) "
                "but do not match the seed record; nothing was imported"
            )
        return report

    names = [str(entry.get("staged_name")) for entry in entries]
    movie_of = await _match_entries(session, entries, record_format, report)

    try:
        facts = await asyncio.to_thread(rebuild.read_profile, paths.profile)
    except (rebuild.ProfileError, FileNotFoundError) as exc:
        report.problems.append(f"the profile cannot be read: {with_detail(exc)}")
        return report
    if facts.positives != len(entries):
        report.problems.append(
            f"the profile holds {facts.positives} exemplars and movies.json lists {len(entries)}"
        )
    if facts.negatives:
        report.problems.append(f"the profile holds {facts.negatives} negatives; a seed has none")
    if sorted(facts.poster_names) != sorted(names):
        report.problems.append("the profile's exemplars are not the files movies.json lists")
    hashes = await asyncio.to_thread(_staged_hashes, paths, names)
    in_profile = dict(zip(facts.poster_names, facts.poster_sha256s, strict=False))
    for name, digest in hashes.items():
        if digest is None:
            report.problems.append(f"{name}: {STAGED_FILE_MISSING}")
        elif in_profile.get(name) not in (None, digest):
            report.problems.append(
                f"{name}: the staged file is not the one the profile was built from"
            )
    if report.problems:
        return report

    created = await _exemplar_rows(paths, entries, movie_of, hashes)
    file_name = await asyncio.to_thread(rebuild.keep_copy, paths.profile, facts.sha256)
    session.add_all(created)
    await session.flush()
    revision = exemplars.revision_of(created)
    profile = await rebuild.register(
        session,
        sha256=facts.sha256,
        revision=revision,
        source=PROFILE_SOURCE_SEED,
        positives=facts.positives,
        negatives=facts.negatives,
        movie_ids=list(movie_of.values()),
        file_name=file_name,
    )
    report.created = len(created)
    report.profile_sha256 = facts.sha256
    report.profile_id = profile.id
    report.revision = revision
    return report


async def import_posters(session: AsyncSession, *, paths: SeedPaths | None = None) -> ImportReport:
    """Make the staged library posters training posters, with no profile built from them.

    The jump start's form of :func:`import_seed`, for a library with too few posters to make
    a profile on its own: the same rows from the same staged set, matched the same way, and
    no profile read or registered. A movie the owner already chose a poster for keeps that
    choice, and one whose library poster was imported before is left as it is, so a second
    import adds nothing and one that failed can be repeated later.

    If anything does not match, it writes nothing and lists what is wrong in the report. The
    caller commits.
    """
    paths = paths or SeedPaths.from_settings()
    report = ImportReport()
    if (record := await _read_record(paths, report)) is None:
        return report
    entries, record_format = record
    movie_of = await _match_entries(session, entries, record_format, report)
    names = [str(entry.get("staged_name")) for entry in entries]
    hashes = await asyncio.to_thread(_staged_hashes, paths, names)
    report.problems += [f"{n}: {STAGED_FILE_MISSING}" for n in names if hashes[n] is None]
    if report.problems:
        return report
    settled = set(
        await session.scalars(
            select(ExemplarRow.movie_id).where(
                or_(
                    ExemplarRow.source == SOURCE_SEED,
                    and_(
                        ExemplarRow.state == STATE_ACTIVE,
                        ExemplarRow.polarity == POLARITY_POSITIVE,
                    ),
                )
            )
        )
    )
    new = [e for e in entries if movie_of[str(e.get("staged_name"))] not in settled]
    created = await _exemplar_rows(paths, new, movie_of, hashes)
    session.add_all(created)
    await session.flush()
    report.created = len(created)
    report.already = not created
    return report
