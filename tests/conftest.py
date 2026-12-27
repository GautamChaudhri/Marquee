"""Test isolation: no test reads the real .env or touches the real data directory.

Both settings classes are instantiated when ``marquee.config`` is first imported, so the
environment is set here, before any test module imports the package.

Database tests (marked ``db``) run against a throwaway database, ``marquee_test_<random>``,
created on a PostgreSQL server for the session and dropped afterwards. The server comes from,
in order:

1. ``MARQUEE_TEST_DATABASE_URL`` (CI sets it). If it is set and the server cannot be reached,
   the tests fail rather than skip.
2. The ``POSTGRES_*`` values in the repository's ``.env``, read here and only here, and only
   those values: the Compose database on a development machine.
3. Otherwise the database tests skip, saying why.

A database URL holds the server's password, and pytest prints a failing test's arguments.
The URLs the fixtures hand out show ``***`` for the password when printed with ``repr``, and
every failure report, and the output it captured, has the test server's password and any
``scheme://user:password@`` credential replaced with ``***`` before pytest prints it, in
every traceback style.
"""

from __future__ import annotations

import functools
import json
import os
import re
import secrets
import shutil
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import pytest

if TYPE_CHECKING:
    import psycopg
    from sqlalchemy.ext.asyncio import AsyncSession

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="marquee-test-data-")
os.environ["MARQUEE_ENV_FILE"] = ""
os.environ["DATA_DIR"] = _TEST_DATA_DIR

_REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE_PREFIX = "marquee_test_"
_TEST_DATABASE_NAME = re.compile(r"marquee_test_[a-z0-9_]+")
_CONNECT_TIMEOUT_S = 5


def pytest_unconfigure(config: pytest.Config) -> None:
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _forget_remembered_secrets() -> Iterator[None]:
    """Secrets a test's code remembered for scrubbing (``remember_secret``) are per process;
    forget them after each test so no test sees another's."""
    yield
    from marquee.config import app

    app._remembered.clear()


@pytest.fixture(autouse=True)
def _on_the_cpu_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs on the CPU backend unless it chooses another, whatever this host has:
    unit tests use no GPU, and a test must not answer differently on a GPU host."""
    from marquee.ml.backends import registry

    monkeypatch.setattr(registry, "_active", registry.BACKENDS["cpu"])


@pytest.fixture(autouse=True)
def _runs_may_be_queued(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run is refused while there is no taste profile, and no test has one. A test may
    queue runs without building one, unless it is marked ``taste_profile_gate``: that one
    asks the real question."""
    if request.node.get_closest_marker("taste_profile_gate") is not None:
        return
    from marquee.jobs.handlers import poster_run

    async def allowed() -> None:
        return None

    monkeypatch.setattr(poster_run, "require_profile", allowed)


@pytest.fixture(autouse=True)
def _restore_engine_values() -> Iterator[None]:
    """A test that runs a GPU child function sets engine values in this process (on the
    settings object and in the environment, as the child does); put both back after it."""
    from marquee.config.pipeline import ENGINE_FIELDS, engine_values, pipeline_settings

    before_env = {name: os.environ.get(name) for name in ENGINE_FIELDS}
    before = engine_values(pipeline_settings)
    yield
    for name, value in before.items():
        setattr(pipeline_settings, name, value)
    for name, value in before_env.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(autouse=True)
def _cheap_password_hashing(request: pytest.FixtureRequest) -> Iterator[None]:
    """Password hashes made by a test cost little (scrypt n=2**10, not 2**17), so a test
    that makes an account or signs in takes milliseconds, not a third of a second each. The
    cost is part of every stored hash, so nothing else changes; a test marked
    ``real_password_cost`` keeps the real one."""
    from marquee.library import account

    if request.node.get_closest_marker("real_password_cost") is not None:
        yield
        return
    real = account.COST
    account.COST = account.Cost(n=2**10, r=8, p=1)
    try:
        yield
    finally:
        account.COST = real


def pytest_sessionstart(session: pytest.Session) -> None:
    from marquee.config import settings

    assert str(settings.DATA_DIR) == _TEST_DATA_DIR, "settings were loaded before conftest ran"


# ── No password in a failure report ─────────────────────────────────────────

_URL_CREDENTIAL = re.compile(
    r"(?P<head>\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]*:)(?P<password>[^\s@/'\"]+)(?P<tail>@)",
    re.IGNORECASE,
)
_HIDDEN = "***"


class HiddenUrl(str):
    """A database URL that shows ``***`` for its password when printed with ``repr``.

    pytest prints a failing test's arguments with ``repr``; this keeps the password out of
    that line. The string itself is the real URL, so code that connects with it works.
    """

    __slots__ = ()

    def __repr__(self) -> str:
        return repr(scrub_secrets(str(self)))


@functools.cache
def _test_server_passwords() -> tuple[str, ...]:
    """The test server's password, as given and URL-quoted; empty when there is none."""
    from sqlalchemy.engine import make_url

    url = os.environ.get("MARQUEE_TEST_DATABASE_URL") or _server_from_env_file()
    if not url:
        return ()
    try:
        password = make_url(url).password
    except Exception:  # noqa: BLE001 - a URL that does not parse has no password to hide
        return ()
    if not password or len(password) < 4:
        return ()
    return tuple(sorted({password, quote(password, safe="")}, key=len, reverse=True))


def scrub_secrets(text: str) -> str:
    """``text`` with URL credentials and the test server's password replaced by ``***``."""
    text = _URL_CREDENTIAL.sub(rf"\g<head>{_HIDDEN}\g<tail>", text)
    for password in _test_server_passwords():
        text = text.replace(password, _HIDDEN)
    return text


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Iterator[None]:
    """Scrub each failure report and the output it captured before anything prints them."""
    outcome = yield
    report = outcome.get_result()
    if report.failed and report.longrepr is not None:
        text = str(report.longrepr)
        clean = scrub_secrets(text)
        if clean != text:
            # The scrubbed text replaces the structured report; it prints the same lines.
            report.longrepr = clean
    report.sections = [(title, scrub_secrets(content)) for title, content in report.sections]


# ── The test database ─────────────────────────────────────────────────────


class UnsafeDatabaseNameError(ValueError):
    """A name the fixture must never create or drop."""


def checked_test_database_name(name: str) -> str:
    """``name`` if it is a throwaway test database's name; raise otherwise.

    The fixture creates and drops databases on a real server. This check is what keeps it
    away from every other database there, the development database included.
    """
    if not name.startswith(TEST_DATABASE_PREFIX) or not _TEST_DATABASE_NAME.fullmatch(name):
        raise UnsafeDatabaseNameError(
            f"refusing to create or drop {name!r}: not a {TEST_DATABASE_PREFIX}* name"
        )
    return name


def _server_from_env_file() -> str | None:
    """A server URL from the repository's .env POSTGRES_* values, or None."""
    from dotenv import dotenv_values
    from sqlalchemy.engine import URL

    env_file = _REPO_ROOT / ".env"
    if not env_file.is_file():
        return None
    values = dotenv_values(env_file)
    if not values.get("POSTGRES_PASSWORD"):
        return None
    return URL.create(
        "postgresql+psycopg",
        username=values.get("POSTGRES_USER") or "marquee",
        password=values["POSTGRES_PASSWORD"],
        host=values.get("POSTGRES_HOST") or "127.0.0.1",
        port=int(values.get("POSTGRES_PORT") or 5432),
        database=values.get("POSTGRES_DB") or "marquee",
    ).render_as_string(hide_password=False)


class _Server:
    """A PostgreSQL server the tests may create throwaway databases on."""

    def __init__(self, url: str) -> None:
        from sqlalchemy.engine import make_url

        self.url = make_url(url).set(drivername="postgresql+psycopg")

    def _admin(self) -> psycopg.Connection:
        import psycopg

        libpq = self.url.set(drivername="postgresql").render_as_string(hide_password=False)
        return psycopg.connect(libpq, autocommit=True, connect_timeout=_CONNECT_TIMEOUT_S)

    def check(self) -> None:
        with self._admin() as conn:
            conn.execute("select 1")

    def url_for(self, name: str) -> str:
        return self.url.set(database=name).render_as_string(hide_password=False)

    def create(self, name: str) -> str:
        from psycopg import sql

        with self._admin() as conn:
            conn.execute(
                sql.SQL("CREATE DATABASE {}").format(
                    sql.Identifier(checked_test_database_name(name))
                )
            )
        return self.url_for(name)

    def empty_settings(self, name: str) -> None:
        """Delete the settings a migration stored, so every test starts with nothing saved,
        as the truncation after each test leaves it."""
        import psycopg

        libpq = self.url.set(drivername="postgresql", database=name).render_as_string(
            hide_password=False
        )
        with psycopg.connect(libpq, autocommit=True, connect_timeout=_CONNECT_TIMEOUT_S) as conn:
            conn.execute("DELETE FROM app_settings")

    def drop(self, name: str) -> None:
        from psycopg import sql

        with self._admin() as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(checked_test_database_name(name))
                )
            )


@pytest.fixture(scope="session")
def database_server() -> _Server:
    explicit = os.environ.get("MARQUEE_TEST_DATABASE_URL")
    url = explicit or _server_from_env_file()
    if url is None:
        pytest.skip("no test database: set MARQUEE_TEST_DATABASE_URL or POSTGRES_* in .env")
    server = _Server(url)
    try:
        server.check()
    except Exception as exc:  # noqa: BLE001 - reported as a skip or a failure below
        reason = f"test database server unreachable: {type(exc).__name__}"
        if explicit:
            pytest.fail(f"MARQUEE_TEST_DATABASE_URL is set but the {reason}")
        pytest.skip(reason)
    return server


def _new_test_database_name() -> str:
    return f"{TEST_DATABASE_PREFIX}{secrets.token_hex(6)}"


@pytest.fixture(scope="session")
def database_url(database_server: _Server) -> Iterator[str]:
    """A migrated throwaway database for the whole session; dropped at the end."""
    from marquee.db import migrate

    name = _new_test_database_name()
    url = HiddenUrl(database_server.create(name))
    try:
        migrate.upgrade(url=url)
        database_server.empty_settings(name)
        yield url
    finally:
        database_server.drop(name)


@pytest.fixture
def empty_database_url(database_server: _Server) -> Iterator[str]:
    """A throwaway database no migration has touched, for one test."""
    name = _new_test_database_name()
    url = HiddenUrl(database_server.create(name))
    try:
        yield url
    finally:
        database_server.drop(name)


BUILTIN_TEXT_PROFILES = (
    "INSERT INTO text_profiles (key, name, builtin, rules, is_active) VALUES "
    "('title_only', 'Title only', true, '{\"title\": \"required\"}', true), "
    "('textless', 'Textless', true, '{}', false)"
)
"""What migration 0017 inserts: the two built-ins, Title only active."""


@pytest.fixture
async def db_engine(database_url: str) -> AsyncIterator[object]:
    """An async engine on the session's test database. Every row is gone after the test,
    but for the two built-in text profiles, which the migration inserts and every
    migrated database holds."""
    from sqlalchemy import text

    from marquee.db.base import Base
    from marquee.db.engine import create_engine

    engine = create_engine(database_url)
    try:
        yield engine
    finally:
        tables = ", ".join(Base.metadata.tables)
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
            await conn.execute(text(BUILTIN_TEXT_PROFILES))
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: object) -> AsyncIterator[object]:
    from marquee.db.engine import create_session_factory

    async with create_session_factory(db_engine)() as session:  # type: ignore[arg-type]
        yield session


@pytest.fixture
def test_database_name_check() -> Callable[[str], str]:
    return checked_test_database_name


@pytest.fixture
def secret_scrubbing() -> tuple[type[HiddenUrl], Callable[[str], str]]:
    return HiddenUrl, scrub_secrets


# ── An unranked run, as its handler leaves it ─────────────────────────────

UNRANKED_POSTERS: tuple[dict[str, Any], ...] = (
    # Out of file-name order, as a source sends them; design 1 has two variants.
    {"name": "one-b.jpg", "design": 1, "position": 2, "label": "B"},
    {"name": "one-a.jpg", "design": 1, "position": 1, "label": "A"},
    {"name": "fanart-7.jpg", "design": 2, "position": 1, "label": "A", "provider": "fanart"},
    {"name": "small.jpg", "reason": "resolution"},
    {"name": "twin.jpg", "reason": "sha_duplicate"},
)
"""What :func:`unranked_run` records: three posters shown, one never downloaded, and one that
is byte for byte ``one-a.jpg``."""


def write_unranked_folder(folder: Path, posters: Sequence[dict[str, Any]]) -> None:
    """An unranked run's folder: its downloads and its ``run.json``."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for poster in posters:
        name = poster["name"]
        if poster.get("reason") != "resolution":
            source = "one-a.jpg" if name == "twin.jpg" else name
            (folder / name).write_bytes(f"poster {folder.name} {source}".encode())
        rows.append(
            {
                "orig_filename": name,
                "provider": poster.get("provider", "tmdb"),
                "provider_ref": name.removeprefix("fanart-").removesuffix(".jpg")
                if poster.get("provider") == "fanart"
                else name,
                "provider_meta": {"path": "/fanart/movies/7/x.jpg"}
                if poster.get("provider") == "fanart"
                else {},
                "width": 2000,
                "height": 3000,
                "stage_reached": "designs" if poster.get("design") else "fetch",
                "rejection_reason": poster.get("reason"),
                "design": poster.get("design"),
                "position": poster.get("position"),
                "label": poster.get("label"),
            }
        )
    (folder / "run.json").write_text(json.dumps({"run_type": "unranked", "candidates": rows}))


@pytest.fixture
def unranked_folder() -> Callable[..., None]:
    def write(folder: Path, posters: Sequence[dict[str, Any]] = UNRANKED_POSTERS) -> None:
        write_unranked_folder(folder, posters)

    return write


@pytest.fixture
def unranked_run() -> Callable[..., Awaitable[dict[str, Any]]]:
    """Records a completed unranked run of a movie through the code a run job uses. Returns
    the run's id (``run``), its ``folder``, and each candidate's id by file name."""

    async def make(
        session: AsyncSession, movie_id: int, posters: Sequence[dict[str, Any]] = UNRANKED_POSTERS
    ) -> dict[str, Any]:
        from marquee.artwork import runs
        from marquee.config import settings
        from marquee.db.models import Job, Movie

        job = Job(kind="poster_run", job_class="gpu", state="running", payload={})
        session.add(job)
        await session.flush()
        movie = await session.get(Movie, movie_id)
        assert movie is not None
        run = await runs.start(session, job_id=job.id, movie=movie, run_type="unranked")
        folder = settings.runs_dir / run.run_folder
        write_unranked_folder(folder, posters)
        shown = [poster for poster in posters if poster.get("design")]
        result = runs.ChildResult(
            status="completed",
            counts={"posters": len(shown), "designs": len({p["design"] for p in shown})},
            stages=[{"stage": "fetch", "survivors": len(shown), "seconds": 0.1}],
            scorer=None,
            engine_run_id="a" * 32,
            ai_model=None,
            profile_sha256=None,
            pick_file=None,
        )
        await runs.complete(session, run.id, result, runs.read_run_folder(folder, "unranked"))
        job.state = "succeeded"
        await session.commit()
        rows = await runs.candidates_of(session, run.id)
        return {"run": run.id, "folder": folder, **{row.source_file: row.id for row in rows}}

    return make


# ── A whole run with no model and no GPU, for the re-sort ─────────────────
# A stand-in reader answers each poster's boxes, and a stand-in feature extractor measures
# each poster from its file name; everything else is the engine's own code: the text gate,
# the run's stages, the record a re-sort reads, and the archive.

FAKE_TITLE = "Dune"
FAKE_POSTERS: dict[str, list[tuple[str, float, float, float, float]]] = {
    "a_title.png": [("DUNE", 60, 500, 440, 620)],
    "b_date.png": [("DUNE", 60, 500, 440, 620), ("IN THEATERS DECEMBER", 20, 300, 160, 330)],
    "c_imax.png": [("DUNE", 60, 500, 440, 620), ("IMAX", 150, 650, 350, 700)],
    "d_textless.png": [],
    "e_rating.png": [("DUNE", 60, 500, 440, 620), ("PG-13", 150, 650, 350, 700)],
    "f_title.png": [("DUNE", 40, 480, 460, 640)],
}


class FakeReader:
    """The reader: this poster's boxes on the full pass, nothing on any other."""

    def __init__(self) -> None:
        self.boxes: list[tuple[str, float, float, float, float]] = []
        self.calls = 0

    def predict(self, image: object) -> list[dict]:
        import numpy as np

        self.calls += 1
        if self.calls > 1 or not self.boxes:
            return []
        return [
            {
                "rec_texts": [text for text, *_ in self.boxes],
                "rec_scores": [0.99] * len(self.boxes),
                "rec_polys": [
                    np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float32)
                    for _, x0, y0, x1, y1 in self.boxes
                ],
            }
        ]


class FakeExtractor:
    """Measures a poster from its name and its text gate result, deterministically.
    ``aesthetics`` gives named posters an aesthetic score of their own, to put them under
    the style gate's floor."""

    def __init__(self, aesthetics: dict[str, float] | None = None) -> None:
        self.aesthetics = aesthetics or {}

    def _seed(self, name: str) -> float:
        import hashlib

        return int(hashlib.sha256(name.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF

    def extract_style_batch(self, items: list, primary_name: str | None = None) -> list:
        from marquee.pipeline.types import FeatureVector

        out = []
        for path, _candidate in items:
            seed = self._seed(path.name)
            out.append(
                FeatureVector(
                    knn_sim=0.7 + 0.2 * seed,
                    aesthetic=self.aesthetics.get(path.name, 5.0 + 2.0 * seed),
                    title_colorfulness=0.0,
                    text_residual=0.0,
                    resolution=0.3,
                    sharpness=100.0,
                    face_area=0.0,
                    provenance=0.5,
                    lang_match=0.5,
                )
            )
        return out

    def complete_batch(self, items: list, *, dino_vectors_out: dict | None = None) -> list:
        import numpy as np

        out = []
        for index, (features, ocr_result) in enumerate(items):
            seed = self._seed(ocr_result.image_path.name)
            features.text_residual = 0.1 * len(ocr_result.residual_boxes)
            features.title_found = ocr_result.title_bbox is not None
            features.title_colorfulness = 0.3 * seed
            features.face_area = 0.2 * seed
            features.dino_knn = 0.5 + 0.3 * seed
            features.normalized = {
                "knn_sim": features.knn_sim,
                "aesthetic": features.aesthetic / 10,
                "title_colorfulness": features.title_colorfulness,
                "text_residual": max(0.0, 1.0 - features.text_residual),
                "face_area": 1.0 - features.face_area,
                "dino_knn": features.dino_knn,
                "provenance": 0.5,
            }
            if dino_vectors_out is not None:
                vector = np.asarray(
                    [1.0, seed, 1.0 - seed] if seed < 0.5 else [seed, 1.0, 0.2], dtype=np.float32
                )
                dino_vectors_out[index] = vector / np.linalg.norm(vector)
            out.append(features)
        return out

    def load_run_embedding(self, _name: str) -> None:
        return None


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[dict, Path]]:
    """``fake_run(folder, profile, extra_allowed=())`` runs the six posters of
    :data:`FAKE_POSTERS` through the real stages in ``folder`` under ``profile`` (a
    ``TextProfile``) and returns the run's archive payload and its folder, which holds the
    posters, ``pipeline_run.json``, and the re-sort record. ``aesthetics`` is
    :class:`FakeExtractor`'s; ``progress`` gets the stages' events; ``outcomes``, a list,
    gets what the stages returned. ``tmdb_titles`` is what the movie keeps of TMDB's titles."""
    from PIL import Image

    from marquee.config.pipeline import PipelineSettings
    from marquee.integrations.tmdb.client import PosterCandidate
    from marquee.pipeline import ocr_filter, runner
    from marquee.pipeline.output import ranked_filename
    from marquee.pipeline.text_profiles import OcrGateContext
    from marquee.pipeline.types import CandidateScore, SubjectRef

    for name, field in PipelineSettings.model_fields.items():
        if name.startswith(("OCR_", "STACK_", "GATE_", "WEIGHT_", "SCORER")):
            monkeypatch.setattr(ocr_filter.pipeline_settings, name, field.default)
    reader = FakeReader()
    monkeypatch.setattr(ocr_filter, "_worker_ocr", reader)

    def filter_batch(self, paths, *, progress=None, pool=None, fallback_among=None):  # noqa: ANN001, ANN202
        results = []
        for path in paths:
            reader.boxes, reader.calls = FAKE_POSTERS[path.name], 0
            results.append(
                ocr_filter._process_image(
                    str(path),
                    self.title_tokens,
                    self.director_tokens,
                    title_text=self.title,
                    extras=self.task_extras(),
                )
            )
        return ocr_filter.apply_no_text_fallback(results, among=fallback_among)

    monkeypatch.setattr(ocr_filter.PosterTextFilter, "filter_batch", filter_batch)

    def run(  # noqa: ANN001
        folder: Path,
        profile,
        extra_allowed=(),
        *,
        aesthetics=None,
        progress=None,
        outcomes=None,
        tmdb_titles=None,
    ) -> tuple[dict, Path]:
        folder.mkdir(parents=True, exist_ok=True)
        records, candidates, sizes, files = {}, {}, {}, []
        for index, name in enumerate(FAKE_POSTERS):
            path = folder / name
            if not path.exists():
                Image.new("RGB", (500, 750), (index * 40, 90, 160)).save(path)
            records[name] = CandidateScore(image_path=path, orig_filename=name)
            candidates[name] = PosterCandidate(
                file_path=f"/{name}",
                width=500,
                height=750,
                aspect_ratio=500 / 750,
                language=None,
                vote_average=0.0,
                vote_count=0,
            )
            sizes[name] = (500, 750)
            files.append(path)
        for stage in ("1-sha256-rejected", "2-ocr-rejected", "errored", "gated", "ranked"):
            shutil.rmtree(folder / stage, ignore_errors=True)
        outcome = runner.run_sync_stages(
            movie_title=FAKE_TITLE,
            out_dir=folder,
            records=records,
            candidate_map=candidates,
            all_files=sorted(files),
            resolution_by_name=sizes,
            timings={},
            feature_extractor=FakeExtractor(aesthetics),  # type: ignore[arg-type]
            ocr_gate=OcrGateContext(
                profile=profile, extra_allowed=list(extra_allowed), tmdb_titles=tmdb_titles
            ),
            progress=progress,
        )
        if outcomes is not None:
            outcomes.append(outcome)
        # What place_ranked does to each ranked poster (no original is fetched here).
        (folder / "ranked").mkdir(exist_ok=True)
        for record in outcome.ranked:
            destination = folder / "ranked" / ranked_filename(record)
            shutil.copy2(record.image_path, destination)
            record.image_path = destination
        payload = runner.build_run_payload(
            movie=SubjectRef(id=1, title=FAKE_TITLE, tmdb_id=1),
            started_at="2026-12-19T00:00:00+00:00",
            status=outcome.status,
            timings={},
            records=records,
            total_duration=1.0,
            run_id="fake",
            review_survivors=outcome.ranked,
            review_order_algorithm=runner.SCORED_REVIEW_ORDER,
        )
        payload["recommendation"] = (
            {
                "orig_filename": outcome.ranked[0].orig_filename,
                "rank": outcome.ranked[0].rank,
                "final_score": outcome.ranked[0].final_score,
                "stack_label": outcome.ranked[0].stack_label,
            }
            if outcome.ranked
            else None
        )
        payload["personalization_mode"] = "personalized"
        payload["scorer"] = "weighted"
        runner.write_run_json(folder / "pipeline_run.json", payload)
        return json.loads((folder / "pipeline_run.json").read_text()), folder

    return run


# ── An outbound proxy and a site behind it, both on this machine ──────────────


class FakeProxy:
    """A forward proxy on 127.0.0.1: ``CONNECT`` opens a tunnel, a request in absolute
    form is passed on in plain HTTP. ``routes`` maps a host name to where it really is
    (``(address, port)``), so a test asks for a public name and reaches a local server.
    Every request it gets is in ``seen`` as ``(method, target, proxy_authorization)``."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[str, int]] = {}
        self.seen: list[tuple[str, str, str | None]] = []
        self.auth: str | None = None
        """The ``Proxy-Authorization`` it requires; None asks for nothing."""
        self.port = 0
        self._server: object = None

    @property
    def targets(self) -> list[str]:
        return [target for _method, target, _auth in self.seen]

    async def start(self) -> None:
        import asyncio

        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]  # type: ignore[attr-defined]

    async def stop(self) -> None:
        self._server.close()  # type: ignore[attr-defined]
        await self._server.wait_closed()  # type: ignore[attr-defined]

    async def _handle(self, reader, writer) -> None:  # type: ignore[no-untyped-def]
        import asyncio
        from urllib.parse import urlsplit

        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        method, target, _version = lines[0].split(" ", 2)
        headers = {
            name.strip().lower(): value.strip()
            for name, value in (line.split(":", 1) for line in lines[1:] if ":" in line)
        }
        self.seen.append((method, target, headers.get("proxy-authorization")))
        if self.auth is not None and headers.get("proxy-authorization") != self.auth:
            writer.write(
                b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                b'Proxy-Authenticate: Basic realm="test"\r\nContent-Length: 0\r\n'
                b"Connection: close\r\n\r\n"
            )
            await writer.drain()
            writer.close()
            return
        host = target.rsplit(":", 1)[0] if method == "CONNECT" else urlsplit(target).hostname
        upstream = self.routes.get(host or "")
        if upstream is None:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            return
        up_reader, up_writer = await asyncio.open_connection(*upstream)
        if method == "CONNECT":
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            parts = urlsplit(target)
            origin_form = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            up_writer.write(f"{method} {origin_form} HTTP/1.1\r\n".encode("latin-1"))
            up_writer.write(("\r\n".join(lines[1:])).encode("latin-1"))
        await writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))


async def _pipe(reader, writer) -> None:  # type: ignore[no-untyped-def]
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


class FakeSite:
    """An HTTP or HTTPS server on 127.0.0.1 answering ``answers[path]`` as ``(status,
    headers, body)``; HTTPS with a self-signed certificate for ``names``, which no client
    trusts unless it accepts any certificate. ``requests`` lists the paths it was asked."""

    def __init__(self, folder: Path, *, tls: bool, names: tuple[str, ...]) -> None:
        self.answers: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.requests: list[str] = []
        self.port = 0
        self._tls = tls
        self._names = names
        self._folder = folder
        self._server: object = None

    def _context(self):  # type: ignore[no-untyped-def]
        import datetime as dt
        import ssl

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, self._names[0])])
        now = dt.datetime.now(dt.UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName([x509.DNSName(n) for n in self._names]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        cert_file, key_file = self._folder / "site.crt", self._folder / "site.key"
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        return context

    async def start(self) -> None:
        import asyncio

        context = self._context() if self._tls else None
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0, ssl=context)
        self.port = self._server.sockets[0].getsockname()[1]  # type: ignore[attr-defined]

    async def stop(self) -> None:
        self._server.close()  # type: ignore[attr-defined]
        await self._server.wait_closed()  # type: ignore[attr-defined]

    async def _handle(self, reader, writer) -> None:  # type: ignore[no-untyped-def]
        import asyncio
        import contextlib

        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            writer.close()
            return
        text = head.decode("latin-1")
        path = text.split("\r\n", 1)[0].split(" ")[1]
        length = next(
            (
                int(line.split(":", 1)[1])
                for line in text.split("\r\n")
                if line.lower().startswith("content-length:")
            ),
            0,
        )
        if length:
            # Read the body: closing with it unread would reset the connection.
            await reader.readexactly(length)
        self.requests.append(path)
        status, headers, body = self.answers.get(path, (404, {}, b""))
        lines = [f"HTTP/1.1 {status} X"]
        lines += [f"{name}: {value}" for name, value in headers.items()]
        lines += [f"Content-Length: {len(body)}", "Connection: close", "", ""]
        writer.write("\r\n".join(lines).encode("latin-1") + body)
        with contextlib.suppress(ConnectionError):
            await writer.drain()
        writer.close()


@pytest.fixture
async def fake_proxy() -> AsyncIterator[FakeProxy]:
    proxy = FakeProxy()
    await proxy.start()
    yield proxy
    await proxy.stop()


@pytest.fixture
async def tls_site(tmp_path: Path) -> AsyncIterator[FakeSite]:
    """An HTTPS site answering for the poster sources' and TMDB's real host names."""
    site = FakeSite(
        tmp_path,
        tls=True,
        names=(
            "posters.test",
            "image.tmdb.org",
            "api.themoviedb.org",
            "assets.fanart.tv",
            "img.mediux.io",
        ),
    )
    await site.start()
    yield site
    await site.stop()


@pytest.fixture
async def plain_site(tmp_path: Path) -> AsyncIterator[FakeSite]:
    site = FakeSite(tmp_path, tls=False, names=("plain.test",))
    await site.start()
    yield site
    await site.stop()
