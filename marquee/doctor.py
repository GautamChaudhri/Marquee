"""`marquee doctor`: report whether this machine can run Marquee.

Every check is read-only. Network checks time out after five seconds, media roots are
inspected through the mount's options, the folder's permission bits, and directory
listings only (never by writing to them), and no secret is ever printed: settings are
reported by name and by whether they are set.

What is checked depends on the role (``MARQUEE_ROLE``, or ``--role``): the ``api`` service
runs no engine work, so the engine's checks are left out, and a read-only library is right
for it; the ``worker`` must be able to write posters. The engine's checks judge the
processor the Settings page's Processor setting chose: the CPU, chosen or found by
``auto``, passes; an NVIDIA GPU chosen but not usable fails. In production
(``MARQUEE_ENVIRONMENT`` is ``production``) a library the worker cannot write is a
failure, not a warning.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx

from marquee.config import pipeline_settings, settings
from marquee.config.app import ENV_FILE
from marquee.fs.mounts import mount_read_only as _mount_read_only
from marquee.fs.mounts import write_blocker
from marquee.maintenance.health import (  # the checks that touch CUDA live there
    CheckResult,
    Status,
    _error_text,
    _scrub,
    _size,
    check_backend,
    check_gpu,
    check_ocr,
    check_onnx_runtime,
    use_processor,
)

Role = Literal["all", "api", "worker"]
ROLES: tuple[Role, ...] = ("all", "api", "worker")

NETWORK_TIMEOUT_S = 5.0
# Media roots live on a network share that mounts on demand; the first listing can be
# slow, and a dead share can hang. Give up and say so rather than wait forever.
MEDIA_LIST_TIMEOUT_S = 15.0

_run_cache: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "_doctor_run_cache", default=None
)


def _cached[T](key: str, loader: Callable[[], T]) -> T:
    """Cache ``loader()`` for the lifetime of a single :func:`run_checks` pass."""
    cache = _run_cache.get()
    if cache is None:
        return loader()
    if key not in cache:
        cache[key] = loader()
    return cache[key]  # type: ignore[no-any-return]


# ── Individual checks ─────────────────────────────────────────────────────


def check_python() -> CheckResult:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] == (3, 12):
        return CheckResult("Python", "PASS", version)
    return CheckResult("Python", "FAIL", f"{version}; Marquee needs 3.12 (run through uv)")


# Radarr's and TMDB's details are not here: they are stored in the database (the Settings
# page), and the environment's lines are only their starting values.
# The API key is not one of them: it lives in the database (check_developer_mode says
# whether one is stored), and API_KEY is only its starting value.
_OPTIONAL_SETTINGS = ("POSTGRES_PASSWORD",)


def check_settings(role: Role = "all") -> CheckResult:
    # An empty MARQUEE_ENV_FILE deliberately selects no file, as in the container, where
    # every setting comes through the environment. A named file that is
    # missing is a mistake.
    if ENV_FILE is None:
        source = "settings come from the environment (MARQUEE_ENV_FILE is empty)"
    elif ENV_FILE.is_file():
        source = ".env found"
    else:
        return CheckResult("Settings", "FAIL", f".env missing: {ENV_FILE}")
    unset = [name for name in _OPTIONAL_SETTINGS if not getattr(settings, name)]
    if unset:
        return CheckResult("Settings", "WARN", f"{source}; unset: {', '.join(unset)}")
    return CheckResult(
        "Settings",
        "PASS",
        f"{source}; environment {settings.MARQUEE_ENVIRONMENT}, role {role}",
    )


def check_data_dir() -> CheckResult:
    data_dir = settings.DATA_DIR
    if not data_dir.is_dir():
        return CheckResult("Data directory", "FAIL", f"{data_dir} does not exist")
    if not os.access(data_dir, os.W_OK | os.X_OK):
        return CheckResult("Data directory", "FAIL", f"{data_dir} is not writable")
    return CheckResult("Data directory", "PASS", f"{data_dir} exists and is writable")


def check_backups() -> CheckResult:
    """Where a deploy keeps the posters it replaced: writable, and what it holds."""
    from marquee.artwork import backup

    name = "Backups"
    backups = settings.backups_dir
    if not backups.exists():
        parent = backups.parent
        if parent.is_dir() and os.access(parent, os.W_OK | os.X_OK):
            return CheckResult(
                name, "PASS", f"{backups} does not exist yet; the first deploy creates it"
            )
        return CheckResult(name, "FAIL", f"{backups} does not exist and cannot be created")
    if not backups.is_dir() or not os.access(backups, os.W_OK | os.X_OK):
        return CheckResult(name, "FAIL", f"{backups} is not a writable folder")
    count, size = backup.summary(backups)
    return CheckResult(
        name, "PASS", f"{backups} is writable; {count} poster backup(s), {_size(size)}"
    )


def _aesthetic_head_present() -> bool:
    path = Path(pipeline_settings.AESTHETIC_MODEL_PATH)
    return path.is_file() or path.with_suffix(".npz").is_file()


def _models_hint(action: str) -> str:
    """How to get a missing model file: the container's start copies it from the image."""
    if settings.production:
        return "restart the container to copy them in (`docker compose restart marquee`)"
    return f"{action} with `marquee models fetch`"


def check_core_models() -> CheckResult:
    present = {
        "CLIP": Path(pipeline_settings.CLIP_MODEL_PATH).is_file(),
        "aesthetic head": _aesthetic_head_present(),
        "face detector": Path(pipeline_settings.FACE_MODEL_PATH).is_file(),
    }
    missing = [name for name, ok in present.items() if not ok]
    if missing:
        return CheckResult(
            "Core models",
            "FAIL",
            f"missing under {settings.models_dir}: {', '.join(missing)}; "
            f"{_models_hint('build them')}",
        )
    return CheckResult("Core models", "PASS", "CLIP, aesthetic head, face detector present")


def check_style_models() -> CheckResult:
    present = {
        "DINOv2": Path(pipeline_settings.DINO_MODEL_PATH).is_file(),
        "YOLO person": Path(pipeline_settings.PERSON_MODEL_PATH).is_file(),
        "zero-shot axes": Path(pipeline_settings.ZEROSHOT_AXES_PATH).is_file(),
    }
    missing = [name for name, ok in present.items() if not ok]
    if missing:
        return CheckResult(
            "Style models",
            "WARN",
            f"missing: {', '.join(missing)}; {_models_hint('build them')}",
        )
    return CheckResult("Style models", "PASS", "DINOv2, YOLO person, zero-shot axes present")


def check_model_manifest() -> CheckResult:
    from marquee.ml import model_manifest

    path = settings.model_manifest_path
    try:
        manifest = model_manifest.load_manifest(path)
    except model_manifest.ManifestError as exc:
        return CheckResult("Model manifest", "FAIL", _error_text(exc))
    if manifest is None:
        return CheckResult("Model manifest", "WARN", f"no {path.name}; {_models_hint('write it')}")
    problems = model_manifest.verify(manifest, settings.DATA_DIR)
    if problems:
        listed = "; ".join(f"{problem.path}: {problem.reason}" for problem in problems)
        return CheckResult("Model manifest", "FAIL", listed)
    return CheckResult(
        "Model manifest", "PASS", f"{len(manifest.entries)} entries match their checksums"
    )


def check_taste_profile() -> CheckResult:
    from marquee.ml.taste_store import NumpyTasteStore

    path = Path(pipeline_settings.TASTE_PROFILE_PATH)
    if not path.is_file():
        return CheckResult(
            "Taste profile", "WARN", f"no {path.name}; build it with `marquee taste seed`"
        )
    try:
        store = NumpyTasteStore(path, expected_model_name=pipeline_settings.AI_MODEL)
        exemplars = store.size
        dino_model = store.dino_model_name if store.has_dino else None
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("Taste profile", "FAIL", f"cannot load {path.name}: {_error_text(exc)}")
    expected_dino = Path(pipeline_settings.DINO_MODEL_PATH).stem
    registered = _cached("registered_profile", _registered_profile)
    if dino_model is not None and dino_model != expected_dino:
        cmd = (
            "marquee taste rebuild --force"
            if registered is not None
            else "marquee taste seed --reuse"
        )
        return CheckResult(
            "Taste profile",
            "FAIL",
            f"DINOv2 embeddings were built with {dino_model}, not {expected_dino}; "
            f"rebuild with `{cmd}`",
        )
    dino = f"DINOv2 embeddings ({dino_model})" if dino_model else "no DINOv2 embeddings"
    summary = f"{exemplars} exemplars, {dino}; {pipeline_settings.AI_MODEL}"
    if registered is None:  # nothing registered yet, or no database to ask
        return CheckResult("Taste profile", "PASS", summary)
    try:
        from marquee.taste.rebuild import file_sha256

        sha = file_sha256(path)
    except OSError as exc:
        return CheckResult("Taste profile", "FAIL", f"cannot read {path.name}: {_error_text(exc)}")
    active_id, active_sha = registered
    if active_sha is None:
        return CheckResult(
            "Taste profile",
            "WARN",
            f"{summary}; no registered build is active (`marquee taste rebuild`)",
        )
    if sha != active_sha:
        return CheckResult(
            "Taste profile",
            "WARN",
            f"{path.name} is not the registered build (profile {active_id}, "
            f"{active_sha[:12]}); it is {sha[:12]}. `marquee taste rebuild` publishes it again",
        )
    return CheckResult("Taste profile", "PASS", f"{summary}; registered build {active_id}")


def _registered_profile() -> tuple[int | None, str | None] | None:
    """The active registered profile's id and hash, ``(None, None)`` when profiles are
    registered but none is active, and ``None`` when none is registered or the database
    cannot say."""
    try:
        import psycopg

        with psycopg.connect(
            settings.database_url_sync, connect_timeout=int(NETWORK_TIMEOUT_S)
        ) as conn:
            (present,) = conn.execute("select to_regclass('taste_profiles')").fetchone()
            if not present:
                return None
            (rows,) = conn.execute("select count(*) from taste_profiles").fetchone()
            if not rows:
                return None
            active = conn.execute(
                "select id, sha256 from taste_profiles where is_active"
            ).fetchone()
    except Exception:  # noqa: BLE001 - doctor reports, never raises; the Database line says why
        return None
    return (int(active[0]), str(active[1])) if active else (None, None)


def check_backup_tools(role: Role = "all") -> CheckResult:
    """pg_dump, pg_restore, and psql, the server's major version or newer. Missing or old
    tools fail the worker in production: it makes the scheduled database dump."""
    from marquee.maintenance import dumps

    name = "Backup tools"
    missing: Status = "FAIL" if settings.production and role == "worker" else "WARN"
    cache = _run_cache.get()
    if cache is not None and "server_major" in cache:
        server: int | None = cache["server_major"]
    else:
        try:
            server = dumps.database_state().server_major
        except dumps.DumpError:
            server = None
    try:
        tools = dumps.find_tools(server)
    except dumps.DumpToolsError as exc:
        return CheckResult(name, missing, _scrub(str(exc)))
    found = f"pg_dump, pg_restore, psql {tools.major}"
    if server is None:
        return CheckResult(
            name, "WARN", f"{found}; the database does not answer, so its version is unknown"
        )
    return CheckResult(name, "PASS", f"{found}; the database server is {server}")


def _age(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    return f"{hours:.1f} h" if hours < 48 else f"{hours / 24:.1f} days"


def _saved_settings() -> dict[str, Any]:
    """The Settings page's values (saved, else the environment's); the environment's alone
    when the database does not answer."""
    import asyncio

    from marquee.library import app_settings

    try:
        return asyncio.run(app_settings.read_all_with_own_engine())
    except Exception:  # noqa: BLE001 - doctor reports, never raises; Database says why
        return app_settings.fallbacks()


def check_db_dumps(now: datetime | None = None) -> CheckResult:
    """The newest database dump and its age, against the backup interval."""
    from marquee.maintenance import dumps

    name = "Database dumps"
    interval = int(_cached("saved_settings", _saved_settings)["db_backup_interval_hours"])
    folder = settings.db_backups_dir
    try:
        found = dumps.list_dumps()
    except OSError as exc:
        return CheckResult(name, "WARN", f"cannot list {folder}: {_error_text(exc)}")
    off = "the scheduled dump is off (backup interval 0)"
    if not found:
        if interval <= 0:
            return CheckResult(name, "WARN", f"none in {folder}, and {off}")
        return CheckResult(
            name, "WARN", f"none yet in {folder}; the worker makes one when it starts"
        )
    newest = found[0]
    now = now or datetime.now(UTC)
    detail = (
        f"newest {newest.name}, {_size(newest.size_bytes)}, {_age(now - newest.made_at)} old; "
        f"{len(found)} dump(s) in {folder}"
    )
    if interval <= 0:
        return CheckResult(name, "WARN", f"{detail}; {off}")
    if dumps.stale(newest, interval, now):
        return CheckResult(
            name,
            "WARN",
            f"{detail}; older than two intervals ({2 * interval} h): is the backup job failing?",
        )
    return CheckResult(name, "PASS", f"{detail}; one every {interval} h")


def check_database() -> CheckResult:
    target = (
        f"{settings.POSTGRES_USER}@{settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}"
        f"/{settings.POSTGRES_DB}"
    )
    try:
        import psycopg

        from marquee.db import migrate

        head = migrate.head_revision()
        with psycopg.connect(
            settings.database_url_sync, connect_timeout=int(NETWORK_TIMEOUT_S)
        ) as conn:
            (one,) = conn.execute("select 1").fetchone()
            server = conn.info.parameter_status("server_version")
            (versioned,) = conn.execute("select to_regclass('alembic_version')").fetchone()
            revision = (
                conn.execute("select version_num from alembic_version").fetchone()
                if versioned
                else None
            )
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("Database", "FAIL", f"{target}: {_error_text(exc)}")
    if one != 1:
        return CheckResult("Database", "FAIL", f"{target}: select 1 returned {one!r}")
    if (cache := _run_cache.get()) is not None and server:
        major_text = server.split(".", 1)[0].split(" ", 1)[0]
        if major_text.isdigit():
            cache["server_major"] = int(major_text)
    current = revision[0] if revision else None
    reached = f"{target}; select 1 ok; PostgreSQL {server}"
    if current != head:
        return CheckResult(
            "Database",
            "WARN",
            f"{reached}; schema at {current or 'no revision'}, newest is {head}; "
            "run `marquee db upgrade`",
        )
    return CheckResult("Database", "PASS", f"{reached}; schema at {current} (newest)")


def check_worker() -> CheckResult:
    """Whether a worker holds the single-worker lock, and what the queue holds."""
    import asyncio

    from sqlalchemy.exc import ProgrammingError

    from marquee.db.engine import create_engine, create_session_factory
    from marquee.jobs.queries import WorkerStatus, worker_status

    async def read() -> WorkerStatus:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                return await worker_status(session)
        finally:
            await engine.dispose()

    try:
        status = asyncio.run(read())
    except ProgrammingError:
        return CheckResult("Worker", "WARN", "no job tables; run `marquee db upgrade`")
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult("Worker", "FAIL", f"cannot read the queue: {_error_text(exc)}")
    queue = f"{status.queued} queued, {status.running_jobs} running, {status.failed} failed"
    if not status.running:
        return CheckResult("Worker", "WARN", f"no worker running (`marquee worker`); {queue}")
    since = (
        status.since.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if status.since else "unknown"
    )
    return CheckResult("Worker", "PASS", f"running since {since}; {queue}")


def _run_with_timeout[T](func: Callable[[], T], timeout: float) -> T:
    """Run ``func`` in a daemon thread so a hung network mount cannot hang doctor."""
    outcome: dict[str, object] = {}

    def target() -> None:
        try:
            outcome["value"] = func()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller's thread
            outcome["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"no answer after {timeout:.0f} s")
    if "error" in outcome:
        raise outcome["error"]  # type: ignore[misc]
    return outcome["value"]  # type: ignore[return-value]


# How many of a movie root's folders its line names.
SHOWN_FOLDERS = 4


def _subdirectories(path: Path) -> list[Path]:
    """Visible subdirectories; hidden ones (such as app state folders) are not titles."""
    with os.scandir(path) as entries:
        return sorted(
            Path(entry.path)
            for entry in entries
            if entry.is_dir() and not entry.name.startswith(".")
        )


def _write_blocker(root: Path) -> str | None:
    """:func:`marquee.fs.mounts.write_blocker`, through this module's mount reader (which the
    tests replace)."""
    blocker = write_blocker(root, read_only=lambda path: _mount_read_only(path))
    return blocker and blocker[0].lower() + blocker[1:]


def _describe_root(root: Path, role: Role = "all") -> tuple[Status, str]:
    if not root.exists():
        return "FAIL", f"{root}: missing (is the share mounted?)"
    if not root.is_dir() or not os.access(root, os.R_OK | os.X_OK):
        return "FAIL", f"{root}: not a readable directory"
    # Only the top level: Radarr's root folders, or its movies, may sit at any depth below.
    folders = _subdirectories(root)
    if not folders:
        return "FAIL", f"{root}: empty (is the share mounted?)"
    names = ", ".join(folder.name for folder in folders[:SHOWN_FOLDERS])
    more = ", …" if len(folders) > SHOWN_FOLDERS else ""
    detail = (
        f"{root}: {len(folders)} {'folder' if len(folders) == 1 else 'folders'} ({names}{more})"
    )
    blocker = _write_blocker(root)
    if blocker is None:
        return "PASS", f"{detail}; writable" if role == "worker" else detail
    if role == "api":
        return "PASS", f"{detail}; {blocker}, as the api needs (it only reads)"
    if role == "worker":
        status: Status = "FAIL" if settings.production else "WARN"
        return status, f"{detail}; not writable ({blocker}), so the worker cannot deploy"
    return "WARN", f"{detail}; readable but not writable ({blocker})"


def _stored_folders() -> tuple[Any, ...] | None:
    """The library folders saved on the Settings page; ``None`` when the database cannot
    say (the Database check says why)."""
    import asyncio

    from marquee.library.library_folders import stored_with_own_engine

    try:
        return asyncio.run(stored_with_own_engine())
    except Exception:  # noqa: BLE001 - doctor reports, never raises
        return None


def _stored_mappings() -> tuple[Any, ...] | None:
    """The mappings saved on the Settings page on top of the environment's pairs; ``None``
    when the database cannot say (the Database check says why)."""
    import asyncio

    from marquee.library.library_folders import MAPPINGS_KEY, stored_with_own_engine

    try:
        return asyncio.run(stored_with_own_engine(MAPPINGS_KEY))
    except Exception:  # noqa: BLE001 - doctor reports, never raises
        return None


def _library_folders() -> Any:
    """The library folders that apply, combined as the resolver combines them
    (:mod:`marquee.library.library_folders`): the environment's pairs with the page's
    mappings on top when ``MOVIE_ROOTS`` is set (its pairs alone when the database does not
    answer), otherwise the saved ones. ``None`` when only the database could say and it
    does not answer. A mistake in the environment's pairs raises
    :class:`~marquee.fs.paths.PathMappingError`."""
    from marquee.fs.paths import SOURCE_SETTINGS, PathMapper
    from marquee.library.library_folders import SOURCE_NONE, Folders, combine

    if settings.MOVIE_ROOTS:
        environment = PathMapper.from_settings(settings).pairs
        saved = _cached("library_folder_mappings", _stored_mappings)
        return combine(environment, saved or (), settings.MOVIE_ROOTS)
    stored = _cached("library_folders", _stored_folders)
    if stored is None:
        return None
    return Folders(SOURCE_SETTINGS if stored else SOURCE_NONE, tuple(stored))


SET_IN_WEB_APP = "Set it in the web app: setup, or Settings, Connections"
"""What a check of something not set up yet adds: where it is set."""


def check_media_roots(role: Role = "all") -> CheckResult:
    from marquee.fs.paths import NOT_SET, PathMappingError

    unused = 0
    if settings.MOVIE_ROOTS:
        try:
            folders = _library_folders()
        except PathMappingError:
            # The Path mapping check names the mistake; the folders are still worth looking at.
            roots = list(settings.MOVIE_ROOTS)
        else:
            roots = list(folders.local_roots)
            unused = len(folders.ignored)
    else:
        try:
            folders = _library_folders()
        except PathMappingError as exc:
            return CheckResult("Media roots", "FAIL", _error_text(exc))
        if folders is None:
            return CheckResult(
                "Media roots", "FAIL", "library folders not read: the database does not answer"
            )
        roots = list(folders.local_roots)
    if not roots:
        return CheckResult("Media roots", "FAIL", f"{NOT_SET}. {SET_IN_WEB_APP}")
    statuses: list[Status] = []
    details: list[str] = []
    for root in roots:
        try:
            status, detail = _run_with_timeout(
                lambda root=root: _describe_root(root, role), MEDIA_LIST_TIMEOUT_S
            )
        except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
            status, detail = "FAIL", f"{root}: {_error_text(exc)} (share unreachable?)"
        statuses.append(status)
        details.append(detail)
    if unused:
        statuses.append("WARN")
        details.append(
            f"{unused} saved {'mapping' if unused == 1 else 'mappings'} not used: outside "
            "MOVIE_ROOTS"
        )
    worst: Status = "FAIL" if "FAIL" in statuses else "WARN" if "WARN" in statuses else "PASS"
    return CheckResult("Media roots", worst, "; ".join(details))


def _http_check(
    name: str,
    configured: bool,
    request: Callable[[httpx.Client], httpx.Response],
    describe: Callable[[httpx.Response], str],
    *,
    verify: bool = True,
) -> CheckResult:
    if not configured:
        return CheckResult(name, "WARN", f"not configured. {SET_IN_WEB_APP}")
    try:
        with _client(verify=verify) as client:
            response = request(client)
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult(name, "FAIL", f"unreachable: {_error_text(exc)}")
    if response.status_code in (401, 403):
        return CheckResult(name, "FAIL", f"refused: HTTP {response.status_code}")
    if response.status_code != 200:
        return CheckResult(name, "FAIL", f"unexpected HTTP {response.status_code}")
    return CheckResult(name, "PASS", describe(response))


def _stored_connections() -> tuple[Any, str | None]:
    """Radarr's stored details and TMDB's stored token (imported once from the environment
    when the database has none). Either is None when not set or not readable."""
    import asyncio

    from marquee.library.connections import resolve_with_own_engine

    try:
        return asyncio.run(resolve_with_own_engine())
    except Exception:  # noqa: BLE001 - doctor reports, never raises; Database says why
        return None, None


def _stored_proxy() -> Any:
    """The outbound proxy saved on the Settings page, or None (also when the database does
    not answer: Database says why)."""
    import asyncio

    from marquee.library.proxy_settings import resolve_with_own_engine

    try:
        return asyncio.run(resolve_with_own_engine())
    except Exception:  # noqa: BLE001 - doctor reports, never raises
        return None


def _client(*, verify: bool = True) -> httpx.Client:
    """A client for one check: through the saved outbound proxy, as the app's own requests
    go; ``verify`` false accepts any certificate (Radarr's switch)."""
    from marquee.config import remember_secret
    from marquee.integrations.http_proxy import sync_transport

    proxy = _cached("proxy", _stored_proxy)
    if proxy is not None:
        remember_secret(proxy.password)
    return httpx.Client(
        timeout=NETWORK_TIMEOUT_S,
        follow_redirects=False,
        transport=sync_transport(proxy, verify=verify),
    )


def _connections() -> tuple[Any, str | None]:
    """The stored details, each secret remembered so every error text here blanks it."""
    from marquee.config import remember_secret

    radarr, token = _cached("connections", _stored_connections)
    remember_secret(token)
    if radarr is not None:
        remember_secret(radarr.api_key)
    return radarr, token


def check_tmdb() -> CheckResult:
    _, token = _connections()
    return _http_check(
        "TMDB",
        token is not None,
        lambda client: client.get(
            "https://api.themoviedb.org/3/authentication",
            headers={"Authorization": f"Bearer {token}"},
        ),
        lambda _response: "authenticated",
    )


def _arr_check(
    name: str, url: str | None, api_key: str | None, *, verify: bool = True
) -> CheckResult:
    def request(client: httpx.Client) -> httpx.Response:
        return client.get(
            f"{url.rstrip('/')}/api/v3/system/status",  # type: ignore[union-attr]
            headers={"X-Api-Key": api_key or ""},
        )

    def describe(response: httpx.Response) -> str:
        version = response.json().get("version", "unknown")
        return f"authenticated; {name} {version}"

    return _http_check(name, bool(url) and api_key is not None, request, describe, verify=verify)


def check_radarr() -> CheckResult:
    radarr, _ = _connections()
    if radarr is None:
        return _arr_check("Radarr", None, None)
    return _arr_check("Radarr", radarr.address, radarr.api_key, verify=radarr.verify_tls)


def _radarr_root_folders(radarr: Any) -> object:
    """Radarr's root folders, as Radarr reports them."""
    with _client(verify=radarr.verify_tls) as client:
        response = client.get(
            f"{radarr.address}/api/v3/rootfolder", headers={"X-Api-Key": radarr.api_key}
        )
    response.raise_for_status()
    return response.json()


def check_path_mapping() -> CheckResult:
    """Every root folder Radarr reports must map, through the library folders, to a folder
    here."""
    from marquee.fs.paths import NOT_SET, FoldersNotSetError, PathMappingError
    from marquee.library.sync import SyncPathError, check_root_folders

    name = "Path mapping"
    radarr, _ = _connections()
    if radarr is None:
        return CheckResult(name, "WARN", f"Radarr not configured. {SET_IN_WEB_APP}")
    try:
        folders = _library_folders()
        if folders is None:
            return CheckResult(
                name, "FAIL", "library folders not read: the database does not answer"
            )
        mapper = folders.mapper()
    except FoldersNotSetError:
        return CheckResult(name, "FAIL", f"{NOT_SET}. {SET_IN_WEB_APP}")
    except PathMappingError as exc:
        return CheckResult(name, "FAIL", _error_text(exc))
    try:
        root_folders = _radarr_root_folders(radarr)
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult(name, "FAIL", f"cannot list Radarr's root folders: {_error_text(exc)}")
    try:
        checked = _run_with_timeout(
            lambda: check_root_folders(root_folders, mapper), MEDIA_LIST_TIMEOUT_S
        )
    except SyncPathError as exc:
        return CheckResult(name, "FAIL", _scrub(str(exc)))
    except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
        return CheckResult(name, "FAIL", f"{_error_text(exc)} (share unreachable?)")
    return CheckResult(name, "PASS", f"{checked} Radarr root folders map to folders here")


def _key_stored() -> bool | None:
    """Whether the API key is stored in the database; None when the database does not
    answer (the Database check says why). Never stores one."""
    import asyncio

    from marquee.library.api_access import stored_with_own_engine

    try:
        return asyncio.run(stored_with_own_engine())
    except Exception:  # noqa: BLE001 - doctor reports, never raises
        return None


def check_developer_mode() -> CheckResult:
    """Developer mode, a stored switch: while on, the API needs no credential. While off,
    whether the key the API needs is stored."""
    name = "Developer mode"
    if _cached("saved_settings", _saved_settings).get("developer_mode"):
        return CheckResult(
            name,
            "WARN",
            "on: the API needs no key or session and serves /docs; turn it off on the "
            "Settings page, General tab",
        )
    stored = _key_stored()
    if stored is False:
        return CheckResult(
            name,
            "WARN",
            "off, and no API key is stored yet: the API stores one at its first start "
            "(API_KEY when set, else a new one); `marquee api-key show` prints it",
        )
    if stored is None:
        return CheckResult(name, "PASS", "off")
    return CheckResult(name, "PASS", "off: the API needs the key, kept in the database")


CHECKS: tuple[Callable[[], CheckResult], ...] = (
    check_python,
    check_settings,
    check_developer_mode,
    check_data_dir,
    check_backups,
    check_core_models,
    check_style_models,
    check_model_manifest,
    check_taste_profile,
    check_onnx_runtime,
    check_gpu,
    check_ocr,
    check_backend,
    check_database,
    check_backup_tools,
    check_db_dumps,
    check_worker,
    check_media_roots,
    check_tmdb,
    check_radarr,
    check_path_mapping,
)
# The engine's checks; the api service runs no GPU work and has no GPU.
ENGINE_CHECKS = frozenset({check_onnx_runtime, check_gpu, check_ocr, check_backend})
# Checks whose answer depends on the role.
ROLE_CHECKS = frozenset({check_settings, check_media_roots, check_backup_tools})


def run_checks(role: Role | None = None, *, engine: bool = True) -> list[CheckResult]:
    """Every check for ``role`` (default: ``MARQUEE_ROLE``). ``engine=False`` leaves out the
    checks that touch CUDA, which the Settings page's health check runs in the worker."""
    role = role or settings.MARQUEE_ROLE
    token = _run_cache.set({})
    results: list[CheckResult] = []
    try:
        if role != "api" and engine:
            use_processor(_cached("saved_settings", _saved_settings).get("processor", "auto"))
        for check in CHECKS:
            if (role == "api" or not engine) and check in ENGINE_CHECKS:
                continue
            try:
                found = check(role) if check in ROLE_CHECKS else check()  # type: ignore[call-arg]
                results.extend(found if isinstance(found, list) else [found])
            except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
                results.append(
                    CheckResult(check.__name__, "FAIL", f"check crashed: {_error_text(exc)}")
                )
    finally:
        _run_cache.reset(token)
    return results


def render_table(results: list[CheckResult]) -> str:
    width = max(len(result.name) for result in results)
    lines = [f"{'Check'.ljust(width)}  Status  Detail", f"{'-' * width}  ------  ------"]
    lines += [f"{r.name.ljust(width)}  {r.status:<6}  {r.detail}" for r in results]
    return "\n".join(lines)


def main(*, as_json: bool = False, role: Role | None = None) -> int:
    """Run every check, print the report, and return the process exit code.

    While the checks run, whatever a library prints on standard output goes to standard
    error instead (ONNX Runtime prints its fall-back from CUDA to the CPU there), so standard
    output holds the report alone and ``--json`` stays one JSON document.
    """
    # PaddlePaddle's own warnings (libcuda not found by name under WSL, its device notes)
    # go to standard error from C++ and say nothing the OCR line does not. Read when Paddle
    # is first imported; errors still show.
    os.environ.setdefault("GLOG_minloglevel", "2")
    with contextlib.redirect_stdout(sys.stderr):
        results = run_checks(role)
    if as_json:
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        print(render_table(results))
    return 1 if any(result.status == "FAIL" for result in results) else 0
