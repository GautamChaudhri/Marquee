from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from marquee import cli
from marquee.config import settings


def test_run_arguments() -> None:
    args = cli._build_parser().parse_args(["run", "Die Hard", "--year", "1988", "--json"])

    assert (args.command, args.title, args.year, args.movie_id, args.no_wait, args.json) == (
        "run",
        "Die Hard",
        1988,
        None,
        False,
        True,
    )


def test_run_with_a_movie_id_and_no_wait() -> None:
    args = cli._build_parser().parse_args(["run", "Die Hard", "--movie-id", "12", "--no-wait"])

    assert (args.movie_id, args.no_wait) == (12, True)


@pytest.mark.parametrize(
    "argv",
    [["run"], ["run", "Die Hard", "--year", "eighty-eight"], ["run", "X", "--tmdb-id", "562"]],
)
def test_run_rejects_bad_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(argv)
    assert exc.value.code == 2


# ── marquee db ────────────────────────────────────────────────────────────


def test_db_revision_needs_a_message() -> None:
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(["db", "revision"])
    assert exc.value.code == 2


@pytest.mark.parametrize(("current", "code"), [("0001", 0), (None, 1)])
def test_db_status_exits_1_unless_at_head(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    current: str | None,
    code: int,
) -> None:
    from marquee.db import migrate

    monkeypatch.setattr(
        migrate, "status", lambda: migrate.MigrationStatus(current=current, head="0001")
    )
    assert cli.main(["db", "status"]) == code
    out = capsys.readouterr().out
    assert f"revision  {current or 'none'}" in out
    assert "head      0001" in out


def test_db_errors_never_show_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sqlalchemy.exc import OperationalError

    from marquee.db import migrate

    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", SecretStr("db-password-value"))

    def failing_status() -> migrate.MigrationStatus:
        raise OperationalError("select 1", {}, Exception("auth failed for db-password-value"))

    monkeypatch.setattr(migrate, "status", failing_status)
    assert cli.main(["db", "status"]) == 1
    captured = capsys.readouterr()
    assert "db-password-value" not in captured.out + captured.err
    assert "marquee db status:" in captured.err


def test_db_backup_makes_a_manual_dump_and_backups_lists_them(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import json
    from datetime import UTC, datetime

    from marquee.maintenance import dumps

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    made: list[str] = []

    def make_dump(kind: str, **_: object) -> dumps.DumpResult:
        made.append(kind)
        name = dumps.dump_name(kind, datetime(2026, 11, 26, 12, tzinfo=UTC), "0006")  # type: ignore[arg-type]
        settings.db_backups_dir.mkdir(parents=True, exist_ok=True)
        (settings.db_backups_dir / name).write_bytes(b"12345")
        return dumps.DumpResult(name, kind, 5, "b" * 64, "0006", 1.25, 19, 19)  # type: ignore[arg-type]

    monkeypatch.setattr(dumps, "make_dump", make_dump)

    assert cli.main(["db", "backup"]) == 0
    out = capsys.readouterr().out
    assert made == ["manual"]
    assert "file      manual-20261126T120000Z-0006.dump" in out
    assert f"sha256    {'b' * 64}" in out
    assert "revision  0006" in out

    assert cli.main(["db", "backups"]) == 0
    out = capsys.readouterr().out
    assert "manual       0006" in out and out.splitlines()[-1] == "1 dump(s), 5 bytes"
    assert cli.main(["db", "backups", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [(d["name"], d["kind"], d["revision"]) for d in listed] == [
        ("manual-20261126T120000Z-0006.dump", "manual", "0006")
    ]


def test_db_backup_failures_say_why_without_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.maintenance import dumps

    def make_dump(kind: str, **_: object) -> dumps.DumpResult:
        raise dumps.DumpToolsError("pg_dump is not installed")

    monkeypatch.setattr(dumps, "make_dump", make_dump)
    assert cli.main(["db", "backup"]) == 1
    assert capsys.readouterr().err == "marquee db backup: pg_dump is not installed\n"


def test_db_restore_finds_a_dump_by_name_and_says_what_to_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from marquee.maintenance import dumps

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    seen: dict[str, object] = {}

    def restore(path: Path, *, confirmed: bool, worker_holds_lock: object) -> dumps.RestoreResult:
        seen.update(path=path, confirmed=confirmed)
        return dumps.RestoreResult(
            file=path.name,
            restored_revision="0006",
            revision_now="0007",
            pre_restore="pre-restore-20261126T120000Z.dump",
            pre_restore_deleted=["pre-restore-20261120T120000Z.dump"],
            upgraded=True,
            seconds=2.5,
        )

    monkeypatch.setattr(dumps, "restore", restore)
    name = "marquee-20261126T110000Z-0006.dump"

    assert cli.main(["db", "restore", name, "--yes"]) == 0
    out = capsys.readouterr().out
    assert seen == {"path": settings.db_backups_dir / name, "confirmed": True}
    assert "before    saved as pre-restore-20261126T120000Z.dump" in out
    assert "restored  revision 0006" in out and "migrated  to revision 0007" in out
    assert "Next: run `marquee doctor`" in out


def test_db_restore_refusals_exit_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from marquee.maintenance import dumps

    def restore(path: Path, *, confirmed: bool, worker_holds_lock: object) -> dumps.RestoreResult:
        assert not confirmed
        raise dumps.RestoreRefusedError("a restore replaces everything; add --yes to go ahead")

    monkeypatch.setattr(dumps, "restore", restore)
    assert cli.main(["db", "restore", str(tmp_path / "x.dump")]) == 1
    assert capsys.readouterr().err == (
        "marquee db restore: a restore replaces everything; add --yes to go ahead\n"
    )


def test_db_restore_prints_its_header_before_a_refusal_when_piped(tmp_path: Path) -> None:
    """Standard output and standard error in one pipe, as `... 2>&1 | less` gives them."""
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from marquee.cli import main; sys.exit(main(sys.argv[1:]))",
            "db",
            "restore",
            str(tmp_path / "x.dump"),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert lines[0].startswith("database  ")
    assert lines[1] == f"dump      {tmp_path / 'x.dump'}"
    assert lines[2] == (
        "marquee db restore: a restore replaces everything in the database with the dump; "
        "add --yes to go ahead"
    )


def test_retention_dry_run_lists_every_item_per_rule(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    from datetime import UTC, datetime

    from marquee.maintenance import retention

    seen: list[bool] = []

    async def fake_run(session: object, *, dry_run: bool = False) -> retention.Report:
        seen.append(dry_run)
        return retention.Report(
            now=datetime(2027, 3, 1, tzinfo=UTC),
            dry_run=dry_run,
            items=[
                retention.Item("runs", "run 12 (00000012-heat)", 2048, 41),
                retention.Item("thumbnails", "cache/thumbs/x-320.jpg", 5),
            ],
            kept=["leftovers: ml/residuals/.pending-x.json is kept: the next taste rebuild"],
        )

    monkeypatch.setattr(retention, "run", fake_run)

    assert cli.main(["retention", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert seen == [True]
    assert (
        "runs an answer replaced, and old blind evaluation runs: would delete 1, 2,048 bytes, "
        in out
    )
    assert "  run 12 (00000012-heat)" in out and "  cache/thumbs/x-320.jpg" in out
    assert "finished jobs and their events: would delete 0, 0 bytes" in out
    assert "kept      leftovers: ml/residuals/.pending-x.json" in out
    assert out.splitlines()[-1] == "dry run: would delete 2 item(s), 2,053 bytes"

    assert cli.main(["retention", "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert seen == [True, False]
    assert [item["name"] for item in printed["items"]] == [
        "run 12 (00000012-heat)",
        "cache/thumbs/x-320.jpg",
    ]


def test_every_retention_rule_has_a_label() -> None:
    from marquee.maintenance import retention

    assert set(cli._RULE_LABELS) == set(retention.RULES)
    assert cli._RULE_LABELS["run_copies"] == "copies in run stage folders"
    assert cli._RULE_LABELS["run_slim"] == "large copies of runs answered over 30 days ago"


def test_retention_refusals_exit_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.maintenance import retention

    async def refuses(session: object, *, dry_run: bool = False) -> retention.Report:
        raise retention.RetentionRefusedError("the movie root /m is inside the data folder /m")

    monkeypatch.setattr(retention, "run", refuses)
    assert cli.main(["retention", "--dry-run"]) == 1
    assert "marquee retention: the movie root /m is inside" in capsys.readouterr().err


# ── marquee sync ──────────────────────────────────────────────────────────


def _sync_returns(monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
    from marquee.library import sync

    async def fake(*, dry_run: bool = False, cancel: object = None) -> object:
        if isinstance(outcome, Exception):
            raise outcome
        outcome.dry_run = dry_run  # type: ignore[attr-defined]
        return outcome

    monkeypatch.setattr(sync, "sync_from_settings", fake)


def test_sync_prints_the_report_and_exits_0(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.library.sync import SyncReport

    report = SyncReport(dry_run=False, movies_listed=3, created=3, with_file=2, posters_found=2)
    report.folders_without_movie = ["4K/Extra (2020)"]
    _sync_returns(monkeypatch, report)
    assert cli.main(["sync", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "3 created" in out
    assert "4K/Extra (2020)" in out
    assert "nothing was written" in out


def test_sync_json(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from marquee.library.sync import SyncReport

    _sync_returns(monkeypatch, SyncReport(dry_run=False, created=1))
    assert cli.main(["sync", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["created"] == 1


def test_sync_exits_1_when_a_movie_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    from marquee.library.sync import SyncReport

    _sync_returns(monkeypatch, SyncReport(dry_run=False, failed=1, failed_radarr_ids=[7]))
    assert cli.main(["sync"]) == 1


def test_sync_exits_1_when_the_path_check_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.library.sync import SyncPathError

    _sync_returns(monkeypatch, SyncPathError("Radarr's root folder /data/movies/4K is missing"))
    assert cli.main(["sync"]) == 1
    assert "marquee sync: Radarr's root folder /data/movies/4K" in capsys.readouterr().err


# ── marquee api ───────────────────────────────────────────────────────────


def test_api_defaults_to_the_configured_address(monkeypatch: pytest.MonkeyPatch) -> None:
    from marquee.api import app

    served: list[tuple[str, int]] = []
    monkeypatch.setattr(app, "serve", lambda host, port: served.append((host, port)))
    monkeypatch.setattr(settings, "API_KEY", SecretStr("k"))
    monkeypatch.setattr(settings, "API_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "API_PORT", 8000)
    assert cli.main(["api"]) == 0
    assert cli.main(["api", "--host", "0.0.0.0", "--port", "9000"]) == 0
    assert served == [("127.0.0.1", 8000), ("0.0.0.0", 9000)]


def test_api_starts_without_an_environment_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The key lives in the database; with none there and no API_KEY, the API makes one.
    from marquee.api import app

    served: list[tuple[str, int]] = []
    monkeypatch.setattr(app, "serve", lambda host, port: served.append((host, port)))
    monkeypatch.setattr(cli, "_stored_log_level", lambda: "info")
    monkeypatch.setattr(settings, "API_KEY", None)
    assert cli.main(["api"]) == 0
    assert served == [(settings.API_HOST, settings.API_PORT)]
    assert "API_KEY" not in capsys.readouterr().err


# ── marquee api-schema ────────────────────────────────────────────────────


def test_api_schema_writes_the_document_and_checks_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.api.app import openapi_document

    target = tmp_path / "openapi.json"
    assert cli.main(["api-schema", "--check", "--output", str(target)]) == 1
    assert "is not current" in capsys.readouterr().err
    assert not target.exists()

    assert cli.main(["api-schema", "--output", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == openapi_document()
    assert cli.main(["api-schema", "--check", "--output", str(target)]) == 0
    assert "is current" in capsys.readouterr().out

    target.write_text(openapi_document().replace("Marquee", "Other"), encoding="utf-8")
    assert cli.main(["api-schema", "--check", "--output", str(target)]) == 1
    assert cli.main(["api-schema", "--output", str(tmp_path / "no" / "such.json")]) == 1


def test_the_committed_api_schema_is_current() -> None:
    """The web app's types come from frontend/openapi.json: it must be what the API says."""
    from marquee.api.app import openapi_document

    committed = Path(__file__).resolve().parents[1] / "frontend" / "openapi.json"
    assert committed.read_text(encoding="utf-8") == openapi_document(), (
        "frontend/openapi.json is out of date: run `uv run marquee api-schema`"
    )


def test_the_api_schema_does_not_depend_on_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.api.app import openapi_document

    monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", "development")
    development = openapi_document()
    monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", "production")
    assert openapi_document() == development


# ── marquee worker and marquee jobs ───────────────────────────────────────


def test_worker_and_jobs_arguments() -> None:
    parse = cli._build_parser().parse_args
    assert parse(["worker"]).drain is False
    assert parse(["worker", "--drain"]).drain is True
    listed = parse(["jobs", "list", "--state", "failed", "--kind", "library_sync", "--json"])
    assert (listed.jobs_command, listed.state, listed.kind, listed.json) == (
        "list",
        "failed",
        "library_sync",
        True,
    )
    queued = parse(["jobs", "enqueue", "gpu_selftest", "--payload", '{"title": "Die Hard"}'])
    assert (queued.kind, queued.payload, queued.priority) == (
        "gpu_selftest",
        '{"title": "Die Hard"}',
        0,
    )
    assert parse(["jobs", "cancel", "7"]).id == 7
    assert parse(["jobs", "retry", "7"]).id == 7
    assert parse(["jobs", "show", "7"]).id == 7


@pytest.mark.parametrize(
    "argv",
    [["jobs"], ["jobs", "list", "--state", "lost"], ["jobs", "cancel", "x"], ["jobs", "show"]],
)
def test_jobs_rejects_bad_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(argv)
    assert exc.value.code == 2


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["jobs", "enqueue", "nope"], "unknown job kind 'nope'; one of library_sync"),
        (["jobs", "enqueue", "gpu_selftest", "--payload", "{"], "--payload is not JSON"),
        (["jobs", "enqueue", "gpu_selftest", "--payload", "[1]"], "must be a JSON object"),
    ],
)
def test_jobs_enqueue_checks_before_it_connects(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 1
    assert message in capsys.readouterr().err


@pytest.fixture
def jobs_database(monkeypatch: pytest.MonkeyPatch, database_url: str) -> object:
    """Settings pointed at the test database; the job tables are emptied afterwards."""
    import psycopg
    from sqlalchemy.engine import make_url

    parsed = make_url(database_url)
    monkeypatch.setattr(settings, "POSTGRES_USER", parsed.username)
    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", SecretStr(parsed.password or ""))
    monkeypatch.setattr(settings, "POSTGRES_HOST", parsed.host)
    monkeypatch.setattr(settings, "POSTGRES_PORT", parsed.port)
    monkeypatch.setattr(settings, "POSTGRES_DB", parsed.database)
    yield
    from marquee.db.base import Base

    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {', '.join(Base.metadata.tables)} RESTART IDENTITY CASCADE")


@pytest.mark.db
def test_jobs_commands_end_to_end(
    jobs_database: object, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    code, out, err = run("jobs", "enqueue", "library_sync")
    assert (code, out, err) == (0, "job 1 library_sync queued\n", "")
    assert run("jobs", "enqueue", "library_sync")[1] == (
        "job 1 library_sync already queued; not queued again\n"
    )
    code, out, _ = run("jobs", "enqueue", "gpu_selftest", "--payload", '{"title": "Die Hard"}')
    assert code == 0 and out.endswith(" gpu_selftest queued\n")
    probe = out.split()[1]

    code, out, _ = run("jobs", "list")
    assert code == 0
    assert out.splitlines()[1].split()[:4] == [probe, "gpu_selftest", "queued", "0/1"]
    assert out.splitlines()[-1] == "2 of 2 job(s)"
    listed = json.loads(run("jobs", "list", "--kind", "gpu_selftest", "--json")[1])
    assert [(job["id"], job["payload"]) for job in listed] == [(int(probe), {"title": "Die Hard"})]

    assert run("jobs", "cancel", probe)[1] == f"job {probe} gpu_selftest cancelled\n"
    assert run("jobs", "retry", probe)[1] == f"job {probe} gpu_selftest queued again\n"

    code, out, _ = run("jobs", "show", probe)
    assert code == 0
    assert "state     queued" in out
    assert [line.split()[3] for line in out.split("events\n")[1].splitlines()] == [
        "queued",
        "cancelled",
        "retried",
    ]

    assert run("jobs", "show", "999") == (1, "", "marquee jobs show: no job 999\n")
    code, _, err = run("jobs", "retry", "1")
    assert code == 1
    assert "Job 1: Queued. Only a failed or canceled job can be retried." in err


# ── marquee run ───────────────────────────────────────────────────────────


def _add_movie(radarr_id: int, title: str, year: int, **values: object) -> int:
    import psycopg

    columns = {
        "radarr_id": radarr_id,
        "title": title,
        "sort_title": title.lower(),
        "year": year,
        "radarr_path": f"/radarr/{title} ({year})",
        "has_file": True,
        "tmdb_id": 500 + radarr_id,
        **values,
    }
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        row = conn.execute(
            f"insert into movies ({names}, tmdb_enriched_at, last_seen_at) "
            f"values ({marks}, now(), now()) returning id",
            list(columns.values()),
        ).fetchone()
    assert row is not None
    return int(row[0])


def _jobs() -> list[tuple]:
    import psycopg

    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        return conn.execute("select id, kind, payload from jobs order by id").fetchall()


def _worker_running(monkeypatch: pytest.MonkeyPatch, running: bool) -> None:
    from marquee.jobs import queries

    async def status(session: object) -> object:
        return queries.WorkerStatus(running=running, since=None, queued=0, running_jobs=0, failed=0)

    monkeypatch.setattr(queries, "worker_status", status)


@pytest.mark.db
def test_deploying_a_run_that_does_not_exist_says_so(
    jobs_database: object, capsys: pytest.CaptureFixture[str]
) -> None:
    for argv in (["deploy", "9999"], ["deploy", "9999", "--candidate", "3"]):
        assert cli.main(argv) == 1
        assert capsys.readouterr().err.strip() == "marquee deploy: no run 9999"


@pytest.mark.db
@pytest.mark.taste_profile_gate
def test_a_run_is_refused_without_a_taste_profile(
    jobs_database: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", tmp_path / "none.npz")
    movie_id = _add_movie(1, "Heat", 1995)
    for argv in (
        ["run", "Heat", "--no-wait"],
        ["runs", "batch", "--scope", "all"],
        ["jobs", "enqueue", "poster_run", "--payload", json.dumps({"movie_id": movie_id})],
    ):
        assert cli.main(argv) == 1, argv
        err = capsys.readouterr().err
        assert "No taste profile exists, and a run needs one." in err, argv


@pytest.mark.db
def test_run_needs_one_movie(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _worker_running(monkeypatch, True)
    first = _add_movie(1, "Dune", 1984)
    second = _add_movie(2, "Dune", 2021)

    assert cli.main(["run", "Dun"]) == 1
    assert "no movie titled 'Dun' in the database" in capsys.readouterr().err
    assert cli.main(["run", "dune"]) == 1
    err = capsys.readouterr().err
    assert "2 movies are titled 'dune'" in err
    assert f"Dune (1984), movie {first}" in err and f"Dune (2021), movie {second}" in err
    assert "Give --year or --movie-id" in err
    assert cli.main(["run", "Dune", "--year", "1999"]) == 1
    assert "no movie titled 'Dune' (1999)" in capsys.readouterr().err
    assert _jobs() == []

    assert cli.main(["run", "Dune", "--movie-id", str(second), "--no-wait"]) == 0
    assert f"movie {second}" in capsys.readouterr().out
    assert [(kind, payload) for _, kind, payload in _jobs()] == [
        ("poster_run", {"movie_id": second})
    ]


@pytest.mark.db
def test_run_refuses_without_a_worker_unless_told_not_to_wait(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _worker_running(monkeypatch, False)
    movie_id = _add_movie(1, "Heat", 1995)

    assert cli.main(["run", "Heat"]) == 1
    assert "no worker is running, so nothing was queued" in capsys.readouterr().err
    assert _jobs() == []

    assert cli.main(["run", "Heat", "--no-wait", "--json"]) == 0
    import json

    printed = json.loads(capsys.readouterr().out)
    assert printed["movie_id"] == movie_id and printed["created"] is True
    assert cli.main(["run", "Heat", "--no-wait"]) == 0
    assert "already queued; following it" in capsys.readouterr().out
    assert len(_jobs()) == 1


@pytest.mark.db
def test_run_refuses_a_movie_it_cannot_run(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _worker_running(monkeypatch, True)
    _add_movie(1, "Ash", 2025, has_file=False)

    assert cli.main(["run", "Ash"]) == 1
    assert "has no movie file" in capsys.readouterr().err
    assert _jobs() == []


@pytest.mark.db
def test_run_follows_the_job_and_prints_the_summary(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    import threading
    import time

    import psycopg

    _worker_running(monkeypatch, True)
    movie_id = _add_movie(1, "Heat", 1995)
    monkeypatch.setattr(cli, "FOLLOW_POLL_S", 0.05)
    result = {
        "run_id": 3,
        "movie_id": movie_id,
        "title": "Heat",
        "run_folder": "00000003-heat",
        "status": "completed",
        "counts": {"posters_found": 2, "ranked": 1},
        "stages": [{"stage": "fetch", "survivors": 2, "seconds": 0.5}],
        "ranked_total": 1,
        "ranked": [{"rank": 1, "stack": "1A", "score": 0.9, "file": "a.jpg"}],
        "pick": {"candidate_id": 8, "rank": 1, "stack": "1A", "score": 0.9, "file": "a.jpg"},
        "seconds": 20.0,
    }

    def pretend_worker() -> None:
        deadline = time.monotonic() + 10
        with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
            while time.monotonic() < deadline:
                done = conn.execute(
                    "update jobs set state = 'succeeded', attempt = 1, result = %s "
                    "where kind = 'poster_run' returning id",
                    [json.dumps(result)],
                ).fetchone()
                if done:
                    return
                time.sleep(0.05)

    thread = threading.Thread(target=pretend_worker)
    thread.start()
    try:
        assert cli.main(["run", "heat"]) == 0
    finally:
        thread.join()
    out = capsys.readouterr().out
    assert f"movie     Heat (1995), movie {movie_id}, TMDB 501" in out
    assert "  fetch               2 left     0.50 s" in out
    assert "pick      1A a.jpg (score 0.9000; candidate 8)" in out
    assert f"run       3, in {settings.runs_dir / '00000003-heat'}" in out


@pytest.mark.db
def test_run_reports_a_failed_job(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import threading
    import time

    import psycopg

    _worker_running(monkeypatch, True)
    _add_movie(1, "Heat", 1995)
    monkeypatch.setattr(cli, "FOLLOW_POLL_S", 0.05)

    def pretend_worker() -> None:
        deadline = time.monotonic() + 10
        with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
            while time.monotonic() < deadline:
                if conn.execute(
                    "update jobs set state = 'failed', error = 'TMDB: 503' "
                    "where kind = 'poster_run' returning id"
                ).fetchone():
                    return
                time.sleep(0.05)

    thread = threading.Thread(target=pretend_worker)
    thread.start()
    try:
        assert cli.main(["run", "Heat"]) == 1
    finally:
        thread.join()
    assert "failed: TMDB: 503" in capsys.readouterr().err


# ── marquee taste seed --rescan ───────────────────────────────────────────


@pytest.mark.db
def test_rescan_is_refused_once_marquee_has_written_a_poster(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import psycopg

    from marquee.taste import seed

    ran: list[str] = []
    monkeypatch.setattr(seed, "run_seed", lambda mode, dry_run: ran.append(mode) or 0)

    assert cli.main(["taste", "seed", "--rescan"]) == 0
    assert ran == ["rescan"]

    movie_id = _add_movie(1, "Heat", 1995)
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "insert into deployments (movie_id, artwork_kind, action, initiated_by, file_name, "
            "new_sha256, new_size_bytes) values (%s, 'poster', 'deploy', 'owner', 'poster.jpg', "
            "%s, 1)",
            [movie_id, "a" * 64],
        )
    assert cli.main(["taste", "seed", "--rescan"]) == 1
    assert "--rescan is refused: Marquee has deployed 1 posters" in capsys.readouterr().err
    assert ran == ["rescan"]
    assert cli.main(["taste", "seed", "--reuse"]) == 0
    assert ran == ["rescan", "reuse"]


def test_rescan_is_refused_when_the_database_cannot_be_asked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.taste import seed

    monkeypatch.setattr(settings, "POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 1)
    monkeypatch.setattr(seed, "run_seed", lambda mode, dry_run: pytest.fail("must not run"))

    assert cli.main(["taste", "seed", "--rescan"]) == 1
    assert "--rescan needs the database" in capsys.readouterr().err


@pytest.mark.db
def test_the_seed_is_refused_in_every_form_once_exemplar_records_exist(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import psycopg

    from marquee.taste import seed

    ran: list[tuple[str, bool]] = []
    monkeypatch.setattr(seed, "run_seed", lambda mode, dry_run: ran.append((mode, dry_run)) or 0)
    assert cli.main(["taste", "seed", "--reuse"]) == 0
    movie_id = _add_movie(1, "Heat", 1995)
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "insert into exemplars (movie_id, polarity, weight, source, state, sha256, "
            "file_name, staged_name) values (%s, 'positive', 1.0, 'seed', 'active', %s, %s, "
            "'Heat (1995).png')",
            [movie_id, "a" * 64, f"{'a' * 64}.png"],
        )
    # They came from a jump start: no profile was ever built from them.
    for argv in ([], ["--reuse"], ["--rescan"], ["--dry-run"]):
        assert cli.main(["taste", "seed", *argv]) == 1
        assert "Training posters: 1 · Taste profile: Not built" in capsys.readouterr().err, argv
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "insert into taste_profiles (sha256, revision, source, positives, negatives, "
            "positive_movie_ids, file_name, is_active) values "
            "(%s, %s, 'seed', 1, 0, '[]', %s, true)",
            ["b" * 64, "c" * 64, f"{'b' * 64}.npz"],
        )
    for argv in ([], ["--reuse"], ["--rescan"], ["--dry-run"]):
        assert cli.main(["taste", "seed", *argv]) == 1
        err = capsys.readouterr().err
        assert "already built from 1 training posters" in err, argv
        assert "Rebuild it instead." in err
    assert ran == [("reuse", False)]


def test_the_seed_is_refused_when_the_database_cannot_be_asked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marquee.taste import seed

    monkeypatch.setattr(settings, "POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 1)
    monkeypatch.setattr(seed, "run_seed", lambda mode, dry_run: pytest.fail("must not run"))

    assert cli.main(["taste", "seed", "--reuse"]) == 1
    assert "the seed needs the database to confirm" in capsys.readouterr().err


@pytest.mark.db
def test_import_seed_reports_its_problems_and_exits_1(
    jobs_database: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from marquee.taste import seed

    monkeypatch.setattr(
        seed.SeedPaths,
        "from_settings",
        classmethod(lambda cls: cls(seed_dir=tmp_path / "seed", profile=tmp_path / "p.npz")),
    )
    assert cli.main(["taste", "import-seed"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("marquee taste import-seed: nothing imported; 1 problem(s):")
    assert "movies.json cannot be read" in out


@pytest.mark.db
def test_taste_rebuild_queues_the_current_revision(
    jobs_database: object, capsys: pytest.CaptureFixture[str]
) -> None:
    import psycopg

    from marquee.taste.exemplars import revision_of

    assert cli.main(["taste", "rebuild"]) == 1
    assert "no worker is running, so nothing was queued" in capsys.readouterr().err
    assert cli.main(["taste", "rebuild", "--force", "--no-wait"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("job       ") and out.endswith(" taste_rebuild queued\n")
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        kind, payload, key = conn.execute("select kind, payload, dedupe_key from jobs").fetchone()
    assert kind == "taste_rebuild"
    assert payload == {"revision": revision_of([]), "force": True}
    assert key == f"taste_rebuild:{revision_of([])}"
    assert cli.main(["taste", "rebuild", "--no-wait"]) == 0
    assert "already queued; following it" in capsys.readouterr().out


# ── marquee review, taste status ──────────────────────────────────────────


def _review_run(movie_id: int, runs_dir: Path) -> dict[str, int]:
    """A completed run of three downloaded candidates, with its folder and archive."""
    import hashlib
    import json

    import psycopg

    folder = runs_dir / "00000001-heat"
    folder.mkdir(parents=True)
    ledger = []
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        run_id = conn.execute(
            "insert into poster_runs (movie_id, state, run_folder, started_at, finished_at, "
            "ranked_count) values (%s, 'completed', '00000001-heat', now(), now(), 3) "
            "returning id",
            [movie_id],
        ).fetchone()[0]
        ids = {"run": run_id}
        for n in (1, 2, 3):
            data = f"poster {n}".encode()
            (folder / f"r{n}.jpg").write_bytes(data)
            ids[f"r{n}"] = conn.execute(
                "insert into run_candidates (run_id, source_file, sha256, rank, final_score, "
                "stack_rank, stack_label, is_pick) values (%s, %s, %s, %s, %s, %s, 'A', %s) "
                "returning id",
                [run_id, f"r{n}.jpg", hashlib.sha256(data).hexdigest(), n, 1 - n / 10, n, n == 1],
            ).fetchone()[0]
            ledger.append({"orig_filename": f"r{n}.jpg", "normalized_features": {"knn_sim": n}})
    (folder / "pipeline_run.json").write_text(
        json.dumps({"diagnostic_ledger": {"candidates": ledger}})
    )
    return ids


@pytest.mark.db
def test_review_commands(
    jobs_database: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    import psycopg

    from marquee.config import pipeline_settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    # One liked poster is enough for a first profile here, so the answer queues its rebuild.
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 1)

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    movie_id = _add_movie(1, "Heat", 1995)
    ids = _review_run(movie_id, tmp_path / "data" / "runs")

    code, out, _ = run("review", "list")
    assert code == 0 and out.splitlines()[-1] == "1 run(s) wait for a review"
    assert json.loads(run("review", "list", "--json")[1])[0]["run_id"] == ids["run"]

    code, out, err = run(
        "review",
        "rank",
        str(ids["run"]),
        "--order",
        f"{ids['r3']},{ids['r1']}",
        "--hate",
        str(ids["r2"]),
    )
    assert code == 0, err
    assert f"rank on run {ids['run']} of Heat (blind unknown)" in out
    assert "chosen    r3.jpg\n" in out
    assert "made        exemplar" in out and "positive 1, movie" in out and "negative 1" in out
    assert "deploy    job " in out and "rebuild   job " in out
    assert "no worker is running; the jobs wait in the queue" in out
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        (event_id,) = conn.execute("select id from preference_events").fetchone()
        key = conn.execute("select idempotency_key from preference_events").fetchone()[0]
    assert key.startswith("cli:")

    code, out, _ = run("review", "show", str(ids["run"]))
    assert code == 0 and f"  {event_id:>5}  rank     r3.jpg" in out
    shown = json.loads(run("review", "show", str(ids["run"]), "--json")[1])
    assert shown["latest"] is True and shown["events"][0]["context"]["order"] == [
        "r3.jpg",
        "r1.jpg",
    ]
    assert run("review", "list")[1].splitlines()[-1] == "0 run(s) wait for a review"

    code, out, err = run("review", "pick", str(ids["run"]), "--candidate", "999")
    assert code == 1 and "Poster not in run" in err
    code, out, err = run("review", "approve", "999")
    assert code == 1 and "no run 999" in err

    code, out, _ = run("review", "revoke", str(event_id))
    assert code == 0 and f"revoke of event {event_id} (Heat)" in out
    assert out.count("  revoked     exemplar") == 2
    code, out, _ = run("review", "revoke", str(event_id))
    assert code == 0 and "was recorded before with this key; nothing changed" in out
    assert run("review", "list")[1].splitlines()[-1] == "1 run(s) wait for a review"

    code, out, _ = run("taste", "status")
    assert code == 0
    assert "exemplars revoked: 1 positive, 1 negative" in out
    assert "profile   none registered" in out
    assert "agreement blind runs: 0 reviewed" in out
    assert (
        "residual  not in use: Not trained yet · Next training: Next rebuild (scorer: auto)" in out
    )
    assert "the events give 0 pair(s) over 0 movie(s); it needs 200 over 25" in out
    assert "missing: 25 movie(s) and 200 pair(s) of feedback" in out
    status = json.loads(run("taste", "status", "--json")[1])
    assert status["residual"]["min_pairs"] == 200 and status["pending_reviews"] == 1


@pytest.mark.db
def test_a_review_below_the_minimum_says_why_nothing_is_rebuilt(
    jobs_database: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", tmp_path / "data" / "p.npz")
    ids = _review_run(_add_movie(1, "Heat", 1995), tmp_path / "data" / "runs")
    code = cli.main(["review", "approve", str(ids["run"])])
    out = capsys.readouterr().out
    assert code == 0 and "rebuild   not queued: Liked posters: 1 of 30 required\n" in out
    assert cli.main(["taste", "status"]) == 0
    assert "rebuild   not due" in capsys.readouterr().out


def test_id_lists() -> None:
    import argparse

    assert cli._id_list("12,9, 14") == [12, 9, 14]
    for bad in ("", "a,b", ","):
        with pytest.raises(argparse.ArgumentTypeError):
            cli._id_list(bad)


def test_runs_batch_parser_accepts_needs_poster() -> None:
    args = cli._build_parser().parse_args(["runs", "batch", "--scope", "needs-poster"])
    assert args.scope == "needs-poster"


# ── marquee runs, deploy, deployments, restore ────────────────────────────


@pytest.mark.db
def test_run_and_deployment_commands(
    jobs_database: object, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    import psycopg

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    movie_id = _add_movie(1, "Heat", 1995)
    other_id = _add_movie(2, "Ronin", 1998)
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        run_id = conn.execute(
            "insert into poster_runs (movie_id, state, run_folder, started_at, ranked_count, "
            "engine_status) values (%s, 'completed', '00000001-heat', now(), 1, 'completed') "
            "returning id",
            [movie_id],
        ).fetchone()[0]
        pick = conn.execute(
            "insert into run_candidates (run_id, source_file, sha256, rank, final_score, "
            "stack_rank, stack_label, is_pick) values (%s, 'pick.jpg', %s, 1, 0.9, 1, 'A', true) "
            "returning id",
            [run_id, "1" * 64],
        ).fetchone()[0]
        other = conn.execute(
            "insert into run_candidates (run_id, source_file, rejection_reason) "
            "values (%s, 'other.jpg', 'text_heavy') returning id",
            [run_id],
        ).fetchone()[0]

    code, out, _ = run("runs", "list")
    assert code == 0 and out.splitlines()[-1] == "1 of 1 run(s)"
    assert json.loads(run("runs", "list", "--json")[1])[0]["run_folder"] == "00000001-heat"
    code, out, _ = run("runs", "show", str(run_id))
    assert code == 0 and "pick.jpg" in out and "pick" in out and "text_heavy" in out
    assert (
        json.loads(run("runs", "show", str(run_id), "--json")[1])["candidates"][0]["stack"] == "1A"
    )
    assert run("runs", "show", "999") == (1, "", "marquee runs show: no run 999\n")

    code, out, _ = run("runs", "batch", "--scope", "never-run")
    assert code == 0
    assert f"job {out.split()[1]} poster_run queued (movie {other_id})" in out
    assert out.splitlines()[-1].endswith(
        "1 run(s) queued for 1 movie(s) in scope never-run; 0 already active"
    )

    code, out, err = run("deploy", str(run_id), "--candidate", str(other))
    assert code == 1 and "File not downloaded" in err
    code, out, _ = run("deploy", str(run_id))
    assert code == 0 and out.endswith(" poster_deploy queued\n")
    code, out, _ = run("deploy", str(run_id))
    assert code == 0 and "poster_deploy already queued; not queued again" in out
    assert "is not one of run" in run("deploy", str(run_id), "--candidate", "999")[2]

    assert run("deployments", "list")[1].splitlines()[-1] == "0 of 0 deployment(s)"
    assert json.loads(run("deployments", "list", "--json")[1]) == []
    code, _, err = run("restore", "999")
    assert code == 1 and "Deployment not found" in err
    assert pick

    # The list says, for each row, what a restore of it would put back.
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "insert into deployments (movie_id, artwork_kind, action, initiated_by, file_name, "
            "new_sha256, new_size_bytes, previous_sha256, previous_origin, backup_file) values "
            "(%s, 'poster', 'deploy', 'owner', 'poster.jpg', %s, 4, %s, 'library', %s)",
            [movie_id, "2" * 64, "3" * 64, f"posters/{movie_id}/{'3' * 64}.jpg"],
        )
    code, out, _ = run("deployments", "list", "--movie-id", str(movie_id))
    assert code == 0 and "a restore of it puts back" in out
    assert "222222222222  333333333333 (library)" in out
    assert json.loads(run("deployments", "list", "--json")[1])[0]["restore_puts_back"] == "3" * 64


def test_a_rebuild_that_reproduces_the_active_profile_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from types import SimpleNamespace

    result = {
        "skipped": None,
        "built": True,
        "profile_id": 1,
        "previous_profile_id": 1,
        "sha256": "a" * 64,
        "positives": 147,
        "negatives": 0,
        "movies": 147,
        "revision": "b" * 64,
        "seconds": 36.0,
    }
    cli._print_rebuild(SimpleNamespace(result=result))
    out = capsys.readouterr().out
    assert "same      the build is byte for byte the profile that was already active" in out
    cli._print_rebuild(SimpleNamespace(result={**result, "previous_profile_id": 3}))
    assert "replaces  profile 3" in capsys.readouterr().out
    cli._print_rebuild(SimpleNamespace(result={"skipped": "up to date", "revision": "c" * 64}))
    assert capsys.readouterr().out == f"skipped   up to date (revision {'c' * 12})\n"


@pytest.mark.db
def test_masked_runs_appear_only_where_asked(
    jobs_database: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    import psycopg

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    movie_id = _add_movie(1, "Heat", 1995)
    ids = _review_run(movie_id, tmp_path / "data" / "runs")
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        masked = conn.execute(
            "insert into poster_runs (movie_id, state, run_folder, started_at, finished_at, "
            "ranked_count, masked) values (%s, 'completed', '00000002-heat', now(), now(), 3, "
            "true) returning id",
            [movie_id],
        ).fetchone()[0]

    assert [r["id"] for r in json.loads(run("runs", "list", "--json")[1])] == [ids["run"]]
    shown = json.loads(run("runs", "list", "--masked", "true", "--json")[1])
    assert [r["id"] for r in shown] == [masked] and shown[0]["masked"] is True
    code, out, _ = run("runs", "list", "--masked", "any")
    assert code == 0 and "(masked)" in out and out.splitlines()[-1] == "2 of 2 run(s)"
    assert "blind evaluation's run" in run("runs", "show", str(masked))[1]
    # The review list still names the normal run, not the newer masked one.
    assert json.loads(run("review", "list", "--json")[1])[0]["run_id"] == ids["run"]


@pytest.mark.db
def test_taste_evaluate_evaluation_and_residual_commands(
    jobs_database: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio
    import json

    import psycopg

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")

    def run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    assert run("taste", "evaluation") == (
        1,
        "",
        "marquee taste evaluation: no evaluation yet (`marquee taste evaluate`)\n",
    )
    code, _, err = run("taste", "evaluate")
    assert code == 1 and "No taste profile exists" in err
    code, _, err = run("taste", "residual", "train")
    assert code == 1 and "no active taste profile" in err

    movie_id = _add_movie(1, "Heat", 1995)
    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "update movies set tmdb_id = 949, tmdb_enriched_at = now() where id = %s", [movie_id]
        )
        conn.execute(
            "insert into exemplars (movie_id, polarity, weight, source, state, sha256, "
            "file_name, staged_name) values (%s, 'positive', 1, 'seed', 'active', %s, %s, "
            "'Heat (1995).png')",
            [movie_id, "1" * 64, f"{'1' * 64}.png"],
        )
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.taste import exemplars

    async def revision() -> str:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                return await exemplars.revision(session)
        finally:
            await engine.dispose()

    with psycopg.connect(settings.database_url_sync, autocommit=True) as conn:
        conn.execute(
            "insert into taste_profiles (sha256, revision, source, positives, negatives, "
            "positive_movie_ids, file_name, is_active) values (%s, %s, 'seed', 1, 0, %s, %s, "
            "true)",
            ["2" * 64, asyncio.run(revision()), json.dumps([movie_id]), f"{'2' * 64}.npz"],
        )

    code, out, _ = run("taste", "evaluate")
    assert code == 0 and "1 masked run(s) queued for 1 movie(s)" in out
    assert "no worker is running" in out
    code, _, err = run("taste", "evaluate")
    assert code == 1 and "still running" in err
    code, out, _ = run("taste", "evaluation", "--results")
    assert code == 0 and "running; 0 of 1 movie(s) have a result" in out
    assert "seed      none evaluated" in out
    shown = json.loads(run("taste", "evaluation", "--json")[1])
    assert shown["state"] == "running" and shown["queued"] == 1

    code, out, _ = run("taste", "residual", "train")
    assert code == 0 and "no change (insufficient_evidence); 0 movie(s), 0 pair(s)" in out
    state = json.loads(run("taste", "residual", "status", "--json")[1])
    assert state["last_training"]["reason"] == "insufficient_evidence"
    assert state["in_use"] is False


def test_worker_health_and_drain_are_separate_modes() -> None:
    parse = cli._build_parser().parse_args
    assert parse(["worker", "--health"]).health is True
    assert parse(["worker"]).health is False
    with pytest.raises(SystemExit):
        parse(["worker", "--health", "--drain"])


def test_doctor_takes_a_role(monkeypatch: pytest.MonkeyPatch) -> None:
    from marquee import doctor

    seen: list[object] = []
    monkeypatch.setattr(doctor, "main", lambda **kwargs: seen.append(kwargs) or 0)
    assert cli.main(["doctor", "--role", "api"]) == 0
    assert cli.main(["doctor"]) == 0
    assert seen == [{"as_json": False, "role": "api"}, {"as_json": False, "role": None}]
    with pytest.raises(SystemExit):
        cli._build_parser().parse_args(["doctor", "--role", "web"])


def test_worker_health_fails_when_the_database_does_not_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 1)
    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", SecretStr("health-secret"))
    assert cli.main(["worker", "--health"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("marquee worker --health: marquee@127.0.0.1:1/")
    assert "health-secret" not in err


@pytest.mark.db
def test_worker_health_passes_only_while_a_worker_holds_the_lock(
    monkeypatch: pytest.MonkeyPatch, database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    import psycopg
    from sqlalchemy.engine import make_url

    from marquee.jobs.store import WORKER_LOCK_KEY

    parsed = make_url(database_url)
    for name, value in (
        ("POSTGRES_USER", parsed.username),
        ("POSTGRES_PASSWORD", SecretStr(parsed.password or "")),
        ("POSTGRES_HOST", parsed.host),
        ("POSTGRES_PORT", parsed.port),
        ("POSTGRES_DB", parsed.database),
    ):
        monkeypatch.setattr(settings, name, value)
    assert cli.main(["worker", "--health"]) == 1
    assert "no worker holds the queue's lock" in capsys.readouterr().err
    with psycopg.connect(settings.database_url_sync, autocommit=True) as holder:
        holder.execute("SELECT pg_advisory_lock(%s)", [WORKER_LOCK_KEY])
        assert cli.main(["worker", "--health"]) == 0
    assert capsys.readouterr().out == "a worker holds the queue's lock\n"
    assert cli.main(["worker", "--health"]) == 1  # the lock went with the connection


# ── marquee api-key ──────────────────────────────────────────────────────


def _new_session() -> str:
    import asyncio

    from marquee.db.engine import create_engine, create_session_factory
    from marquee.library import api_access

    async def make() -> str:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                return (await api_access.create_session(session))[0]
        finally:
            await engine.dispose()

    return asyncio.run(make())


def _session_valid(token: str) -> bool:
    import asyncio

    from marquee.db.engine import create_engine, create_session_factory
    from marquee.library import api_access

    async def check() -> bool:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                return await api_access.session_valid(session, token)
        finally:
            await engine.dispose()

    return asyncio.run(check())


@pytest.mark.db
def test_api_key_show_prints_the_key_alone(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "API_KEY", SecretStr("a-cli-environment-key"))
    assert cli.main(["api-key", "show"]) == 0
    out = capsys.readouterr()
    assert out.out == "a-cli-environment-key\n"
    assert "a-cli-environment-key" not in out.err
    # Stored now: the environment's line is not read again.
    monkeypatch.setattr(settings, "API_KEY", None)
    assert cli.main(["api-key", "show"]) == 0
    assert capsys.readouterr().out == "a-cli-environment-key\n"


@pytest.mark.db
def test_api_key_regenerate_prints_a_new_key_and_signs_every_browser_out(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "API_KEY", SecretStr("a-cli-environment-key"))
    assert cli.main(["api-key", "show"]) == 0
    capsys.readouterr()
    token = _new_session()
    assert cli.main(["api-key", "regenerate"]) == 0
    out = capsys.readouterr()
    new = out.out.strip()
    assert new and new != "a-cli-environment-key"
    assert "Sessions signed out: 1." in out.err
    assert new not in out.err
    assert not _session_valid(token)
    assert cli.main(["api-key", "show"]) == 0
    assert capsys.readouterr().out.strip() == new


def test_api_key_without_a_database_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 1)
    assert cli.main(["api-key", "show"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.startswith("marquee api-key: the database does not answer")


# ── marquee account ──────────────────────────────────────────────────────


class _Stdin:
    """Standard input that is not a terminal and holds one line."""

    def __init__(self, text: str) -> None:
        import io

        self._buffer = io.StringIO(text)

    def isatty(self) -> bool:
        return False

    def readline(self) -> str:
        return self._buffer.readline()


@pytest.mark.db
def test_account_create_show_and_reset_password(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["account", "show"]) == 0
    assert capsys.readouterr().out == "Account: none\nSetup: not complete\n"

    monkeypatch.setattr("sys.stdin", _Stdin("a cli password\n"))
    assert cli.main(["account", "create", "--username", " owner "]) == 0
    out = capsys.readouterr()
    assert out.out == "Account created: owner\n"
    assert "a cli password" not in out.out + out.err

    assert cli.main(["account", "show"]) == 0
    shown = capsys.readouterr().out.splitlines()
    assert shown[0] == "Username: owner"
    assert shown[1].startswith("Password changed: ") and shown[1].endswith(" UTC")
    assert shown[2] == "Setup: not complete"

    monkeypatch.setattr("sys.stdin", _Stdin("another password\n"))
    assert cli.main(["account", "create", "--username", "second"]) == 1
    assert capsys.readouterr().err == (
        "marquee account create: an account exists already; reset its password instead\n"
    )

    token = _new_session()
    monkeypatch.setattr("sys.stdin", _Stdin("the reset password\n"))
    assert cli.main(["account", "reset-password"]) == 0
    out = capsys.readouterr()
    assert out.out == "Password changed. Sessions signed out: 1.\n"
    assert "the reset password" not in out.out + out.err
    assert not _session_valid(token)


@pytest.mark.db
def test_account_refusals_say_why_and_never_repeat_the_password(
    jobs_database: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", _Stdin("short\n"))
    assert cli.main(["account", "create", "--username", "owner"]) == 1
    assert capsys.readouterr().err == "marquee account create: Password: 8 characters minimum\n"

    monkeypatch.setattr("sys.stdin", _Stdin("\n"))
    assert cli.main(["account", "create", "--username", "owner"]) == 1
    assert capsys.readouterr().err == "marquee account create: no password given\n"

    monkeypatch.setattr("sys.stdin", _Stdin("a good password\n"))
    assert cli.main(["account", "create", "--username", "  "]) == 1
    assert capsys.readouterr().err == "marquee account create: Username: Required\n"

    monkeypatch.setattr("sys.stdin", _Stdin("a good password\n"))
    assert cli.main(["account", "reset-password"]) == 1
    assert capsys.readouterr().err == (
        "marquee account reset-password: no account exists; make one with: marquee account create\n"
    )


def test_account_create_needs_a_username_and_takes_no_password_argument() -> None:
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(["account", "create"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        cli._build_parser().parse_args(
            ["account", "create", "--username", "owner", "--password", "x"]
        )
    assert exc.value.code == 2


def test_account_prompts_twice_on_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import getpass

    class _Terminal:
        def isatty(self) -> bool:
            return True

    answers = iter(["first try", "second try"])
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr(getpass, "getpass", lambda prompt: next(answers))
    assert cli._read_password("Password") is None
    assert capsys.readouterr().err == "marquee account: the two passwords differ\n"
    answers = iter(["same password", "same password"])
    assert cli._read_password("Password") == "same password"


def test_account_without_a_database_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 1)
    assert cli.main(["account", "show"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.startswith("marquee account show: the database does not answer")
