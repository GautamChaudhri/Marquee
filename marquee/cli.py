"""The `marquee` command: one entry point for everything an operator runs."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import warnings
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from marquee import __version__

MODEL_ITEMS = ("clip", "dino", "zeroshot", "yolo", "ocr", "aesthetic", "face")
JOBS_SHOWN = 50
# The states in marquee.db.models.job, repeated so building the parser imports no database code.
JOB_STATES = ("queued", "running", "succeeded", "failed", "cancelled")
# Likewise from marquee.db.models.run and marquee.artwork.runs.
RUN_STATES = ("running", "completed", "failed", "cancelled")
RUN_SCOPES = ("never-run", "no-poster", "needs-poster", "all")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marquee", description="Poster artwork for Radarr movie libraries."
    )
    parser.add_argument("--version", action="version", version=f"marquee {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    doctor = commands.add_parser("doctor", help="check that this machine can run Marquee")
    doctor.add_argument("--json", action="store_true", help="print the report as JSON")
    doctor.add_argument(
        "--role",
        choices=("all", "api", "worker"),
        help="check what this service needs (default: MARQUEE_ROLE, which the container "
        "sets): api leaves out the GPU checks and accepts a read-only library; worker needs "
        "to write it",
    )

    models = commands.add_parser("models", help="build and check the model files")
    model_commands = models.add_subparsers(dest="models_command", required=True, metavar="command")
    fetch = model_commands.add_parser(
        "fetch",
        help="build every missing model and write the checksum manifest",
        description="Build every model that is missing, leave alone what is present, and "
        "write data/models/manifest.json. clip, dino, zeroshot, and aesthetic need the export "
        "tools.",
    )
    fetch.add_argument(
        "--force",
        action="append",
        default=[],
        choices=MODEL_ITEMS,
        metavar="ITEM",
        help=f"rebuild this item even if present (repeatable; one of {', '.join(MODEL_ITEMS)})",
    )

    install = model_commands.add_parser(
        "install",
        help="copy the model files a folder holds and the data folder lacks",
        description="Copy every model file under SOURCE that the data folder lacks, and record "
        "it in data/models/manifest.json. A file that is present is never replaced. The "
        "container does this at every start with the files its image holds.",
    )
    install.add_argument("source", type=Path, help="a folder laid out as the data folder is")

    taste = commands.add_parser("taste", help="the taste profile and its exemplars")
    taste_commands = taste.add_subparsers(dest="taste_command", required=True, metavar="command")
    seed = taste_commands.add_parser(
        "seed",
        help="build the first taste profile from the library's posters",
        description="Stage the poster of every movie with a file that the last sync recorded "
        "as a library poster, as a 500 px wide PNG exemplar at weight 1.0, and build the taste "
        "profile from them. Each movie is read at the folder Radarr reports for it; movies "
        "without a recorded poster are ignored. Needs a finished sync. Refuses to run again once a staged set exists unless told how, and in "
        "every form once exemplar records exist (`marquee taste rebuild` builds from them).",
    )
    seed.add_argument(
        "--dry-run", action="store_true", help="scan and print the report; write nothing"
    )
    again = seed.add_mutually_exclusive_group()
    again.add_argument(
        "--rescan",
        action="store_true",
        help="scan the library again and replace the staged set and the profile",
    )
    again.add_argument(
        "--reuse",
        action="store_true",
        help="rebuild the profile from the staged set without reading the library",
    )
    taste_rebuild = taste_commands.add_parser(
        "rebuild",
        help="rebuild the taste profile from the exemplar records, as a job",
        description="Queue a taste_rebuild of the active exemplars and follow it. It builds a "
        "new profile from their kept images and puts it in place with one rename. Without "
        "--force it does nothing when the active profile was built from the same exemplars.",
    )
    taste_rebuild.add_argument(
        "--force", action="store_true", help="build even when the profile is up to date"
    )
    taste_rebuild.add_argument(
        "--no-wait", action="store_true", help="queue it even with no worker running, and return"
    )
    taste_status = taste_commands.add_parser(
        "status",
        help="exemplars, the active profile, agreement, and the residual's state",
    )
    taste_status.add_argument("--json", action="store_true", help="print it as JSON")
    evaluate = taste_commands.add_parser(
        "evaluate",
        help="queue a blind evaluation: every movie run without its own exemplars",
        description="Queue a masked run of every movie with a file and an active positive "
        "exemplar (or of the movies named), as one batch, and record where the owner's poster "
        "lands in each. It changes no poster, no feedback, and no profile. A whole library "
        "takes about 20 s a movie on the GPU.",
    )
    evaluate.add_argument(
        "--movie", type=int, action="append", dest="movies", metavar="ID", help="only this movie"
    )
    evaluate.add_argument("--limit", type=int, help="at most this many movies")
    evaluate.add_argument("--wait", action="store_true", help="follow the batch to its end")
    evaluation_cmd = taste_commands.add_parser(
        "evaluation", help="a blind evaluation's summary (the newest by default)"
    )
    evaluation_cmd.add_argument("id", type=int, nargs="?", help="the evaluation's id")
    evaluation_cmd.add_argument("--results", action="store_true", help="one line per movie")
    evaluation_cmd.add_argument("--json", action="store_true", help="print it as JSON")
    residual = taste_commands.add_parser("residual", help="the residual's state, or train it")
    residual_commands = residual.add_subparsers(
        dest="residual_command", required=True, metavar="command"
    )
    residual_status = residual_commands.add_parser(
        "status", help="whether runs use the residual, and why"
    )
    residual_status.add_argument("--json", action="store_true", help="print it as JSON")
    residual_commands.add_parser(
        "train",
        help="train the residual from the feedback now and record the training",
        description="Train the bounded residual from every preference event, for the active "
        "profile. The engine activates it only when it beats the weighted scorer on held-out "
        "movies; with too little feedback it says what is missing and changes nothing. A "
        "rebuild trains it by itself.",
    )
    taste_commands.add_parser(
        "import-seed",
        help="make the staged seed the first exemplar records and register its profile",
        description="Match each poster in data/ml/seed/movies.json to its movie by IMDb id, "
        "keep its staged file as an active positive exemplar, and register the taste profile "
        "file as it is. Writes nothing if anything does not match. Never builds a profile.",
    )

    run = commands.add_parser(
        "run",
        help="put one movie through the real pipeline, as a job",
        description="Find the movie in the database by its title (case ignored), queue a "
        "poster_run job for it, and follow it to the end: the worker ranks the movie's TMDB "
        "posters against the taste profile and records the run, its candidates, and the "
        "pick. Needs a running worker unless --no-wait is given. Writes nothing to the "
        "media library unless the deploy policy (Settings page) says so.",
    )
    run.add_argument("title", help='the title as Radarr lists it, e.g. "Die Hard"')
    run.add_argument("--year", type=int, help="the year, when several movies share a title")
    run.add_argument("--movie-id", type=int, help="the movie's id, when several share a title")
    run.add_argument(
        "--no-wait", action="store_true", help="queue the job and exit; do not follow it"
    )
    run.add_argument("--json", action="store_true", help="print the summary as JSON")

    runs_cmd = commands.add_parser("runs", help="list and inspect runs, and queue batches of them")
    runs_commands = runs_cmd.add_subparsers(dest="runs_command", required=True, metavar="command")
    runs_list = runs_commands.add_parser("list", help=f"the newest {JOBS_SHOWN} runs")
    runs_list.add_argument("--movie-id", type=int, help="only this movie's runs")
    runs_list.add_argument("--state", choices=RUN_STATES, help="only runs in this state")
    runs_list.add_argument(
        "--masked",
        choices=("false", "true", "any"),
        default="false",
        help="false (default): the product loop's runs; true: blind evaluations' masked runs; "
        "any: both",
    )
    runs_list.add_argument("--json", action="store_true", help="print the runs as JSON")
    runs_show = runs_commands.add_parser("show", help="one run and its candidates")
    runs_show.add_argument("id", type=int)
    runs_show.add_argument("--json", action="store_true", help="print the run as JSON")
    runs_batch = runs_commands.add_parser(
        "batch",
        help="queue runs of many movies as one batch",
        description="never-run: eligible movies with no run yet; no-poster: eligible movies "
        "with no poster; needs-poster: eligible movies with no poster and no run awaiting "
        "review; all: every eligible movie (present, with a file and TMDB details). "
        "A movie whose run is already queued or running is left out.",
    )
    runs_batch.add_argument("--scope", required=True, choices=RUN_SCOPES)
    runs_batch.add_argument("--limit", type=int, help="at most this many movies, by title")

    deploy_cmd = commands.add_parser(
        "deploy",
        help="write a run's pick (or another candidate) into the movie's folder, as a job",
        description="Queue the owner's deploy of a candidate of a completed run: the run's "
        "pick unless --candidate names another. The worker fetches TMDB's original, backs up "
        "the poster already there, writes and verifies the new one under the poster file name "
        "the Settings page gives, and records it.",
    )
    deploy_cmd.add_argument("run_id", type=int)
    deploy_cmd.add_argument("--candidate", type=int, help="a candidate id of that run")
    deployments_cmd = commands.add_parser("deployments", help="the writes Marquee made")
    deployments_commands = deployments_cmd.add_subparsers(
        dest="deployments_command", required=True, metavar="command"
    )
    deployments_list = deployments_commands.add_parser(
        "list", help=f"the newest {JOBS_SHOWN} deployments"
    )
    deployments_list.add_argument("--movie-id", type=int, help="only this movie's")
    deployments_list.add_argument("--json", action="store_true", help="print them as JSON")
    deployments_verify = deployments_commands.add_parser(
        "verify",
        help="check deployed posters and their backups against the records (read-only)",
        description="For each movie's newest deployment, whether the file it wrote still holds "
        "what it recorded, was replaced since, or is gone; and for every backup a deployment names, "
        "whether it exists with its recorded hash. Reads only. Exits 1 when a backup is "
        "missing or damaged.",
    )
    deployments_verify.add_argument("--json", action="store_true", help="print it as JSON")
    deployments_recover = deployments_commands.add_parser(
        "recover",
        help="back up intact deployed posters and restore any missing ones",
        description="For each present movie with a file whose active poster is Marquee's, "
        "backfill its deployed backup from disk when intact, and restore any missing poster "
        "from its backup (never overwriting an existing poster file).",
    )
    deployments_recover.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be restored or backed up; write nothing",
    )
    deployments_recover.add_argument("--json", action="store_true", help="print it as JSON")
    restore_cmd = commands.add_parser(
        "restore",
        help="put back what a deployment replaced, as a job",
        description="Queue a restore that puts back what was in the folder before the "
        "deployment, from its backup, or removes the poster when there was none. Any "
        "deployment of a movie can be restored, not only the newest. What is in the folder now "
        "is backed up first.",
    )
    restore_cmd.add_argument("deployment_id", type=int)

    retention_cmd = commands.add_parser(
        "retention",
        help="delete what the retention rules say has gone stale (see --dry-run)",
        description="Delete, by the written rules, finished jobs, the runs an answer replaced "
        "and old blind evaluation runs, the copies left in a run's stage folders, the large "
        "copies of a run 30 days after its newest answer, run folders with no run, stale cache files, leftovers, and old profile and residual "
        "copies. Poster backups, deployments, feedback, exemplars and their images, "
        "evaluations, the seed, models, and database dumps are never deleted. The worker "
        "does this by itself at the retention interval (Settings page).",
    )
    retention_cmd.add_argument(
        "--dry-run", action="store_true", help="list what would go, per rule; delete nothing"
    )
    retention_cmd.add_argument("--json", action="store_true", help="print the report as JSON")
    review = commands.add_parser(
        "review",
        help="review what the AI picked: approve, pick, rank, reject, or take one back",
        description="Each act of feedback is recorded once, keeps a copy of what was shown, "
        "and changes the exemplars at once. approve, pick, and rank also deploy the chosen "
        "poster unless given --no-deploy, and any change to the exemplars queues a taste "
        "rebuild. With a worker running, the command follows the jobs it queued.",
    )
    review_commands = review.add_subparsers(dest="review_command", required=True, metavar="cmd")
    review_list = review_commands.add_parser(
        "list", help="movies whose latest run waits for a review, policy deploys first"
    )
    review_list.add_argument("--json", action="store_true", help="print them as JSON")
    review_show = review_commands.add_parser(
        "show", help="a run, its ranked candidates with their ids, and its feedback"
    )
    review_show.add_argument("run_id", type=int)
    review_show.add_argument("--json", action="store_true", help="print it as JSON")
    approve = review_commands.add_parser("approve", help="keep the run's pick")
    approve.add_argument("run_id", type=int)
    pick = review_commands.add_parser("pick", help="choose another candidate of the run")
    pick.add_argument("run_id", type=int)
    pick.add_argument("--candidate", type=int, required=True, help="the candidate's id")
    rank = review_commands.add_parser(
        "rank", help="put candidates in order, best first, and send some to the hate pile"
    )
    rank.add_argument("run_id", type=int)
    rank.add_argument("--order", type=_id_list, required=True, help="candidate ids, e.g. 12,9,14")
    rank.add_argument("--hate", type=_id_list, default=[], help="candidate ids you dislike")
    for command in (approve, pick, rank):
        command.add_argument(
            "--no-deploy", action="store_true", help="record it without deploying the poster"
        )
    reject = review_commands.add_parser("reject", help="none of these: dislike the candidates")
    reject.add_argument("run_id", type=int)
    reject.add_argument(
        "--hate", type=_id_list, default=[], help="candidate ids (default: every one shown)"
    )
    revoke = review_commands.add_parser(
        "revoke",
        help="take an act of feedback back (its exemplars; not the library)",
        description="Revoke one event: the exemplars it made are revoked and the one its "
        "positive replaced comes back. The library is left alone: `marquee restore` puts a "
        "poster back.",
    )
    revoke.add_argument("event_id", type=int)

    sync = commands.add_parser(
        "sync",
        help="copy the movie list from Radarr and record the posters on disk",
        description="Check that Radarr's root folders map to folders here, copy every movie "
        "Radarr lists into the database, record each movie's poster (named as the Settings page "
        "says) in the folder Radarr reports for it (hashing only new or changed files), and fetch TMDB details for movies never enriched. Writes "
        "nothing to the media library. Exits 1 when a movie failed or the path check failed.",
    )
    sync.add_argument(
        "--dry-run", action="store_true", help="do everything except write to the database"
    )
    sync.add_argument("--json", action="store_true", help="print the report as JSON")

    api = commands.add_parser(
        "api",
        help="serve the HTTP API",
        description="Serve the HTTP API under uvicorn until interrupted. Every /api route "
        "needs the API key (marquee api-key show) or a signed-in session; signing in, the "
        "first steps of setup, /health/live, and /health/ready do not.",
    )
    api.add_argument("--host", help="address to listen on (default: API_HOST)")
    api.add_argument("--port", type=int, help="port to listen on (default: API_PORT)")

    account_cmd = commands.add_parser(
        "account",
        help="the administrator account the browser signs in with",
        description="The one administrator account: a username and a password. The first "
        "visitor makes it in the setup pages; these commands make it on a headless install, "
        "show it, and reset a lost password. A password is read from standard input when "
        "it is not a terminal, otherwise from a prompt; never from an argument.",
    )
    account_commands = account_cmd.add_subparsers(
        dest="account_command", required=True, metavar="command"
    )
    account_create = account_commands.add_parser(
        "create",
        help="make the account (refused once one exists)",
        description="Make the administrator account. The password is read from standard "
        "input (one line) or a prompt. Refused once an account exists.",
    )
    account_create.add_argument("--username", required=True, help="the username to sign in with")
    account_commands.add_parser(
        "reset-password",
        help="set a new password and sign every browser out",
        description="Set a new password without the old one, for a lost password, and sign "
        "every browser out. In the container: docker compose exec marquee marquee account "
        "reset-password",
    )
    account_commands.add_parser(
        "show",
        help="print the username and when the password last changed",
        description="Print the username, when the password last changed, and whether "
        "first-run setup is finished.",
    )

    api_key = commands.add_parser(
        "api-key",
        help="show or regenerate the API key",
        description="The API key a script sends in a header (Authorization: Bearer, or "
        "X-Api-Key). The browser signs in with the account instead. It is kept in the "
        "database, encrypted; the first start stores API_KEY from the environment, or a "
        "generated key when that is not set.",
    )
    api_key_commands = api_key.add_subparsers(
        dest="api_key_command", required=True, metavar="command"
    )
    api_key_commands.add_parser(
        "show",
        help="print the API key",
        description="Print the API key alone on standard output, storing one first when the "
        "database has none.",
    )
    api_key_commands.add_parser(
        "regenerate",
        help="make a new API key and sign every browser out",
        description="Store a new random API key and print it. The old key stops working "
        "within a few seconds, and every session is signed out: browsers sign in again.",
    )

    api_schema = commands.add_parser(
        "api-schema",
        help="write the API's OpenAPI document for the web app",
        description="Write the HTTP API's OpenAPI document to frontend/openapi.json, which the "
        "web app's TypeScript types are generated from. With --check, write nothing and exit 1 "
        "when the file is missing or differs from what the API would write now.",
    )
    api_schema.add_argument(
        "--output",
        type=Path,
        default=Path("frontend") / "openapi.json",
        help="where to write it (default: frontend/openapi.json)",
    )
    api_schema.add_argument(
        "--check", action="store_true", help="exit 1 when the file is not current"
    )

    worker = commands.add_parser(
        "worker",
        help="run the job queue",
        description="Run queued jobs until stopped; SIGTERM or Ctrl-C stops it gracefully, "
        "putting unfinished jobs back in the queue. Only one worker runs at a time. GPU jobs "
        "run in a child process, stopped after the GPU idle timeout (Settings) without a job.",
    )
    worker_mode = worker.add_mutually_exclusive_group()
    worker_mode.add_argument(
        "--drain",
        action="store_true",
        help="exit once nothing in the queue is runnable; scheduled work is not queued",
    )
    worker_mode.add_argument(
        "--health",
        action="store_true",
        help="run nothing: exit 0 when a worker holds the queue's lock and the database "
        "answers, 1 otherwise (the worker service's health check)",
    )

    jobs = commands.add_parser("jobs", help="list, inspect, queue, cancel, and retry jobs")
    jobs_commands = jobs.add_subparsers(dest="jobs_command", required=True, metavar="command")
    jobs_list = jobs_commands.add_parser("list", help=f"the newest {JOBS_SHOWN} jobs")
    jobs_list.add_argument("--state", choices=JOB_STATES, help="only jobs in this state")
    jobs_list.add_argument("--kind", help="only jobs of this kind")
    jobs_list.add_argument("--json", action="store_true", help="print the jobs as JSON")
    jobs_show = jobs_commands.add_parser("show", help="one job and its events")
    jobs_show.add_argument("id", type=int)
    jobs_enqueue = jobs_commands.add_parser(
        "enqueue",
        help="queue a job of a registered kind",
        description="Queue a job of a registered kind: library_sync, gpu_selftest, or "
        'poster_run (whose payload needs a movie id, e.g. {"movie_id": 12}). A kind that '
        "allows one active job (per movie, for runs) returns the one already queued or "
        "running.",
    )
    jobs_enqueue.add_argument("kind")
    jobs_enqueue.add_argument("--payload", default="{}", help="a JSON object (default {})")
    jobs_enqueue.add_argument("--priority", type=int, default=0, help="higher runs first")
    jobs_cancel = jobs_commands.add_parser(
        "cancel", help="cancel a queued job, or ask a running one to stop"
    )
    jobs_cancel.add_argument("id", type=int)
    jobs_retry = jobs_commands.add_parser(
        "retry", help="queue a failed or cancelled job again, as new"
    )
    jobs_retry.add_argument("id", type=int)

    db = commands.add_parser("db", help="create and inspect the database schema")
    db_commands = db.add_subparsers(dest="db_command", required=True, metavar="command")
    db_commands.add_parser(
        "upgrade",
        help="apply every migration the database lacks",
        description="Bring the database's schema up to the newest migration in the package.",
    )
    db_commands.add_parser(
        "status",
        help="show the database's schema revision; exit 1 unless it is the newest",
    )
    db_commands.add_parser(
        "backup",
        help="dump the database now (no worker or job needed)",
        description="Dump the whole database to <data>/backups/db/manual-<UTC time>-<schema "
        "revision>.dump with pg_dump, and check the dump reads back before it counts. Works "
        "with the worker stopped and before a migration (the database itself must be up). "
        "Marquee never deletes a dump made this way.",
    )
    backups = db_commands.add_parser("backups", help="list the database dumps, newest first")
    backups.add_argument("--json", action="store_true", help="print them as JSON")
    restore_db = db_commands.add_parser(
        "restore",
        help="replace the database's contents with a dump (in the container it stops the rest itself)",
        description="Replace everything in the database with the dump. Refused unless --yes "
        "is given, the file reads as a dump, no worker is running, and nothing else is "
        "connected to the database (stop the API, the worker, and the web app first; in "
        "the container the command does so itself, and starts them again). The "
        "database as it is is dumped first (pre-restore-<time>.dump, the newest three kept); "
        "the dump is loaded in one transaction, so a failure leaves the database as it was; "
        "then the schema is brought to the newest migration if the dump is older. Files in "
        "the data folder newer than the dump are not undone.",
    )
    restore_db.add_argument(
        "file", type=Path, help="the dump: a path, or a file name in <data>/backups/db"
    )
    restore_db.add_argument("--yes", action="store_true", help="go ahead: this is destructive")
    revision = db_commands.add_parser(
        "revision",
        help="write a new migration from the models (for developers)",
        description="Compare the ORM models with a database at the newest revision and write "
        "the difference as a new migration under marquee/db/migrations/versions/. Read and tidy "
        "it before committing it.",
    )
    revision.add_argument("-m", "--message", required=True, help="what the migration does")
    return parser


def _id_list(value: str) -> list[int]:
    """Comma-separated ids, as `--order 12,9,14` gives them."""
    try:
        ids = [int(part) for part in value.replace(" ", ",").split(",") if part]
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a list of ids like 12,9,14") from None
    if not ids:
        raise argparse.ArgumentTypeError("give at least one id")
    return ids


def _show_trainer_lines() -> None:
    """The trainer logs what it finds; the command run by hand prints those lines plainly.
    Its line for each poster stays out: the progress bar says that."""
    shown = logging.StreamHandler(sys.stdout)
    shown.addFilter(lambda record: str(record.msg).startswith("TASTE | "))
    trainer = logging.getLogger("marquee.taste.trainer")
    trainer.handlers = [shown]
    trainer.setLevel(logging.INFO)


def _quiet_logging(level: str = "ERROR") -> None:
    """Keep the console to the command's own output; only real problems reach stderr."""
    from marquee.logging import setup_logging

    setup_logging(level=level)
    logging.captureWarnings(True)
    warnings.simplefilter("ignore")


def _fail(command: str, message: str) -> int:
    print(f"marquee {command}: {message}", file=sys.stderr)
    return 1


def _error_line(exc: BaseException) -> str:
    """The first line of an error, with every configured secret blanked out."""
    from marquee.config import settings

    cause = getattr(exc, "orig", None) or exc
    lines = str(cause).strip().splitlines()
    text = f"{type(cause).__name__}: {lines[0]}" if lines else type(cause).__name__
    for secret in settings.secret_values():
        text = text.replace(secret, "***")
    return text


def _database_target() -> str:
    """Where the database is, without the password."""
    from marquee.config import settings

    return (
        f"{settings.POSTGRES_USER}@{settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}"
        f"/{settings.POSTGRES_DB}"
    )


def _print_sync_report(report: Any) -> None:
    print(
        f"radarr    {report.movies_listed} movies listed; {report.root_folders_checked} root folders map to folders here"
    )
    print(
        f"movies    {report.created} created, {report.updated} updated, "
        f"{report.unchanged} unchanged, {report.retired} retired, {report.failed} failed"
    )
    if report.failed_radarr_ids:
        print(f"          failed Radarr ids: {', '.join(str(i) for i in report.failed_radarr_ids)}")
    print(f"with file {report.with_file}")
    print(
        f"posters   {report.posters_found} found, {report.posters_hashed} hashed, "
        f"{report.posters_removed} removed, {report.posters_unreadable} unreadable, "
        f"{report.posters_replaced_by_hand} of Marquee's replaced by hand"
    )
    if report.posters_other_name or report.posters_unnamed:
        print(
            f"          {report.posters_other_name} under another name (left alone), "
            f"{report.posters_unnamed} cannot be named"
        )
    if report.tmdb_skipped:
        print("tmdb      skipped: TMDB is not set (Settings page)")
    else:
        print(f"tmdb      {report.tmdb_enriched} enriched, {report.tmdb_failed} failed")
    print(f"folders on disk with no Radarr movie: {len(report.folders_without_movie)}")
    for name in report.folders_without_movie:
        print(f"  {name}")
    print(f"movies with a file whose folder was not found: {len(report.movies_without_folder)}")
    for name in report.movies_without_folder:
        print(f"  {name}")
    print(f"took      {report.seconds:.1f} s")
    if report.dry_run:
        print("dry run   nothing was written to the database")


def _sync(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.integrations.arr import ArrClientError
    from marquee.library import sync

    _quiet_logging("WARNING")
    try:
        report = asyncio.run(sync.sync_from_settings(dry_run=args.dry_run))
    except sync.SyncError as exc:
        return _fail("sync", str(exc))
    except ArrClientError as exc:
        return _fail("sync", f"Radarr: {_error_line(exc)}")
    except SQLAlchemyError as exc:
        return _fail("sync", f"{_database_target()}: {_error_line(exc)}")
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_sync_report(report)
    return 0 if report.ok else 1


def _stored_log_level() -> str:
    """The Settings page's log level, read once at start (the environment's LOG_LEVEL, or
    info, while the database does not answer)."""
    from marquee.library import app_settings

    return asyncio.run(app_settings.read_all_with_own_engine())["log_level"]


def _api(args: argparse.Namespace) -> int:
    from marquee.api.app import serve
    from marquee.config import settings
    from marquee.logging import setup_logging

    setup_logging(level=_stored_log_level())
    serve(args.host or settings.API_HOST, args.port or settings.API_PORT)
    return 0


def _read_password(prompt: str) -> str | None:
    """A password from standard input (its first line) when that is not a terminal,
    otherwise from a prompt asked twice. None when nothing was given or the two differ."""
    import getpass

    if not sys.stdin.isatty():
        line = sys.stdin.readline()
        return line.rstrip("\r\n") or None
    first = getpass.getpass(f"{prompt}: ")
    second = getpass.getpass(f"{prompt} again: ")
    if first != second:
        print("marquee account: the two passwords differ", file=sys.stderr)
        return None
    return first or None


def _account(args: argparse.Namespace) -> int:
    import datetime

    from sqlalchemy.exc import SQLAlchemyError

    from marquee.library import account

    name = f"account {args.account_command}"
    try:
        if args.account_command == "show":
            view, completed = asyncio.run(account.show_with_own_engine())
            if view is None:
                print("Account: none")
            else:
                changed = view.password_changed_at.astimezone(datetime.UTC).strftime(
                    "%Y-%m-%d %H:%M UTC"
                )
                print(f"Username: {view.username}")
                print(f"Password changed: {changed}")
            print(f"Setup: {'complete' if completed is not None else 'not complete'}")
            return 0
        if args.account_command == "create":
            username = account.check_username(args.username)
            password = _read_password("Password")
            if password is None:
                return _fail(name, "no password given")
            asyncio.run(account.create_with_own_engine(username, password))
            print(f"Account created: {username}")
            return 0
        password = _read_password("New password")
        if password is None:
            return _fail(name, "no password given")
        signed_out = asyncio.run(account.set_password_with_own_engine(password))
        print(f"Password changed. Sessions signed out: {signed_out}.")
        return 0
    except account.AccountError as exc:
        return _fail(name, str(exc))
    except account.AccountExistsError:
        return _fail(name, "an account exists already; reset its password instead")
    except account.NoAccountError:
        return _fail(name, "no account exists; make one with: marquee account create")
    except (SQLAlchemyError, OSError) as exc:
        return _fail(name, f"the database does not answer ({type(exc).__name__})")


def _api_key(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.library import api_access

    try:
        if args.api_key_command == "show":
            print(asyncio.run(api_access.show_with_own_engine()))
            return 0
        key, signed_out = asyncio.run(api_access.regenerate_with_own_engine())
    except api_access.KeyUnavailableError as exc:
        print(f"marquee api-key: {exc}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as exc:
        print(
            f"marquee api-key: the database does not answer ({type(exc).__name__})", file=sys.stderr
        )
        return 1
    print(key)
    print(
        f"The old key stops working within a few seconds. Sessions signed out: {signed_out}.",
        file=sys.stderr,
    )
    return 0


def _api_schema(args: argparse.Namespace) -> int:
    from marquee.api.app import openapi_document

    document = openapi_document()
    path: Path = args.output
    if args.check:
        try:
            current = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        if current != document:
            return _fail("api-schema", f"{path} is not current; run `marquee api-schema`")
        print(f"{path} is current")
        return 0
    if not path.parent.is_dir():
        return _fail("api-schema", f"{path.parent} is not a folder")
    path.write_text(document, encoding="utf-8")
    print(f"wrote {path} ({len(document.encode())} bytes)")
    return 0


def _worker(args: argparse.Namespace) -> int:
    import psycopg
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.jobs.worker import (
        Worker,
        WorkerAlreadyRunningError,
        WorkerLostLockError,
        serve,
    )
    from marquee.logging import setup_logging

    if args.health:
        return _worker_health()
    setup_logging(level=_stored_log_level())
    try:
        asyncio.run(serve(Worker(drain=args.drain, services=True, manage_logging=True)))
    except (WorkerAlreadyRunningError, WorkerLostLockError) as exc:
        return _fail("worker", str(exc))
    except (SQLAlchemyError, psycopg.Error, OSError) as exc:
        return _fail("worker", f"{_database_target()}: {_error_line(exc)}")
    return 0


def _worker_health() -> int:
    """Exit 0 only when a worker holds the queue's lock and the database answers."""
    import psycopg

    from marquee.config import settings
    from marquee.jobs.queries import worker_holds_lock

    try:
        held = worker_holds_lock(settings.database_url_sync)
    except psycopg.Error as exc:
        return _fail("worker --health", f"{_database_target()}: {_error_line(exc)}")
    if not held:
        return _fail("worker --health", "no worker holds the queue's lock")
    print("a worker holds the queue's lock")
    return 0


def _when(value: Any) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value is not None else "-"


def _print_jobs(page: Any) -> None:
    print(f"{'id':>6}  {'kind':<14} {'state':<10} {'try':<5} {'created (UTC)':<19}  error")
    for job in page.items:
        tries = f"{job.attempt}/{job.max_attempts}"
        error = (job.error or "")[:60]
        print(
            f"{job.id:>6}  {job.kind:<14} {job.state:<10} {tries:<5} "
            f"{_when(job.created_at):<19}  {error}"
        )
    print(f"{len(page.items)} of {page.total} job(s)")


def _print_job(job: Any, events: list[Any]) -> None:
    print(f"job       {job.id} {job.kind} ({job.job_class})")
    print(f"state     {job.state}{' (cancel requested)' if job.cancel_requested else ''}")
    print(f"attempt   {job.attempt} of {job.max_attempts}; priority {job.priority}")
    if job.parent_id is not None:
        print(f"batch     {job.parent_id}")
    print(f"payload   {json.dumps(job.payload)}")
    print(
        f"created   {_when(job.created_at)}  started {_when(job.started_at)}  "
        f"finished {_when(job.finished_at)}"
    )
    if job.state == "queued":
        print(f"runs from {_when(job.run_after)}")
    if job.progress is not None:
        print(f"progress  {json.dumps(job.progress)}")
    if job.error is not None:
        print(f"error     {job.error}")
    if job.result is not None:
        print(f"result    {json.dumps(job.result, indent=2)}")
    print("events")
    for event in events:
        detail = " ".join(
            part
            for part in (event.message or "", json.dumps(event.data) if event.data else "")
            if part
        )
        print(f"  {event.id:>6}  {_when(event.at)}  {event.type:<16} {detail}")


async def _jobs_async(args: argparse.Namespace) -> int:
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.jobs import queries, queue
    from marquee.jobs.handlers import poster_run
    from marquee.jobs.registry import default_registry

    command = f"jobs {args.jobs_command}"
    if args.jobs_command == "enqueue":
        kinds = default_registry()
        if args.kind not in kinds:
            return _fail(command, f"unknown job kind {args.kind!r}; one of {', '.join(kinds)}")
        try:
            payload = json.loads(args.payload)
        except json.JSONDecodeError as exc:
            return _fail(command, f"--payload is not JSON: {exc}")
        if not isinstance(payload, dict):
            return _fail(command, "--payload must be a JSON object")
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            if args.jobs_command == "list":
                page = await queries.list_jobs(
                    session, state=args.state, kind=args.kind, page_size=JOBS_SHOWN
                )
                if args.json:
                    print(json.dumps([queries.job_dict(job) for job in page.items], indent=2))
                else:
                    _print_jobs(page)
            elif args.jobs_command == "show":
                job = await queries.get_job(session, args.id)
                if job is None:
                    return _fail(command, f"no job {args.id}")
                _print_job(job, await queries.job_events(session, args.id))
            elif args.jobs_command == "enqueue":
                if args.kind == poster_run.POSTER_RUN.name:
                    await poster_run.require_profile_for_runs(session)
                elif args.kind == poster_run.POSTER_RUN_MASKED.name:
                    await poster_run.require_profile()
                job, created = await queue.enqueue(
                    session, kinds[args.kind], payload, priority=args.priority
                )
                said = "queued" if created else f"already {job.state}; not queued again"
                print(f"job {job.id} {job.kind} {said}")
            elif args.jobs_command == "cancel":
                job = await queue.request_cancel(session, args.id)
                said = "cancelled" if job.state == "cancelled" else "asked to stop"
                print(f"job {job.id} {job.kind} {said}")
            elif args.jobs_command == "retry":
                await poster_run.check_retry(session, args.id)
                job = await queue.retry(session, args.id)
                print(f"job {job.id} {job.kind} queued again")
    except (
        queue.JobNotFoundError,
        queue.JobStateError,
        poster_run.NoTasteProfileError,
        ValueError,
    ) as exc:
        return _fail(command, str(exc))
    finally:
        await engine.dispose()
    return 0


def _jobs(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_jobs_async(args))
    except SQLAlchemyError as exc:
        return _fail(f"jobs {args.jobs_command}", f"{_database_target()}: {_error_line(exc)}")


def _db(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.config import settings
    from marquee.db import migrate
    from marquee.maintenance import dumps

    _quiet_logging()
    command = f"db {args.db_command}"
    try:
        if args.db_command == "status":
            state = migrate.status()
            print(f"database  {_database_target()}")
            print(f"revision  {state.current or 'none'}")
            print(f"head      {state.head}")
            if not state.at_head:
                print("status    behind; run `marquee db upgrade`")
                return 1
            print("status    at head")
            return 0
        if args.db_command == "upgrade":
            before = migrate.status()
            after = migrate.upgrade()
            print(f"database  {_database_target()}")
            print(f"before    {before.current or 'none'}")
            print(f"after     {after.current or 'none'}")
            print("status    at head" if after.at_head else "status    behind")
            return 0 if after.at_head else 1
        if args.db_command == "revision":
            path = migrate.revision(args.message)
            print(f"wrote     {path}")
            return 0
        if args.db_command == "backup":
            made = dumps.make_dump("manual")
            print(f"database  {_database_target()}")
            print(f"folder    {settings.db_backups_dir}")
            print(f"file      {made.file}")
            print(f"size      {made.size_bytes:,} bytes")
            print(f"sha256    {made.sha256}")
            print(f"revision  {made.revision or 'none'}")
            print(
                f"took      {made.seconds:.1f} s (pg_dump {made.client_major}, server {made.server_major})"
            )
            return 0
        if args.db_command == "backups":
            found = dumps.list_dumps()
            if args.json:
                print(json.dumps([dump.to_dict() for dump in found], indent=2))
                return 0
            print(f"folder    {settings.db_backups_dir}")
            print(f"{'made (UTC)':<19}  {'kind':<11}  {'revision':<8}  {'size':>14}  file")
            for dump in found:
                print(
                    f"{_when(dump.made_at):<19}  {dump.kind:<11}  {dump.revision or '-':<8}  "
                    f"{dump.size_bytes:>14,}  {dump.name}"
                )
            print(f"{len(found)} dump(s), {sum(d.size_bytes for d in found):,} bytes")
            return 0
        if args.db_command == "restore":
            return _db_restore(args.file, confirmed=args.yes)
    except dumps.DumpError as exc:
        return _fail(command, str(exc))
    except migrate.MigrationError as exc:
        return _fail(command, str(exc))
    except SQLAlchemyError as exc:
        return _fail(command, f"{_database_target()}: {_error_line(exc)}")
    raise AssertionError(f"unhandled db command {args.db_command!r}")


def _db_restore(file: Path, *, confirmed: bool) -> int:
    import psycopg

    from marquee.config import settings
    from marquee.jobs.queries import worker_holds_lock
    from marquee.maintenance import dumps

    if not file.is_absolute() and not file.exists():
        file = settings.db_backups_dir / file

    def worker_running() -> bool:
        try:
            return worker_holds_lock(settings.database_url_sync)
        except psycopg.Error as exc:
            raise dumps.DumpError(f"the database {_database_target()} cannot be reached") from exc

    print(f"database  {_database_target()}")
    # Flushed now: a refusal goes to standard error, which is not buffered, and would come out
    # before these lines when standard output is a pipe.
    print(f"dump      {file}", flush=True)
    done = dumps.restore(file, confirmed=confirmed, worker_holds_lock=worker_running)
    print(f"before    saved as {done.pre_restore}" if done.pre_restore else "before    no tables")
    for name in done.pre_restore_deleted:
        print(f"deleted   {name} (the newest {dumps.PRE_RESTORE_KEEP} pre-restore dumps are kept)")
    print(f"restored  revision {done.restored_revision or 'none'}")
    if done.upgraded:
        print(f"migrated  to revision {done.revision_now}")
    print(f"took      {done.seconds:.1f} s")
    again = (
        "Next: run `marquee doctor`. "
        if settings.production  # the container starts its services again by itself
        else "Next: run `marquee doctor`, then start the API, the worker, and the web app again. "
    )
    print(
        f"{again}Files newer than the dump were not undone: "
        "runs, poster backups, the taste profile and exemplar images in the data folder, and "
        "posters in the library."
    )
    return 0


_RULE_LABELS = {
    "jobs": "finished jobs and their events",
    "runs": "runs an answer replaced, and old blind evaluation runs",
    "run_copies": "copies in run stage folders",
    "run_slim": "large copies of runs answered over 30 days ago",
    "run_folders": "run folders with no run",
    "thumbnails": "poster thumbnails",
    "embeddings": "embedding cache",
    "leftovers": "leftovers and temporary files",
    "profiles": "old taste profile copies",
    "residuals": "old residual artifacts",
    "deployed_backups": "deployed poster backups of movies retired over 30 days ago",
    "notifications": "notifications sent over 30 days ago",
}


def _retention(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.config import settings
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.maintenance import retention

    _quiet_logging()
    command = "retention"

    async def go() -> Any:
        engine = create_engine()
        try:
            async with create_session_factory(engine)() as session:
                return await retention.run(session, dry_run=args.dry_run)
        finally:
            await engine.dispose()

    try:
        report = asyncio.run(go())
    except retention.RetentionRefusedError as exc:
        return _fail(command, str(exc))
    except SQLAlchemyError as exc:
        return _fail(command, f"{_database_target()}: {_error_line(exc)}")
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    verb = "would delete" if report.dry_run else "deleted"
    print(f"database  {_database_target()}")
    print(f"data      {settings.DATA_DIR}")
    days = f"  (retention days {report.days})" if report.days is not None else ""
    print(f"now       {report.now.isoformat()}{days}")
    for rule, total in report.totals().items():
        rows = f", {total['rows']} database row(s)" if total["rows"] else ""
        print(f"{_RULE_LABELS[rule]}: {verb} {total['count']}, {total['bytes']:,} bytes{rows}")
        for item in report.items:
            if item.rule == rule:
                print(f"  {item.name}")
    for note in report.kept:
        print(f"kept      {note}")
    count = len(report.items)
    size = sum(item.size_bytes for item in report.items)
    print(f"{'dry run: ' if report.dry_run else ''}{verb} {count} item(s), {size:,} bytes")
    return 0


FOLLOW_POLL_S = 0.5


def _score(row: dict[str, Any]) -> str:
    score = row["score"]
    return f"{score:.4f}" if isinstance(score, int | float) else "-     "


def _print_stages(stages: list[dict[str, Any]]) -> None:
    print("stages")
    for stage in stages:
        survivors = "-" if stage.get("survivors") is None else stage["survivors"]
        print(f"  {stage['stage']:<16} {survivors:>4} left  {stage.get('seconds') or 0:7.2f} s")


def _print_run_summary(summary: dict[str, Any]) -> None:
    counts = ", ".join(f"{name} {value}" for name, value in summary["counts"].items())
    unranked = summary.get("run_type") == "unranked"
    if unranked:
        print("type      unranked: nothing was checked or ranked; choose a poster in Review")
    print(f"status    {summary['status']}")
    print(f"counts    {counts}")
    ranked = summary["ranked"]
    if ranked:
        print(f"ranked    top {len(ranked)} of {summary['ranked_total']}")
        print("  rank  stack  score   file")
        for row in ranked:
            print(f"  {row['rank']:>4}  {row['stack'] or '-':<5}  {_score(row)}  {row['file']}")
    pick = summary["pick"]
    if pick:
        print(
            f"pick      {pick['stack']} {pick['file']} (score {_score(pick)}; "
            f"candidate {pick['candidate_id']})"
        )
    elif not unranked:
        print("pick      none (no candidate survived every gate)")
    print(f"run       {summary['run_id']}, in {summary['run_dir']}")
    print(f"took      {summary['seconds']:.0f} s")


def _movie_line(movie: Any) -> str:
    year = f" ({movie.year})" if movie.year else ""
    return f"{movie.title}{year}, movie {movie.id}, TMDB {movie.tmdb_id}"


class _CommandError(Exception):
    """The command cannot go on; the message is printed as it is."""


async def _find_movie(session: Any, args: argparse.Namespace) -> Any:
    from marquee.artwork import runs

    matches = await runs.find_movies_by_title(session, args.title, year=args.year)
    if args.movie_id is not None:
        matches = [movie for movie in matches if movie.id == args.movie_id]
    if not matches:
        wanted = f"{args.title!r}" + (f" ({args.year})" if args.year else "")
        if args.movie_id is not None:
            wanted += f" with id {args.movie_id}"
        raise _CommandError(
            f"no movie titled {wanted} in the database; the title is matched exactly, case "
            "ignored (run `marquee sync` if the movie is new)"
        )
    if len(matches) > 1:
        listed = "; ".join(_movie_line(movie) for movie in matches)
        raise _CommandError(
            f"{len(matches)} movies are titled {args.title!r}: {listed}. Give --year or --movie-id"
        )
    return matches[0]


async def _follow(sessions: Any, job_id: int, *, quiet: bool) -> Any:
    """Wait for a job to finish, saying when it starts; returns the finished job."""
    from marquee.jobs import queries

    said_running = False
    while True:
        async with sessions() as session:
            job = await queries.get_job(session, job_id)
        assert job is not None
        if job.state == "running" and not said_running and not quiet:
            print(f"running   attempt {job.attempt} of {job.max_attempts}", flush=True)
            said_running = True
        if job.state in ("succeeded", "failed", "cancelled"):
            return job
        await asyncio.sleep(FOLLOW_POLL_S)


async def _run_async(args: argparse.Namespace) -> int:
    from marquee.artwork import runs
    from marquee.config import settings
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.jobs import queries
    from marquee.jobs.handlers.poster_run import NoTasteProfileError, enqueue_run

    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            movie = await _find_movie(session, args)
            reason = runs.ineligible_reason(movie)
            if reason is not None:
                raise _CommandError(reason)
            worker = await queries.worker_status(session)
            if not worker.running and not args.no_wait:
                raise _CommandError(
                    "no worker is running, so nothing was queued; start one with "
                    "`marquee worker`, or give --no-wait to queue the run anyway"
                )
            try:
                job, created = await enqueue_run(session, movie.id)
            except NoTasteProfileError as exc:
                raise _CommandError(str(exc)) from exc
        said = "queued" if created else f"already {job.state}; following it"
        if not args.json:
            print(f"movie     {_movie_line(movie)}", flush=True)
            print(f"job       {job.id} poster_run {said}", flush=True)
        if args.no_wait:
            if args.json:
                print(json.dumps({"job_id": job.id, "created": created, "movie_id": movie.id}))
            return 0
        job = await _follow(sessions, job.id, quiet=args.json)
    finally:
        await engine.dispose()
    if job.state != "succeeded":
        raise _CommandError(f"job {job.id} {job.state}: {job.error or 'no error recorded'}")
    summary = {
        **job.result,
        "job_id": job.id,
        "movie": {
            "id": movie.id,
            "title": movie.title,
            "year": movie.year,
            "tmdb_id": movie.tmdb_id,
            "imdb_id": movie.imdb_id,
        },
        "run_dir": str(settings.runs_dir / job.result["run_folder"]),
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_stages(summary["stages"])
        _print_run_summary(summary)
    return 0


def _run(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_run_async(args))
    except _CommandError as exc:
        return _fail("run", str(exc))
    except SQLAlchemyError as exc:
        return _fail("run", f"{_database_target()}: {_error_line(exc)}")
    except KeyboardInterrupt:
        return _fail("run", "stopped following; the job goes on (`marquee jobs show <id>`)")


def _queued_line(job: Any, created: bool) -> str:
    if created:
        return f"job {job.id} {job.kind} queued"
    return f"job {job.id} {job.kind} already {job.state}; not queued again"


def _print_runs(page: Any) -> None:
    print(f"{'id':>6}  {'movie':>6}  {'state':<10} {'ranked':>6}  {'started (UTC)':<19}  folder")
    for run in page.items:
        ranked = "-" if run.ranked_count is None else run.ranked_count
        print(
            f"{run.id:>6}  {run.movie_id:>6}  {run.state:<10} {ranked:>6}  "
            f"{_when(run.started_at):<19}  {run.run_folder}{'  (masked)' if run.masked else ''}"
            f"{'  (unranked)' if run.run_type == 'unranked' else ''}"
        )
    print(f"{len(page.items)} of {page.total} run(s)")


def _run_dict(run: Any) -> dict[str, Any]:
    return {
        "id": run.id,
        "movie_id": run.movie_id,
        "run_type": run.run_type,
        "job_id": run.job_id,
        "state": run.state,
        "run_folder": run.run_folder,
        "engine_status": run.engine_status,
        "ranked_count": run.ranked_count,
        "candidate_count": run.candidate_count,
        "scorer_name": run.scorer_name,
        "residual_id": run.residual_id,
        "masked": run.masked,
        "error": run.error,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def _candidate_dict(row: Any) -> dict[str, Any]:
    stack = f"{row.stack_rank}{row.stack_label or ''}" if row.stack_rank is not None else None
    return {
        "id": row.id,
        "source_file": row.source_file,
        "sha256": row.sha256,
        "stage_reached": row.stage_reached,
        "rejection_reason": row.rejection_reason,
        "rank": row.rank,
        "final_score": row.final_score,
        "stack": stack,
        "is_pick": row.is_pick,
    }


def _print_run(run: Any, candidates: list[Any]) -> None:
    from marquee.config import settings

    print(f"run       {run.id} of movie {run.movie_id} (job {run.job_id})")
    if run.masked:
        print("masked    a blind evaluation's run, without the movie's own exemplars")
    if run.run_type == "unranked":
        print("type      unranked: every poster by design, none checked or ranked")
    print(f"state     {run.state}{f' ({run.engine_status})' if run.engine_status else ''}")
    if run.scorer_name:
        residual = f" (training {run.residual_id})" if run.residual_id else ""
        print(f"scorer    {run.scorer_name}{residual}")
    print(f"started   {_when(run.started_at)}  finished {_when(run.finished_at)}")
    if run.error:
        print(f"error     {run.error}")
    print(f"folder    {settings.runs_dir / run.run_folder}")
    if run.counts:
        print(f"counts    {', '.join(f'{k} {v}' for k, v in run.counts.items())}")
    print("  cand  rank  stack  score   file                              fate")
    for row in candidates:
        c = _candidate_dict(row)
        score = f"{c['final_score']:.4f}" if c["final_score"] is not None else "-     "
        fate = "pick" if c["is_pick"] else (c["rejection_reason"] or c["stage_reached"] or "-")
        print(
            f"  {c['id']:>4}  {c['rank'] or '-':>4}  {c['stack'] or '-':<5}  {score}  "
            f"{c['source_file']:<33} {fate}"
        )


def _deployment_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "movie_id": row.movie_id,
        "action": row.action,
        "initiated_by": row.initiated_by,
        "run_id": row.run_id,
        "candidate_id": row.candidate_id,
        "source_file": row.source_file,
        "job_id": row.job_id,
        "new_sha256": row.new_sha256,
        "previous_sha256": row.previous_sha256,
        "previous_origin": row.previous_origin,
        "backup_file": row.backup_file,
        "restores_deployment_id": row.restores_deployment_id,
        "restore_puts_back": row.previous_sha256,
        "created_at": row.created_at.isoformat(),
    }


def _print_deployments(page: Any) -> None:
    print(
        f"{'id':>6}  {'movie':>6}  {'action':<8} {'by':<7} {'created (UTC)':<19}  "
        f"{'wrote':<12}  a restore of it puts back"
    )
    for row in page.items:
        new = (row.new_sha256 or "no poster")[:12]
        back = (
            f"{row.previous_sha256[:12]} ({row.previous_origin})"
            if row.previous_sha256
            else "no poster"
        )
        undoes = f"  (undid {row.restores_deployment_id})" if row.restores_deployment_id else ""
        print(
            f"{row.id:>6}  {row.movie_id:>6}  {row.action:<8} {row.initiated_by:<7} "
            f"{_when(row.created_at):<19}  {new:<12}  {back}{undoes}"
        )
    print(f"{len(page.items)} of {page.total} deployment(s)")


_POSTER_STATES = {
    "as_recorded": "as recorded",
    "replaced": "replaced since",
    "gone": "gone",
    "unreadable": "unreadable",
}


def _print_verify(report: Any) -> None:
    print("Deployed posters (each movie's newest deployment):")
    for check in report.posters:
        found = (check.found_sha256 or "-")[:12]
        recorded = (check.recorded_sha256 or "no poster")[:12]
        note = f"  ({check.note})" if check.note else ""
        print(
            f"  movie {check.movie_id:>5}  deployment {check.deployment_id:>5}  "
            f"{_POSTER_STATES[check.state]:<14}  recorded {recorded:<12}  found {found:<12}  "
            f"{check.title}{note}"
        )
    print("Backups the deployments name:")
    for check in report.backups:
        note = f"  ({check.note})" if check.note else ""
        names = ", ".join(str(i) for i in check.deployment_ids)
        print(
            f"  {check.state:<8} {check.backup_file or '(none recorded)'}  "
            f"deployment(s) {names}{note}"
        )
    counts = report.counts()
    posters = ", ".join(f"{n} {_POSTER_STATES[s]}" for s, n in counts["posters"].items())
    backups = ", ".join(f"{n} {s}" for s, n in counts["backups"].items())
    print(f"{len(report.posters)} movie(s): {posters}")
    print(f"{len(report.backups)} backup(s): {backups}")
    if not report.ok:
        print("A backup is missing or damaged: the poster it holds cannot be put back.")


def _print_recovery(report: Any) -> None:
    verb = "would restore" if report.dry_run else "restored"
    backed = "would backfill" if report.dry_run else "backfilled"
    print(
        f"checked   {report.checked} deployed movie(s): {report.intact} intact "
        f"({backed} {report.backfilled}), {verb} {report.restored}, "
        f"{report.replaced} replaced on disk, {report.missing_backup} missing backup"
    )
    if (
        report.missing_folder
        or report.stale_movie_file
        or report.unnamed
        or report.active_write
        or report.unreadable
    ):
        print(
            f"skipped   {report.missing_folder} missing folder, "
            f"{report.stale_movie_file} stale movie file, {report.unnamed} unnamed, "
            f"{report.active_write} active write, {report.unreadable} unreadable"
        )
    for item in report.items:
        if item.outcome == "intact":
            continue
        note = f"  ({item.note})" if item.note else ""
        print(
            f"  movie {item.movie_id:>5}  {item.outcome:<16}  {item.sha256[:12]}  "
            f"{item.title}{note}"
        )
    print(f"took      {report.seconds:.1f} s")
    if report.dry_run:
        print("dry run   nothing was written")


async def _artwork_async(args: argparse.Namespace) -> int:
    from marquee.artwork import deploy, recovery, runs, verify
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.jobs.handlers import poster_run, poster_write

    status = 0
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            if args.command == "runs" and args.runs_command == "list":
                page = await runs.list_runs(
                    session,
                    movie_id=args.movie_id,
                    state=args.state,
                    masked={"false": False, "true": True, "any": None}[args.masked],
                    page_size=JOBS_SHOWN,
                )
                if args.json:
                    print(json.dumps([_run_dict(run) for run in page.items], indent=2))
                else:
                    _print_runs(page)
            elif args.command == "runs" and args.runs_command == "show":
                run = await runs.get_run(session, args.id)
                if run is None:
                    raise _CommandError(f"no run {args.id}")
                candidates = await runs.candidates_of(session, args.id)
                if args.json:
                    out = {**_run_dict(run), "counts": run.counts, "stages": run.stages}
                    out["candidates"] = [_candidate_dict(c) for c in candidates]
                    print(json.dumps(out, indent=2))
                else:
                    _print_run(run, candidates)
            elif args.command == "runs" and args.runs_command == "batch":
                parent, children, found = await poster_run.enqueue_scope(
                    session, args.scope, limit=args.limit
                )
                for child in children:
                    print(f"job {child.id} poster_run queued (movie {child.payload['movie_id']})")
                print(
                    f"batch {parent.id}: {len(children)} run(s) queued for {found} movie(s) "
                    f"in scope {args.scope}; {found - len(children)} already active"
                )
            elif args.command == "deploy":
                if await runs.get_run(session, args.run_id) is None:
                    raise _CommandError(f"no run {args.run_id}")
                candidate_id = args.candidate
                if candidate_id is None:
                    pick = await runs.pick_of(session, args.run_id)
                    if pick is None:
                        raise _CommandError(f"run {args.run_id} has no pick")
                    candidate_id = pick.id
                elif await runs.get_candidate(session, args.run_id, candidate_id) is None:
                    raise _CommandError(
                        f"candidate {candidate_id} is not one of run {args.run_id}'s"
                    )
                job, created = await poster_write.enqueue_deploy(session, candidate_id)
                print(_queued_line(job, created))
            elif args.command == "deployments" and args.deployments_command == "verify":
                report = await verify.verify_deployments(session)
                if args.json:
                    print(json.dumps(report.to_dict(), indent=2))
                else:
                    _print_verify(report)
                status = 0 if report.ok else 1
            elif args.command == "deployments" and args.deployments_command == "recover":
                await session.commit()
                rec = await recovery.recover_posters(sessions, dry_run=args.dry_run)
                if args.json:
                    print(json.dumps(rec.to_dict(), indent=2))
                else:
                    _print_recovery(rec)
            elif args.command == "deployments":
                page = await deploy.list_deployments(
                    session, movie_id=args.movie_id, page_size=JOBS_SHOWN
                )
                if args.json:
                    print(json.dumps([_deployment_dict(row) for row in page.items], indent=2))
                else:
                    _print_deployments(page)
            elif args.command == "restore":
                job, created = await poster_write.enqueue_restore(session, args.deployment_id)
                print(_queued_line(job, created))
    except (
        poster_write.WriteRefusedError,
        poster_run.NoTasteProfileError,
        recovery.RecoveryError,
    ) as exc:
        raise _CommandError(str(exc)) from exc
    finally:
        await engine.dispose()
    return status


def _artwork(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    name = args.command + (
        f" {args.runs_command}"
        if args.command == "runs"
        else f" {args.deployments_command}"
        if args.command == "deployments"
        else ""
    )
    try:
        return asyncio.run(_artwork_async(args))
    except _CommandError as exc:
        return _fail(name, str(exc))
    except SQLAlchemyError as exc:
        return _fail(name, f"{_database_target()}: {_error_line(exc)}")


def _apply_engine_values() -> str | None:
    """Run the engine in this process with the engine values saved on the Settings page
    (the text reader's rules decide how an exemplar is measured) and on the processor it
    chose, as the GPU child does. Returns why it cannot run here (the chosen processor is
    not usable), or ``None``."""
    from marquee.config.pipeline import apply_engine_values
    from marquee.library import processor
    from marquee.ml import backends

    apply_engine_values(asyncio.run(_engine_payload())["fields"])
    selection = asyncio.run(processor.selection_with_own_engine())
    if selection.error is not None:
        return selection.error
    backends.activate(selection.backend.name)
    return None


async def _engine_payload() -> dict[str, Any]:
    from marquee.library import engine_settings

    return await engine_settings.payload_with_own_engine()


def _rescan_refusal() -> str | None:
    """Why ``taste seed --rescan`` must not run, or ``None``
    (:func:`marquee.taste.seed.library_written`). If the database cannot be asked, that
    cannot be ruled out, and the rescan is refused too."""
    from sqlalchemy.exc import SQLAlchemyError

    from marquee.taste import seed

    try:
        reason = asyncio.run(_ask_database(seed.library_written))
    except (SQLAlchemyError, OSError) as exc:
        return (
            f"--rescan needs the database to confirm Marquee has written no poster yet; "
            f"{_database_target()}: {_error_line(exc)}"
        )
    if reason:
        from marquee.config import pipeline_settings

        return (
            f"--rescan is refused: {reason}. The staged set in "
            f"{pipeline_settings.TASTE_SEEDING_DIR} stays the record of your own picks; "
            "use --reuse to rebuild from it"
        )
    return None


def _exemplar_refusal() -> str | None:
    """Why ``taste seed`` must not run in any form, or ``None``
    (:func:`marquee.taste.seed.exemplar_refusal`). A database whose schema predates
    exemplars has none. If the database cannot be asked, that cannot be ruled out, and the
    seed is refused."""
    from sqlalchemy.exc import ProgrammingError, SQLAlchemyError

    from marquee.taste import seed

    try:
        return asyncio.run(_ask_database(seed.exemplar_refusal))
    except ProgrammingError:
        return None  # no exemplars table yet
    except (SQLAlchemyError, OSError) as exc:
        return (
            "the seed needs the database to confirm no exemplar record exists yet; "
            f"{_database_target()}: {_error_line(exc)}"
        )


async def _ask_database(question: Callable[[Any], Awaitable[str | None]]) -> str | None:
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            return await question(session)
    finally:
        await engine.dispose()


async def _import_seed_async() -> int:
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.taste import seed

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            report = await seed.import_seed(session)
            if report.problems:
                await session.rollback()
            else:
                await session.commit()
    finally:
        await engine.dispose()
    if report.problems:
        print(f"marquee taste import-seed: nothing imported; {len(report.problems)} problem(s):")
        for problem in report.problems:
            print(f"  {problem}")
        return 1
    profile = f"profile {report.profile_id} ({(report.profile_sha256 or '')[:12]})"
    if report.already:
        print(
            f"already imported: {report.entries} seed exemplars and {profile} are registered; "
            "nothing changed"
        )
        return 0
    print(f"imported  {report.created} seed exemplars, active positives")
    print(f"profile   {profile} registered as it is, active; source seed")
    print(f"revision  {report.revision}")
    return 0


def _import_seed() -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_import_seed_async())
    except SQLAlchemyError as exc:
        return _fail("taste import-seed", f"{_database_target()}: {_error_line(exc)}")


def _print_rebuild(job: Any) -> None:
    result = job.result or {}
    if result.get("skipped"):
        print(f"skipped   {result['skipped']} (revision {result['revision'][:12]})")
        if result.get("profile_id"):
            print(f"profile   {result['profile_id']} ({result['sha256'][:12]}) stays active")
        return
    how = "built" if result.get("built") else "published from an earlier attempt's build"
    print(
        f"profile   {result['profile_id']} ({result['sha256'][:12]}) {how}, active; "
        f"{result['positives']} positives, {result['negatives']} negatives, "
        f"{result['movies']} movies"
    )
    print(f"revision  {result['revision']}")
    previous = result.get("previous_profile_id")
    if previous == result["profile_id"]:
        print("same      the build is byte for byte the profile that was already active")
    elif previous:
        print(f"replaces  profile {previous}")
    print(f"took      {result['seconds']:.0f} s")
    if (trained := result.get("residual")) is not None:
        print(f"residual  {_training_text(trained)}")


def _training_text(trained: dict[str, Any]) -> str:
    if trained.get("outcome") == "failed":
        return f"training failed: {trained.get('reason') or trained.get('error')}"
    what = "activated" if trained.get("activated") else "no change"
    reason = f" ({trained['reason']})" if trained.get("reason") else ""
    return (
        f"training {trained.get('training_id')}: {what}{reason}; "
        f"{trained.get('subjects')} movie(s), {trained.get('pairs')} pair(s)"
    )


async def _taste_rebuild_async(args: argparse.Namespace) -> int:
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.jobs import queries
    from marquee.jobs.handlers.taste_rebuild import enqueue_rebuild

    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            worker = await queries.worker_status(session)
            if not worker.running and not args.no_wait:
                raise _CommandError(
                    "no worker is running, so nothing was queued; start one with "
                    "`marquee worker`, or give --no-wait to queue the rebuild anyway"
                )
            job, created = await enqueue_rebuild(session, force=args.force)
        said = "queued" if created else f"already {job.state}; following it"
        print(f"job       {job.id} taste_rebuild {said}", flush=True)
        if args.no_wait:
            return 0
        job = await _follow(sessions, job.id, quiet=False)
    finally:
        await engine.dispose()
    if job.state != "succeeded":
        raise _CommandError(f"job {job.id} {job.state}: {job.error or 'no error recorded'}")
    _print_rebuild(job)
    return 0


def _taste_rebuild(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_taste_rebuild_async(args))
    except _CommandError as exc:
        return _fail("taste rebuild", str(exc))
    except SQLAlchemyError as exc:
        return _fail("taste rebuild", f"{_database_target()}: {_error_line(exc)}")
    except KeyboardInterrupt:
        return _fail("taste rebuild", "stopped following; the job goes on")


REVIEW_ACTIONS = {"approve": "approval", "pick": "override", "rank": "rank", "reject": "reject"}


def _exemplar_line(verb: str, row: Any) -> str:
    what = f"{row.polarity} {row.weight:g}"
    name = row.source_file or row.staged_name
    return f"  {verb:<11} exemplar {row.id}: {what}, movie {row.movie_id}, {name}"


def _print_review_result(result: Any, title: str) -> None:
    event = result.outcome.event
    if not result.created:
        print(f"event     {event.id} was recorded before with this key; nothing changed")
    if event.revokes_event_id:
        print(f"event     {event.id} revoke of event {event.revokes_event_id} ({title})")
    else:
        blind = {True: "blind", False: "not blind", None: "blind unknown"}[event.blind]
        print(f"event     {event.id} {event.action} on run {event.run_id} of {title} ({blind})")
    if event.chosen_source_file:
        same = " (the pick)" if event.chosen_source_file == event.pick_source_file else ""
        print(f"chosen    {event.chosen_source_file}{same}")
    changes = result.outcome.changes
    if not (changes.created or changes.ended or changes.reactivated):
        print("exemplars no change")
    else:
        print("exemplars")
    for row in sorted(changes.created, key=lambda r: r.id):
        print(_exemplar_line("made", row))
    for row in sorted(changes.ended, key=lambda r: r.id):
        print(_exemplar_line(row.state, row))
    for row in sorted(changes.reactivated, key=lambda r: r.id):
        print(_exemplar_line("active again", row))
    if result.deploy_job is not None:
        print(f"deploy    job {result.deploy_job.id} {result.deploy_job.kind}")
    elif result.deploy_note:
        print(f"deploy    not deployed: {result.deploy_note}")
    if result.rebuild_job is not None:
        print(f"rebuild   job {result.rebuild_job.id} taste_rebuild")
    elif result.rebuild_note:
        print(f"rebuild   not queued: {result.rebuild_note}")


async def _follow_review(sessions: Any, result: Any) -> None:
    """With a worker running, wait for the deploy and the rebuild and say how they ended."""
    from marquee.jobs import queries

    async with sessions() as session:
        worker = await queries.worker_status(session)
    jobs = [job for job in (result.deploy_job, result.rebuild_job) if job is not None]
    if not jobs:
        return
    if not worker.running:
        print("no worker is running; the jobs wait in the queue (`marquee worker`)")
        return
    for job in jobs:
        done = await _follow(sessions, job.id, quiet=True)
        if done.state != "succeeded":
            print(f"job {done.id} {done.kind} {done.state}: {done.error or 'no error recorded'}")
        elif done.kind == "taste_rebuild":
            _print_rebuild(done)
        else:
            outcome = (done.result or {}).get("outcome") or (done.result or {}).get("note")
            deployment = (done.result or {}).get("deployment_id")
            print(f"deployed  job {done.id}: {outcome}; deployment {deployment}")


def _pending_dict(row: Any) -> dict[str, Any]:
    return {
        "movie_id": row.movie_id,
        "title": row.title,
        "year": row.year,
        "run_id": row.run_id,
        "ranked": row.ranked,
        "designs": row.designs,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "policy_deployed": row.policy_deployed,
        "blind": row.blind,
    }


def _event_dict(event: Any, revoked_by: int | None) -> dict[str, Any]:
    return {
        "id": event.id,
        "action": event.action,
        "run_id": event.run_id,
        "chosen": event.chosen_source_file,
        "pick": event.pick_source_file,
        "blind": event.blind,
        "context": event.context,
        "shown": len(event.exposed or []),
        "revokes_event_id": event.revokes_event_id,
        "revoked_by": revoked_by,
        "created_at": event.created_at.isoformat(),
    }


async def _review_async(args: argparse.Namespace) -> int:
    import uuid

    from marquee.artwork import runs
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.db.models import Movie
    from marquee.jobs import review
    from marquee.taste import agreement, feedback

    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            if args.review_command == "list":
                pending = await agreement.pending_reviews(session)
                if args.json:
                    print(json.dumps([_pending_dict(row) for row in pending], indent=2))
                    return 0
                print(f"{'run':>6}  {'movie':>6}  {'ranked':>6}  {'blind':<7} title")
                for row in pending:
                    year = f" ({row.year})" if row.year else ""
                    blind = {True: "yes", False: "no", None: "unknown"}[row.blind]
                    policy = "  [deployed by the policy]" if row.policy_deployed else ""
                    print(
                        f"{row.run_id:>6}  {row.movie_id:>6}  {row.ranked or 0:>6}  {blind:<7} "
                        f"{row.title}{year}{policy}"
                    )
                print(f"{len(pending)} run(s) wait for a review")
                return 0
            if args.review_command == "show":
                run = await runs.get_run(session, args.run_id)
                if run is None:
                    raise _CommandError(f"no run {args.run_id}")
                candidates = await runs.candidates_of(session, run.id)
                events = await feedback.events_of_run(session, run.id)
                revoked = await feedback.revoked_ids(session)
                blind = await feedback.blind_for(session, run)
                latest = await feedback.latest_completed_run_id(session, run.movie_id)
                if args.json:
                    out = {
                        **_run_dict(run),
                        "blind": blind,
                        "latest": latest == run.id,
                        "candidates": [_candidate_dict(c) for c in candidates],
                        "events": [_event_dict(e, revoked.get(e.id)) for e in events],
                    }
                    print(json.dumps(out, indent=2))
                    return 0
                _print_run(run, [c for c in candidates if c.rank is not None or c.is_pick])
                state = {True: "yes", False: "no", None: "unknown (profile not registered)"}
                print(f"blind     {state[blind]}")
                if latest != run.id:
                    print(f"feedback  goes to the movie's latest completed run, {latest}")
                print(f"events    {len(events)}")
                for event in events:
                    by = revoked.get(event.id)
                    note = f" (revoked by {by})" if by else ""
                    what = event.chosen_source_file or ", ".join(event.context.get("hated", []))
                    print(f"  {event.id:>5}  {event.action:<8} {what or '-'}{note}")
                return 0
            title = ""
            if args.review_command == "revoke":
                result = await review.revoke(session, event_id=args.event_id)
            else:
                run = await runs.get_run(session, args.run_id)
                if run is None:
                    raise _CommandError(f"no run {args.run_id}")
                result = await review.submit(
                    session,
                    run_id=args.run_id,
                    action=REVIEW_ACTIONS[args.review_command],
                    idempotency_key=f"cli:{uuid.uuid4().hex}",
                    candidate_id=getattr(args, "candidate", None),
                    order=getattr(args, "order", None),
                    hated=getattr(args, "hate", None) or None,
                    deploy=not getattr(args, "no_deploy", True),
                )
            movie = await session.get(Movie, result.outcome.event.movie_id)
            title = movie.title if movie is not None else str(result.outcome.event.movie_id)
            await session.commit()
        _print_review_result(result, title)
        await _follow_review(sessions, result)
    except feedback.FeedbackError as exc:
        raise _CommandError(str(exc)) from exc
    finally:
        await engine.dispose()
    return 0


def _review(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_review_async(args))
    except _CommandError as exc:
        return _fail(f"review {args.review_command}", str(exc))
    except SQLAlchemyError as exc:
        return _fail(f"review {args.review_command}", f"{_database_target()}: {_error_line(exc)}")
    except KeyboardInterrupt:
        return _fail(f"review {args.review_command}", "stopped following; the jobs go on")


def _print_status(status: Any) -> None:
    def counts(by: dict[str, int]) -> str:
        return ", ".join(f"{n} {polarity}" for polarity, n in sorted(by.items(), reverse=True))

    states = "; ".join(f"{state}: {counts(by)}" for state, by in sorted(status.exemplars.items()))
    print(f"exemplars {states or 'none'}")
    profile = status.profile
    if profile is None:
        print("profile   none registered (`marquee taste import-seed`)")
    else:
        print(
            f"profile   {profile.id} ({profile.sha256[:12]}), {profile.source}, "
            f"{profile.positives} positives, {profile.negatives} negatives"
        )
    due = (
        "due: the exemplars changed since the profile was built"
        if status.rebuild_due
        else ("not due")
    )
    print(f"rebuild   {due}")
    a = status.agreement
    print(f"agreement blind runs: {a.blind.text()}")
    print(f"          not blind: {a.not_blind.reviewed} reviewed; unknown: {a.unknown.reviewed}")
    for key, tally in a.by_profile.items():
        print(f"          profile {key}: {tally.text()}")
    for key, tally in sorted(a.by_month.items()):
        print(f"          {key}: {tally.text()}")
    print(f"reviews   {status.pending_reviews} run(s) wait (`marquee review list`)")
    _print_residual(status.residual)


def _print_residual(state: dict[str, Any]) -> None:
    used = "in use" if state["in_use"] else "not in use"
    print(f"residual  {used}: {state['why']} (scorer: {state['scorer']})")
    print(
        f"          the events give {state['pairs']} pair(s) over {state['subjects']} movie(s); "
        f"it needs {state['min_pairs']} over {state['min_subjects']}"
    )
    missing = state["missing"]
    if missing["subjects"] or missing["pairs"]:
        print(
            f"          missing: {missing['subjects']} movie(s) and {missing['pairs']} pair(s) "
            "of feedback"
        )
    if (active := state.get("active")) is not None:
        print(
            f"active    training {active['id']} for profile {active['profile_id']}: held-out "
            f"accuracy {active['baseline_accuracy']:.3f} -> {active['candidate_accuracy']:.3f}"
        )
        for name, weight in sorted(
            (active.get("weights") or {}).items(), key=lambda kv: -abs(kv[1])
        )[:6]:
            print(f"          {name:<24} {weight:+.4f}")
    if (last := state.get("last_training")) is not None:
        reason = f" ({last['reason']})" if last["reason"] else ""
        print(
            f"last      training {last['id']} {_when_text(last['at'])}: {last['outcome']}{reason}; "
            f"{last['subjects']} movie(s), {last['pairs']} pair(s)"
        )


def _when_text(value: str) -> str:
    return value.replace("T", " ")[:19]


async def _taste_status_async(args: argparse.Namespace) -> int:
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.taste import agreement

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            status = await agreement.status(session)
            await session.commit()
    finally:
        await engine.dispose()
    if args.json:
        print(json.dumps(status.to_dict(), indent=2))
    else:
        _print_status(status)
    return 0


def _taste_status(args: argparse.Namespace) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(_taste_status_async(args))
    except SQLAlchemyError as exc:
        return _fail("taste status", f"{_database_target()}: {_error_line(exc)}")


def _tally_lines(name: str, tally: dict[str, Any]) -> list[str]:
    n = tally["evaluated"]
    if not n:
        return [f"{name:<9} none evaluated"]
    ranked = tally["ranked"] or 1

    def share(k: int, of: int) -> str:
        return f"{k} ({100 * k / of:.0f}%)" if of else str(k)

    lines = [
        f"{name:<9} {n} evaluated: {tally['ranked']} ranked, {tally['gated']} gated, "
        f"{tally['not_offered']} not offered, {tally['failed']} failed",
        f"{'':<9} of the ranked: pick is the poster {share(tally['exact'], ranked)}, the same "
        f"design {share(tally['same_design'], ranked)}; in the first 3 designs "
        f"{share(tally['top3'], ranked)}, first 5 {share(tally['top5'], ranked)}",
        f"{'':<9} median design {tally['median_card']}, mean reciprocal design "
        f"{tally['mean_reciprocal_card']}",
    ]
    for reason, count in tally["gated_by"].items():
        lines.append(f"{'':<9} gated by {reason}: {count}")
    return lines


def _result_line(row: Any, title: str, year: int | None) -> str:
    name = f"{title} ({year})" if year else title
    if row.outcome == "ranked":
        pick = "the pick" if row.pick_is_match else "same design" if row.same_design else ""
        what = f"rank {row.rank} of {row.ranked_count}, design {row.card} of {row.cards} {pick}"
    elif row.outcome == "gated":
        what = f"removed at {row.stage}: {row.reason}"
    elif row.outcome == "not_offered":
        best = f"{row.best_cosine:.3f}" if row.best_cosine is not None else "none"
        what = f"not among the candidates (closest {best})"
    else:
        what = f"failed: {row.reason}"
    cosine = f" cos {row.match_cosine:.3f}" if row.match_cosine is not None else ""
    return f"{row.movie_id:>6}  {row.exemplar_source or '?':<8} {row.outcome:<11} {what}{cosine}  {name}"


async def _evaluation_async(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from marquee.db.engine import create_engine, create_session_factory
    from marquee.db.models import Evaluation
    from marquee.jobs import queries
    from marquee.jobs.handlers import poster_run
    from marquee.taste import evaluation

    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            if args.taste_command == "evaluate":
                worker = await queries.worker_status(session)
                try:
                    row, parent, children = await poster_run.enqueue_evaluation(
                        session, args.movies, limit=args.limit
                    )
                except poster_run.EvaluationMoviesError as exc:
                    raise _CommandError(f"{exc} (ids {list(exc.movie_ids[:50])})") from exc
                except (
                    poster_run.EvaluationRefusedError,
                    poster_run.NoTasteProfileError,
                ) as exc:
                    raise _CommandError(str(exc)) from exc
                print(
                    f"evaluation {row.id}: {len(children)} masked run(s) queued for "
                    f"{row.movies} movie(s) (batch {parent.id}, scorer {row.scorer})"
                )
                if not worker.running:
                    print("no worker is running; the runs wait for `marquee worker`")
                if not args.wait:
                    return 0
                await _follow(sessions, parent.id, quiet=True)
                evaluation_id = row.id
            else:
                evaluation_id = args.id or await session.scalar(
                    select(Evaluation.id).order_by(Evaluation.id.desc()).limit(1)
                )
                if evaluation_id is None:
                    raise _CommandError("no evaluation yet (`marquee taste evaluate`)")
        async with sessions() as session:
            row = await session.get(Evaluation, evaluation_id)
            if row is None:
                raise _CommandError(f"no evaluation {evaluation_id}")
            view = await evaluation.view(session, row)
            results = []
            if getattr(args, "results", False):
                _, results = await evaluation.results_page(
                    session, row.id, page=1, page_size=10_000
                )
            await session.commit()
    finally:
        await engine.dispose()
    if getattr(args, "json", False):
        out = {
            "id": row.id,
            "state": view.state,
            "movies": row.movies,
            "queued": row.queued,
            "results": view.results,
            "not_run": view.not_run,
            "scorer": row.scorer,
            "profile_sha256": row.profile_sha256,
            "summary": view.summary,
        }
        if results:
            out["rows"] = [
                {
                    "movie_id": r.result.movie_id,
                    "title": r.title,
                    **evaluation.result_line(r.result),
                }
                for r in results
            ]
        print(json.dumps(out, indent=2))
        return 0
    print(
        f"evaluation {row.id}: {view.state}; {view.results} of {row.queued} movie(s) have a "
        f"result{f', {view.not_run} not run' if view.not_run else ''}; profile "
        f"{row.profile_sha256[:12]}, scorer {row.scorer}"
    )
    for name in ("seed", "feedback", "all"):
        for line in _tally_lines(name, view.summary[name]):
            print(line)
    for r in results:
        print(_result_line(r.result, r.title, r.year))
    return 0


async def _residual_async(args: argparse.Namespace) -> int:
    from marquee.db.engine import create_engine, create_session_factory
    from marquee.taste import residuals

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            if args.residual_command == "train":
                try:
                    trained = await residuals.train(session)
                except residuals.ResidualError as exc:
                    raise _CommandError(str(exc)) from exc
                print(f"residual  {_training_text(trained.to_dict())}")
            state = await residuals.state(session)
            await session.commit()
    finally:
        await engine.dispose()
    if getattr(args, "json", False):
        print(json.dumps(state, indent=2))
    else:
        _print_residual(state)
    return 0


def _taste_async_command(name: str, coroutine: Any) -> int:
    from sqlalchemy.exc import SQLAlchemyError

    _quiet_logging()
    try:
        return asyncio.run(coroutine)
    except _CommandError as exc:
        return _fail(name, str(exc))
    except SQLAlchemyError as exc:
        return _fail(name, f"{_database_target()}: {_error_line(exc)}")
    except KeyboardInterrupt:
        return _fail(name, "stopped following; the jobs go on")


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "doctor":
        from marquee import doctor

        # The checks load ONNX Runtime and PaddleOCR, which are chatty.
        _quiet_logging()
        return doctor.main(as_json=args.json, role=args.role)
    if args.command == "models" and args.models_command == "install":
        from marquee import model_fetch

        try:
            model_fetch.install(args.source)
        except (model_fetch.BuildError, ValueError, OSError) as exc:
            return _fail("models install", str(exc))
        return 0
    if args.command == "models" and args.models_command == "fetch":
        from marquee import model_fetch

        _quiet_logging()
        return model_fetch.fetch(force=args.force)
    if args.command == "taste" and args.taste_command == "seed":
        from marquee.logging import detail_of
        from marquee.taste import seed

        _quiet_logging()
        _show_trainer_lines()
        mode: seed.Mode = "rescan" if args.rescan else "reuse" if args.reuse else "first"
        if mode == "rescan" and (refusal := _rescan_refusal()) is not None:
            print(f"marquee taste seed: {refusal}", file=sys.stderr)
            return 1
        if (refusal := _exemplar_refusal()) is not None:
            print(f"marquee taste seed: {refusal}", file=sys.stderr)
            return 1
        if not args.dry_run and (refusal := _apply_engine_values()) is not None:
            print(f"marquee taste seed: {refusal}", file=sys.stderr)
            return 1
        try:
            return seed.run_seed(mode=mode, dry_run=args.dry_run)
        except seed.SeedError as exc:
            print(f"marquee taste seed: {detail_of(exc) or exc}", file=sys.stderr)
            return 1
    if args.command == "taste" and args.taste_command == "import-seed":
        return _import_seed()
    if args.command == "taste" and args.taste_command == "rebuild":
        return _taste_rebuild(args)
    if args.command == "taste" and args.taste_command == "status":
        return _taste_status(args)
    if args.command == "taste" and args.taste_command in ("evaluate", "evaluation"):
        return _taste_async_command(f"taste {args.taste_command}", _evaluation_async(args))
    if args.command == "taste" and args.taste_command == "residual":
        return _taste_async_command(
            f"taste residual {args.residual_command}", _residual_async(args)
        )
    if args.command == "retention":
        return _retention(args)
    if args.command == "review":
        return _review(args)
    if args.command == "run":
        return _run(args)
    if args.command == "db":
        return _db(args)
    if args.command == "sync":
        return _sync(args)
    if args.command == "api":
        return _api(args)
    if args.command == "account":
        return _account(args)
    if args.command == "api-key":
        return _api_key(args)
    if args.command == "api-schema":
        return _api_schema(args)
    if args.command == "worker":
        return _worker(args)
    if args.command == "jobs":
        return _jobs(args)
    if args.command in ("runs", "deploy", "deployments", "restore"):
        return _artwork(args)
    raise AssertionError(f"unhandled command {args.command!r}")


if __name__ == "__main__":
    raise SystemExit(main())
