from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import cv2
import numpy as np
import pytest

from marquee import cli
from marquee.fs.paths import PathMapper, RootMapping
from marquee.library.folders import read_movie_folder
from marquee.ml.artifact_codec import unicode_array
from marquee.ml.calibration import CALIB_NAMES_KEY, CALIB_VALUES_KEY
from marquee.ml.visual_features import standardize_width
from marquee.taste.seed import LibraryMovie, SeedError, SeedPaths, plan_seed, run_seed

RADARR = "/radarr/movies"


def _image(width: int, height: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, (height, width, 3), dtype=np.uint8)


def _movie_file(folder: Path) -> str:
    """The movie file's name as Radarr reports it: no id in braces anywhere."""
    return f"{folder.name} - [Bluray-1080p].mkv"


def _movie(root: Path, rel: str, poster: np.ndarray | bytes | None, *extra: str) -> Path:
    folder = root / rel
    folder.mkdir(parents=True)
    (folder / _movie_file(folder)).write_bytes(b"")
    if isinstance(poster, bytes):
        (folder / "poster.jpg").write_bytes(poster)
    elif poster is not None:
        assert cv2.imwrite(str(folder / "poster.jpg"), poster)
    for file_name in extra:
        assert cv2.imwrite(str(folder / file_name), _image(40, 60, 99))
    return folder


@dataclass
class Library:
    """Movie folders on disk, and what the database would say about them: the order Radarr
    numbered them in, and the origin of the poster the sync recorded (``None``: none)."""

    root: Path
    entries: dict[str, str | None] = field(default_factory=dict)

    def add(
        self,
        rel: str,
        poster: np.ndarray | bytes | None,
        *extra: str,
        origin: str | None = "library",
    ) -> Path:
        folder = _movie(self.root, rel, poster, *extra)
        self.entries[rel] = origin if poster is not None else None
        return folder

    def movies(self) -> list[LibraryMovie]:
        out = []
        for n, (rel, origin) in enumerate(self.entries.items(), start=1):
            folder = self.root / rel
            out.append(
                LibraryMovie(
                    radarr_id=n,
                    tmdb_id=1000 + n,
                    imdb_id=f"tt{n:07d}",
                    title=folder.name.split(" (")[0],
                    year=None,
                    radarr_path=f"{RADARR}/{rel}",
                    folder=read_movie_folder(folder, "poster.jpg", _movie_file(folder)),
                    poster_origin=origin,
                )
            )
        return out


@pytest.fixture
def library(tmp_path: Path) -> Library:
    lib = Library(tmp_path / "Movies")
    lib.add("1080p/Alien (1979)", _image(800, 1200, 1))
    lib.add("1080p/Narrow (2001)", _image(300, 450, 2))
    lib.add("1080p/No Poster (2002)", None, "fanart.jpg")
    lib.add("1080p/Broken (2003)", b"not a jpeg at all")
    alien_bytes = (lib.root / "1080p" / "Alien (1979)" / "poster.jpg").read_bytes()
    lib.add("4K/Alien Copy (1979)", alien_bytes)
    lib.add("4K/Narrow (2001)", _image(600, 900, 3))
    folder = lib.add("4K/File Named (2024)", None)
    assert cv2.imwrite(str(folder / f"{folder.name} - [Bluray-1080p].jpg"), _image(500, 750, 4))
    # Radarr's folders at other depths: one in the root itself, one two levels down.
    lib.add("Heat (1995)", _image(500, 750, 6))
    lib.add("Collections/Alien/Aliens (1986)", _image(500, 750, 7))
    lib.add("Marquee Pick (2020)", _image(500, 750, 8), origin="marquee")
    lib.add("Unrecorded (2021)", _image(500, 750, 9), origin=None)
    return lib


@pytest.fixture
def paths(tmp_path: Path) -> SeedPaths:
    return SeedPaths(seed_dir=tmp_path / "data" / "ml" / "seed", profile=tmp_path / "profile.npz")


@pytest.fixture
def models(tmp_path: Path) -> dict[str, Path]:
    model = tmp_path / "model.onnx"
    model.write_bytes(b"m")
    return {"DINOv2": model, "Person detection model": model, "Style measurement file": model}


class StubTrainer:
    """Stands in for trainer.rebuild_profile; records its call and writes a tiny profile."""

    def __init__(self, profile: Path, title_boxes: int = 1) -> None:
        self.profile = profile
        self.title_boxes = title_boxes
        self.calls: list[tuple[Path, dict[str, float], list[str]]] = []

    def __call__(self, training_dir: Path, weights: Mapping[str, float]) -> Path:
        files = sorted(p.name for p in training_dir.iterdir())
        self.calls.append((training_dir, dict(weights), files))
        n = len(files)
        title = np.full(n, np.nan)
        title[: self.title_boxes] = 0.2
        np.savez(
            self.profile,
            embeddings=np.ones((n, 512), dtype=np.float32),
            dino_embeddings=np.ones((n, 384), dtype=np.float32),
            **{
                CALIB_NAMES_KEY: unicode_array(["aesthetic", "title_height_frac"]),
                CALIB_VALUES_KEY: np.vstack([np.ones(n), title]),
            },
        )
        return self.profile


def _seed(library: Library | None, paths: SeedPaths, models: dict[str, Path], **kwargs):
    lines: list[str] = []
    trainer = kwargs.pop("trainer", StubTrainer(paths.profile))

    def unread() -> list[LibraryMovie]:
        raise AssertionError("the library was read")

    code = run_seed(
        movies=library.movies if library is not None else unread,
        paths=paths,
        models=models,
        build=trainer,
        echo=lines.append,
        **kwargs,
    )
    return code, lines, trainer


EXEMPLARS = [
    "Alien (1979).png",
    "Aliens (1986).png",
    "Heat (1995).png",
    "Narrow (2001).png",
]


def test_selection_rules(library: Library) -> None:
    plan = plan_seed(library.movies())

    assert plan.scanned == 11
    assert sorted(e.staged_name for e in plan.exemplars) == EXEMPLARS
    assert {s.movie.label: s.reason for s in plan.skipped} == {
        "1080p/Broken (2003)": "poster.jpg does not decode",
        "1080p/No Poster (2002)": "no poster.jpg (holds 1 other image(s))",
        "4K/File Named (2024)": "no poster.jpg (holds 1 other image(s))",
        "movies/Marquee Pick (2020)": "poster.jpg was written by Marquee",
        "movies/Unrecorded (2021)": "poster.jpg is not recorded; run a sync",
    }
    (duplicate,) = plan.duplicates
    assert duplicate.movie.label == "4K/Alien Copy (1979)"
    assert duplicate.reason == "byte-identical to 1080p/Alien (1979)"
    (same_name,) = plan.same_name
    assert same_name.movie.label == "4K/Narrow (2001)"
    assert [m.label for m in plan.file_named] == ["4K/File Named (2024)"]
    assert [e.movie.label for e in plan.exemplars if e.enlarged] == ["1080p/Narrow (2001)"]


def test_a_movie_whose_folder_cannot_be_read_is_skipped_with_its_reason(library: Library) -> None:
    gone = LibraryMovie(
        radarr_id=99,
        tmdb_id=None,
        imdb_id=None,
        title="Gone",
        year=None,
        radarr_path=f"{RADARR}/4K/Gone (2001)",
        folder=None,
        poster_origin="library",
        problem="its folder is not there",
    )
    plan = plan_seed([gone])
    assert [(s.movie.label, s.reason) for s in plan.skipped] == [
        ("4K/Gone (2001)", "its folder is not there")
    ]


def test_seed_stages_lossless_500px_pngs_and_builds(
    library: Library, paths: SeedPaths, models: dict[str, Path]
) -> None:
    code, lines, trainer = _seed(library, paths, models)

    assert code == 0
    staged = sorted(paths.staged_dir.iterdir())
    assert [p.name for p in staged] == EXEMPLARS
    for path in staged:
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert cv2.imread(str(path)).shape[1] == 500
    source = cv2.imread(str(library.root / "1080p" / "Alien (1979)" / "poster.jpg"))
    np.testing.assert_array_equal(
        cv2.imread(str(paths.staged_dir / "Alien (1979).png")), standardize_width(source)
    )
    ((training_dir, weights, files),) = trainer.calls
    assert training_dir == paths.staged_dir
    assert weights == dict.fromkeys(EXEMPLARS, 1.0)
    assert files == EXEMPLARS
    assert "title box     1 of 4 exemplars (a finite title_height_frac)" in lines
    assert any(line.startswith("profile") and "DINOv2 embeddings: yes" in line for line in lines)
    assert not list(paths.seed_dir.glob(".staging-*"))


def test_seed_record(library: Library, paths: SeedPaths, models: dict[str, Path]) -> None:
    _seed(library, paths, models)

    record = json.loads(paths.record.read_text())
    assert record["format"] == 2
    alien = next(e for e in record["exemplars"] if e["staged_name"] == "Alien (1979).png")
    assert alien["source_path"] == str(library.root / "1080p" / "Alien (1979)" / "poster.jpg")
    assert len(alien["source_sha256"]) == 64
    assert (alien["source_width"], alien["source_height"]) == (800, 1200)
    assert (alien["folder"], alien["title"], alien["weight"]) == (
        "1080p/Alien (1979)",
        "Alien",
        1.0,
    )
    # The ids come from Radarr's record of the movie, never from a file name.
    assert (alien["radarr_id"], alien["tmdb_id"], alien["imdb_id"]) == (1, 1001, "tt0000001")
    assert {s["folder"] for s in record["skipped"]} == {
        "1080p/Broken (2003)",
        "1080p/No Poster (2002)",
        "4K/File Named (2024)",
        "4K/Alien Copy (1979)",
        "4K/Narrow (2001)",
        "movies/Marquee Pick (2020)",
        "movies/Unrecorded (2021)",
    }
    assert record["seeded_at"].endswith("+00:00")


def test_dry_run_writes_nothing(
    library: Library, paths: SeedPaths, models: dict[str, Path], tmp_path: Path
) -> None:
    before = sorted(p for p in tmp_path.rglob("*"))

    code, lines, trainer = _seed(library, paths, models, dry_run=True)

    assert code == 0
    assert trainer.calls == []
    assert sorted(p for p in tmp_path.rglob("*")) == before
    assert lines[-1].startswith("dry run: nothing written")
    assert "exemplars     4 at weight 1.0" in lines


def test_refuses_when_a_staged_set_exists(
    library: Library, paths: SeedPaths, models: dict[str, Path]
) -> None:
    _seed(library, paths, models)

    with pytest.raises(SeedError, match="--reuse.*--rescan"):
        _seed(library, paths, models)


def test_rescan_replaces_the_staged_set(
    library: Library, paths: SeedPaths, models: dict[str, Path]
) -> None:
    _seed(library, paths, models)
    (paths.staged_dir / "stale.png").write_bytes(b"old")
    library.add("1080p/Zulu (1964)", _image(500, 750, 5))

    code, _, trainer = _seed(library, paths, models, mode="rescan")

    assert code == 0
    assert sorted(p.name for p in paths.staged_dir.iterdir()) == sorted(
        [*EXEMPLARS, "Zulu (1964).png"]
    )
    assert len(json.loads(paths.record.read_text())["exemplars"]) == 5


def test_reuse_rebuilds_without_reading_the_library(
    library: Library, paths: SeedPaths, models: dict[str, Path]
) -> None:
    _seed(library, paths, models)

    code, lines, trainer = _seed(None, paths, models, mode="reuse")

    assert code == 0
    ((_, weights, _),) = trainer.calls
    assert weights == dict.fromkeys(EXEMPLARS, 1.0)
    assert lines[0].startswith("reusing       4 staged exemplars")


def test_reuse_without_a_staged_set_fails(paths: SeedPaths, models: dict[str, Path]) -> None:
    with pytest.raises(
        SeedError, match=r"^No prepared posters. Build the profile again.\nno staged set"
    ):
        _seed(None, paths, models, mode="reuse")


def test_refuses_without_the_style_models(
    library: Library, paths: SeedPaths, models: dict[str, Path], tmp_path: Path
) -> None:
    models["Person detection model"] = tmp_path / "absent.onnx"

    with pytest.raises(
        SeedError, match="missing Person detection model; run `marquee models fetch`"
    ):
        _seed(library, paths, models)
    assert not paths.seed_dir.exists()


def test_dry_run_cannot_reuse(library: Library, paths: SeedPaths, models: dict[str, Path]) -> None:
    with pytest.raises(SeedError, match="--reuse"):
        _seed(library, paths, models, mode="reuse", dry_run=True)


def test_cli_rescan_and_reuse_are_exclusive() -> None:
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(["taste", "seed", "--rescan", "--reuse"])
    assert exc.value.code == 2


def test_cli_reports_a_refusal_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.taste import seed

    def refuse(**_kwargs: object) -> int:
        raise SeedError("a staged set already exists")

    monkeypatch.setattr(seed, "run_seed", refuse)
    monkeypatch.setattr(cli, "_exemplar_refusal", lambda: None)  # no exemplar records

    assert cli.main(["taste", "seed"]) == 1
    assert capsys.readouterr().err.strip() == "marquee taste seed: a staged set already exists"


# ── marquee taste import-seed ──────────────────────────────────────────────

STAGED = {"Alien (1979).png": "tt0078748", "Heat (1995).png": "tt0113277"}


def _staged_seed(paths: SeedPaths, *, names: dict[str, str] = STAGED) -> dict[str, str]:
    """A staged set, its record, and the profile built from it; returns name -> hash."""
    import hashlib

    paths.staged_dir.mkdir(parents=True)
    hashes = {}
    for n, name in enumerate(sorted(names)):
        assert cv2.imwrite(str(paths.staged_dir / name), _image(500, 750, n))
        hashes[name] = hashlib.sha256((paths.staged_dir / name).read_bytes()).hexdigest()
    record = {
        "exemplars": [
            {"staged_name": name, "imdb_id": imdb, "weight": 1.0} for name, imdb in names.items()
        ]
    }
    paths.record.write_text(json.dumps(record))
    np.savez(
        paths.profile,
        embeddings=np.ones((len(names), 512), dtype=np.float32),
        poster_names=unicode_array(sorted(names)),
        poster_sha256s=unicode_array([hashes[name] for name in sorted(names)]),
    )
    return hashes


async def _movies(session, *imdb_ids: str) -> dict[str, int]:
    from datetime import UTC, datetime

    from marquee.db.models import Movie

    ids = {}
    for n, imdb in enumerate(imdb_ids, start=1):
        movie = Movie(
            radarr_id=n,
            title=f"Movie {n}",
            sort_title=f"movie {n}",
            radarr_path=f"/radarr/Movie {n}",
            imdb_id=imdb,
            has_file=True,
            last_seen_at=datetime.now(UTC),
        )
        session.add(movie)
        await session.flush()
        ids[imdb] = movie.id
    return ids


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from marquee.config import settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    return tmp_path / "data"


@pytest.mark.db
async def test_import_seed_records_every_staged_poster_and_registers_the_profile(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    import hashlib

    from sqlalchemy import select

    from marquee.db.models import Exemplar, TasteProfile
    from marquee.taste import exemplars
    from marquee.taste.seed import import_seed

    hashes = _staged_seed(paths)
    ids = await _movies(db_session, *STAGED.values())
    profile_bytes = paths.profile.read_bytes()

    report = await import_seed(db_session, paths=paths)
    await db_session.commit()

    assert report.problems == [] and report.created == 2 and not report.already
    rows = list(await db_session.scalars(select(Exemplar).order_by(Exemplar.staged_name)))
    assert [(r.movie_id, r.staged_name, r.sha256, r.weight) for r in rows] == [
        (ids["tt0078748"], "Alien (1979).png", hashes["Alien (1979).png"], 1.0),
        (ids["tt0113277"], "Heat (1995).png", hashes["Heat (1995).png"], 1.0),
    ]
    assert {(r.polarity, r.source, r.state, r.event_id, r.source_file) for r in rows} == {
        ("positive", "seed", "active", None, None)
    }
    for row in rows:
        assert (
            exemplars.read_kept(row.file_name, row.sha256)
            == (paths.staged_dir / row.staged_name).read_bytes()
        )
    (profile,) = (await db_session.scalars(select(TasteProfile))).all()
    sha = hashlib.sha256(profile_bytes).hexdigest()
    assert (profile.sha256, profile.source, profile.positives, profile.negatives) == (
        sha,
        "seed",
        2,
        0,
    )
    assert profile.is_active and profile.positive_movie_ids == sorted(ids.values())
    assert profile.revision == exemplars.revision_of(rows) == report.revision
    assert (data_dir / "ml" / "profiles" / f"{sha}.npz").read_bytes() == profile_bytes
    assert paths.profile.read_bytes() == profile_bytes  # never touched

    again = await import_seed(db_session, paths=paths)
    assert again.already and again.created == 0 and again.problems == []
    assert again.profile_id == profile.id
    assert len((await db_session.scalars(select(Exemplar))).all()) == 2


@pytest.mark.db
async def test_import_seed_writes_nothing_when_anything_does_not_match(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    from sqlalchemy import func, select

    from marquee.db.models import Exemplar, TasteProfile
    from marquee.taste.seed import import_seed

    _staged_seed(paths)
    await _movies(db_session, "tt0078748")  # Heat is missing
    np.savez(  # and the profile holds one exemplar more than the record lists
        paths.profile,
        embeddings=np.ones((3, 512), dtype=np.float32),
        poster_names=unicode_array(["Alien (1979).png", "Heat (1995).png", "Other.png"]),
    )

    report = await import_seed(db_session, paths=paths)

    assert report.created == 0
    assert report.problems == [
        "Heat (1995).png: no movie has IMDb id tt0113277",
        "the profile holds 3 exemplars and movies.json lists 2",
        "the profile's exemplars are not the files movies.json lists",
    ]
    assert await db_session.scalar(select(func.count()).select_from(Exemplar)) == 0
    assert await db_session.scalar(select(func.count()).select_from(TasteProfile)) == 0
    assert not (data_dir / "ml" / "exemplars").exists()


@pytest.mark.db
async def test_import_seed_notices_a_staged_file_that_changed(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    from marquee.taste.seed import import_seed

    _staged_seed(paths)
    await _movies(db_session, *STAGED.values())
    assert cv2.imwrite(str(paths.staged_dir / "Heat (1995).png"), _image(500, 750, 9))

    report = await import_seed(db_session, paths=paths)

    assert report.problems == [
        "Heat (1995).png: the staged file is not the one the profile was built from"
    ]


# ── Matching and reading the library from the database ─────────────────────


async def _movie_row(session, *, radarr_id: int, path: str, imdb_id: str | None = None, **kw):
    from datetime import UTC, datetime

    from marquee.db.models import Movie

    movie = Movie(
        radarr_id=radarr_id,
        title=kw.pop("title", f"Movie {radarr_id}"),
        sort_title=f"movie {radarr_id}",
        radarr_path=path,
        imdb_id=imdb_id,
        has_file=kw.pop("has_file", True),
        is_present=kw.pop("is_present", True),
        file_relative_path=kw.pop("file_relative_path", None),
        last_seen_at=datetime.now(UTC),
    )
    session.add(movie)
    await session.flush()
    return movie


async def _poster_row(session, movie_id: int, origin: str) -> None:
    from datetime import UTC, datetime

    from marquee.db.models import Artwork

    now = datetime.now(UTC)
    session.add(
        Artwork(
            movie_id=movie_id,
            artwork_kind="poster",
            file_name="poster.jpg",
            sha256="0" * 64,
            size_bytes=1,
            file_modified_at=now,
            origin=origin,
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    await session.flush()


@pytest.mark.db
async def test_load_library_reads_present_movies_with_a_file_at_radarrs_paths(
    db_session, tmp_path: Path
) -> None:
    from marquee.taste.seed import load_library

    root = tmp_path / "Movies"
    _movie(root, "Heat (1995)", _image(500, 750, 1))
    _movie(root, "Deep/Under/Alien (1979)", _image(500, 750, 2))
    heat = await _movie_row(db_session, radarr_id=1, path=f"{RADARR}/Heat (1995)")
    alien = await _movie_row(db_session, radarr_id=2, path=f"{RADARR}/Deep/Under/Alien (1979)")
    await _movie_row(db_session, radarr_id=3, path=f"{RADARR}/Gone (2001)")
    await _movie_row(db_session, radarr_id=4, path=f"{RADARR}/Wanted (2030)", has_file=False)
    await _movie_row(db_session, radarr_id=5, path=f"{RADARR}/Retired (1990)", is_present=False)
    await _movie_row(db_session, radarr_id=6, path="/elsewhere/Lost (1999)")
    await _poster_row(db_session, heat.id, "library")
    await _poster_row(db_session, alien.id, "marquee")

    mapper = PathMapper([RootMapping(PurePosixPath(RADARR), root)])
    movies = {m.radarr_id: m for m in await load_library(db_session, mapper)}

    assert sorted(movies) == [1, 2, 3, 6]
    assert movies[1].poster_origin == "library" and movies[1].folder is not None
    assert movies[1].folder.poster == root / "Heat (1995)" / "poster.jpg"
    assert movies[2].poster_origin == "marquee" and movies[2].label == "Under/Alien (1979)"
    assert (movies[3].folder, movies[3].problem) == (None, "its folder is not there")
    assert (movies[6].folder, movies[6].problem) == (None, "its folder is under no movie root")


@pytest.mark.db
async def test_load_library_needs_a_sync_first(db_session, tmp_path: Path) -> None:
    from marquee.taste.seed import load_library

    mapper = PathMapper([RootMapping(PurePosixPath(RADARR), tmp_path)])
    with pytest.raises(SeedError, match="The library has not been synced yet"):
        await load_library(db_session, mapper)


def _record(paths: SeedPaths, entries: list[dict], record_format: int | None) -> None:
    record: dict = {"exemplars": entries}
    if record_format is not None:
        record["format"] = record_format
    paths.record.write_text(json.dumps(record))


@pytest.mark.db
async def test_import_matches_a_format_2_record_by_radarr_id(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    from marquee.taste.seed import import_seed

    _staged_seed(paths)
    heat = await _movie_row(db_session, radarr_id=7, path=f"{RADARR}/Heat (1995)")
    alien = await _movie_row(db_session, radarr_id=8, path=f"{RADARR}/Alien (1979)")
    _record(
        paths,
        [
            {"staged_name": "Alien (1979).png", "radarr_id": 8, "weight": 1.0},
            {"staged_name": "Heat (1995).png", "radarr_id": 7, "weight": 1.0},
        ],
        2,
    )

    report = await import_seed(db_session, paths=paths)

    assert report.problems == [] and report.created == 2
    from sqlalchemy import select

    from marquee.db.models import Exemplar

    rows = {r.staged_name: r.movie_id for r in await db_session.scalars(select(Exemplar))}
    assert rows == {"Alien (1979).png": alien.id, "Heat (1995).png": heat.id}


@pytest.mark.db
async def test_import_matches_a_format_1_record_by_imdb_id_then_by_folder(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    from marquee.taste.seed import import_seed

    _staged_seed(paths)
    alien = await _movie_row(
        db_session, radarr_id=1, path=f"{RADARR}/1080p/Alien (1979)", imdb_id="tt0078748"
    )
    heat = await _movie_row(db_session, radarr_id=2, path=f"{RADARR}/4K/Heat (1995)")
    _record(
        paths,
        [
            {"staged_name": "Alien (1979).png", "imdb_id": "tt0078748", "weight": 1.0},
            {
                "staged_name": "Heat (1995).png",
                "imdb_id": None,
                "source_path": "/mnt/library/4K/Heat (1995)/poster.jpg",
                "weight": 1.0,
            },
        ],
        None,
    )

    report = await import_seed(db_session, paths=paths)

    assert report.problems == [] and report.created == 2
    from sqlalchemy import select

    from marquee.db.models import Exemplar

    rows = {r.staged_name: r.movie_id for r in await db_session.scalars(select(Exemplar))}
    assert rows == {"Alien (1979).png": alien.id, "Heat (1995).png": heat.id}


@pytest.mark.db
async def test_import_names_each_record_that_matches_nothing(
    db_session, paths: SeedPaths, data_dir: Path
) -> None:
    from sqlalchemy import func, select

    from marquee.db.models import Exemplar
    from marquee.taste.seed import import_seed

    _staged_seed(paths)
    await _movie_row(db_session, radarr_id=7, path=f"{RADARR}/Heat (1995)")
    _record(
        paths,
        [
            {"staged_name": "Alien (1979).png", "radarr_id": 77, "weight": 1.0},
            {"staged_name": "Heat (1995).png", "radarr_id": 7, "weight": 1.0},
        ],
        2,
    )

    report = await import_seed(db_session, paths=paths)

    assert report.problems == ["Alien (1979).png: no movie has Radarr id 77"]
    assert await db_session.scalar(select(func.count()).select_from(Exemplar)) == 0


def test_the_staged_width_is_the_engines() -> None:
    """The seed repeats the engine's working width so that the worker, which imports it,
    loads no OpenCV."""
    from marquee.ml.visual_features import STANDARD_WIDTH
    from marquee.taste import seed

    assert seed.STANDARD_WIDTH == STANDARD_WIDTH
