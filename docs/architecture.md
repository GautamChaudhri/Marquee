# Architecture

How the Marquee package is laid out, what each part is for, which way imports may point, and
where the application keeps its runtime state.

## Packages

```
marquee/
  __init__.py      version
  cli.py           the `marquee` command; one entry point for everything an operator runs
  doctor.py        `marquee doctor`: read-only checks of the machine and its connections
  model_fetch.py   `marquee models fetch`: builds the model files and their checksum manifest
  cancellation.py  cooperative cancellation protocol shared by long-running work
  host_metrics.py  CPU, memory, disk, and NVIDIA GPU readings (NVML, optional)
  logging.py       text and JSON log formatting
  config/          the two settings classes; the only code that reads the environment
  db/              the SQLAlchemy async engine, the declarative Base, the ORM models (movies,
                   artwork, jobs, poster_runs, run_candidates, deployments,
                   preference_events, exemplars, taste_profiles, residual_trainings,
                   evaluations, evaluation_results, connections, app_settings,
                   text_profiles, movie_text_settings, notification_targets, notifications, notification_watch, health_checks),
                   the Alembic migrations, and migrate.py, which applies them
  fs/              filesystem safety: confined roots, symlink rejection, download validation,
                   paths.py, the only place a path from Radarr becomes a local path, and
                   secrets.py, the key file and cipher for stored connection secrets
  integrations/    thin HTTP clients: arr/ (Radarr), tmdb/
  ml/              model wrappers (CLIP, aesthetic head, faces, people, DINOv2, zero-shot axes),
                   backends/ (one module per processor) and the hardware resolver, the
                   taste store, calibration,
                   the residual learner, geometry types, the model checksum manifest
  pipeline/        the selection engine: gate and rank stages, OCR text gate, feature assembly,
                   normalisation, scoring, design stacking, run output, text profiles,
                   resort.py, which sorts a run again from its record, single_run.py,
                   which runs one subject and leaves a complete run folder, and unranked.py,
                   which only fetches a subject's posters and groups them by design
  library/         the movie library: a read-only scan of the movie folders (folders.py, used
                   by the seed), the Radarr sync (sync.py), the read queries over the
                   library (queries.py), connections to Radarr and TMDB (connections.py),
                   page-editable settings (app_settings.py, engine_settings.py,
                   notification_settings.py), and notification outbox/watchers (notifications.py)
  artwork/         what Marquee chooses and writes: the run record (runs.py), poster backups
                   (backup.py), the one path that writes a poster into a movie folder,
                   for a deploy, a restore, and a recovery (deploy.py), automatic restoration
                   and backfill of deployed posters (recovery.py), large copies for review
                   (large.py), re-sorting a run awaiting review (resort.py), structured
                   rejection/ranking evidence (evidence.py), and the
                   small copies of library posters, backups, and exemplar images the web app
                   shows (thumbnails.py)
  taste/           building the taste profile (trainer.py),
                   the first profile seeded from the library's posters and its import as
                   records (seed.py), exemplar records and their kept images (exemplars.py),
                   feedback (feedback.py), the profile registry and how a rebuild is published
                   (rebuild.py), agreement and the review list (agreement.py), the mask: a
                   profile without one movie's exemplars (blind.py), blind evaluation
                   (evaluation.py), weight estimation over archived evaluations (estimate.py),
                   the residual's training and state (residuals.py), jump start's state and
                   its choice of movies (jump_start.py), and
                   the taste map: its layout (map.py: UMAP, or PCA for a small profile, with
                   scikit-learn's Ward groups; no database, no settings), its file and the
                   build its own process runs (map_file.py), and what the map page reads
                   (map_view.py)
  maintenance/     keeping an installation in order: database dumps, their keep counts, and
                   the restore (dumps.py), retention, deleting by written rules what has
                   gone stale (retention.py), storage measurements and thumbnail clearing
                   (storage.py), and CUDA health checks shared by doctor and worker (health.py)
  jobs/            the job queue on PostgreSQL: kinds and class limits (registry.py), every
                   state change (queue.py), batches, schedules, the read queries, the worker,
                   the GPU child process (gpu_child.py), review.py (feedback with the deploy and
                   the rebuild it calls for, in one commit), jump_start.py (starting and
                   stopping it, and keeping its runs queued), and handlers/, adapters from a job
                   to the domain code that does the work (the sync, the run, deploy and
                   restore, the taste rebuild, the taste map, the database dump, retention,
                   health check)
  api/             the HTTP API: the app factory, the server, and the OpenAPI document the
                   web app's types come from (app.py), API-key auth (auth.py),
                   routes/ (health, health_check, library, jobs, runs, deployments, jump_start, taste,
                   taste_map, connections, settings, engine, notifications, system),
                   schemas/ (response models), the system summary (system.py), health check
                   coordination (health_check.py), file responses (files.py), and the limiter
                   for wrong keys (rate_limit.py)
```

## Layering

Imports only point downward. `uv run lint-imports` enforces this with the contracts in
`pyproject.toml`.

```
7  api, cli, doctor, model_fetch
6  jobs
5  maintenance
4  taste  ->  artwork  ->  library     (within the layer, only in this direction)
3  pipeline
2  ml
1  fs, integrations, db
0  config, logging, cancellation, host_metrics
```

Three more contracts:

- `marquee.ml` and `marquee.pipeline` never import `marquee.db` or a database library
  (`sqlalchemy`, `alembic`, `asyncpg`, `psycopg`). The engine takes data in and hands results
  out; it does not know a database exists. A pipeline run identifies its subject with
  `pipeline.types.SubjectRef` (id, title, TMDB id), not an ORM row. The layers contract alone
  would not catch an import of `marquee.db`, because `db` sits below `ml`.
- Only `marquee.config` imports `pydantic_settings` or `dotenv`, and only it reads settings
  from the environment. Other modules import `settings` or `pipeline_settings` from
  `marquee.config`.
- Only `marquee.api` imports a web framework (`fastapi`, `starlette`). The command line
  starts the API through `marquee.api`.

## Settings

There are exactly two settings classes, and both read the same dotenv file (`.env` at the
repository root; `.env.example` lists every setting):

- `Settings` (`marquee/config/app.py`): environment name, debug and log level, the data
  directory, PostgreSQL connection parts, the library folders when the environment sets them
  (`MOVIE_ROOTS` with `RADARR_MOVIE_ROOTS`; see [Path mapping](#path-mapping)), the starting
  values of the Radarr and TMDB details (see [Connections](#connections)), the API key's
  starting value (see [The HTTP API](#the-http-api)), the API's host and port, and the worker's
  knobs (`SYNC_INTERVAL_MINUTES`, `GPU_IDLE_SECONDS`, `GPU_CHILD_MAX_RSS_MB`,
  `POSTER_RECOVERY_INTERVAL_HOURS`, `DB_BACKUP_INTERVAL_HOURS`, `DB_BACKUP_KEEP`,
  `RETENTION_INTERVAL_HOURS`, `RETENTION_DAYS`), each only a starting value, as are `LOG_LEVEL`
  and `DEBUG` (see [Settings the page edits](#settings-the-page-edits)). Secrets are pydantic
  `SecretStr` values and never print; `secret_values()` lists them so error text can be
  scrubbed, together with every connection secret the process has read from the database or been
  sent (`remember_secret()`). It derives every runtime path and both database URLs:
  `database_url` (`postgresql+psycopg://`, used by SQLAlchemy's async engine and by Alembic) and
  `database_url_sync` (a plain libpq URL, for `psycopg.connect`). psycopg 3 is the only database
  driver. A database URL holds the password, so neither is ever logged or printed.
  `libpq_environment()` gives the same connection as libpq's variables (`PGHOST`, `PGPASSWORD`,
  ...) for a child process such as `pg_dump`: a password in a process's arguments is visible to
  every user of the machine, in its environment it is not.
- `PipelineSettings` (`marquee/config/pipeline.py`): every engine threshold, weight, and
  switch. Model and artifact paths default to locations under the data directory.

`Settings` also holds `MARQUEE_ROLE` (`all`, `api`, or `worker`: which of the container's
services the process is, read by the doctor) and the two variables the CUDA driver reads,
`CUDA_CACHE_PATH` and `CUDA_CACHE_MAXSIZE`, which Marquee only reports on. `production` is true
when `MARQUEE_ENVIRONMENT` is `production`: it makes the doctor fail where development only
warns, and the System tab shows it. It does not decide whether the API serves `/docs`;
developer mode does (see [The HTTP API](#the-http-api)).

Logging (`marquee/logging.py`) writes UTC times everywhere, and the text format ends its time
with `Z`; setting it up also makes other formatters in the process (the pipeline's run log)
write UTC. `httpx` and `httpcore` log warnings only, so a request line never puts Radarr's
address or a TMDB URL in a log.

The environment variable `MARQUEE_ENV_FILE` selects a different dotenv file, or none when set
to an empty string. The test suite uses it so that no test reads a real `.env`, and the
container image uses it so that every setting comes from the environment.

## Commands

Everything an operator runs goes through the `marquee` command:

| Command | Does |
|---|---|
| `marquee doctor [--role all\|api\|worker] [--json]` | Read-only checks of the machine, the backups directory, the models, the manifest, the taste profile (and, once one is registered, whether the file is that build), the CUDA kernel cache's size against the driver's limit, and every connection. The role (default `MARQUEE_ROLE`, which the container sets: `worker` for a command run there) decides what is checked: `api` leaves out the engine's checks (ONNX Runtime, GPU, OCR, and the processor's own, such as the kernel cache) and accepts a read-only library; `worker` needs to write the library. With `MARQUEE_ENVIRONMENT=production` a chosen GPU that cannot be used (see [Processors](#processors); the CPU passes), a library the worker cannot write, and (for the worker) missing or old backup tools fail instead of warning. Two lines report on backups: the client tools (`pg_dump`, `pg_restore`, `psql`, the server's major version or newer) and the newest dump's age against `DB_BACKUP_INTERVAL_HOURS` (a warning past two intervals, or with the schedule off). Whether the library is writable is read from the mount table (`/proc/self/mountinfo`: the options of the deepest mount holding the folder) and the folder's permission bits (`access(2)`), never by writing |
| `marquee models fetch [--force ITEM]` | Builds every model that is missing (CLIP, DINOv2, zero-shot axes, YOLO person, OCR weights) and downloads the LAION aesthetic head and the SCRFD face detector. Every input is pinned in `marquee/model_fetch.py`: each downloaded file is checked against its SHA-256 before anything uses it (the CLIP files at a fixed Hugging Face revision, the DINOv2 code at a fixed commit and its weights, the YOLO weights, the aesthetic head, the face detector, and the three OCR folders by a digest over their files); the exported models are pinned through those inputs. Checks each build before putting it in place, and writes `data/models/manifest.json`, which records what each machine built. The models' licences are in [third-party.md](third-party.md). CLIP, DINOv2, the zero-shot axes, and the aesthetic head's conversion need the `export` dependency group; the YOLO exporter runs in its own isolated `uv` tool environment |
| `marquee models install SOURCE` | Copies every model file under a folder laid out as the data folder that the data folder lacks, and adds what it copied to the manifest. A file that is present is never replaced. The container runs it at every start with the files its image holds (see [Container image](#container-image)) |
| `marquee taste seed [--dry-run] [--rescan \| --reuse]` | The setup pages do the same, with `taste import-seed` after it, as the `taste_seed` job. Needs a finished sync: builds the first taste profile from the library poster the sync recorded for each present movie with a file, read at the folder Radarr reports, staged as lossless 500 px wide copies. Refuses to scan again unless given `--rescan`; `--reuse` rebuilds from the staged copies. `--rescan` is refused once Marquee has written a poster, and every form is refused once exemplar records exist |
| `marquee taste import-seed` | Makes each staged seed poster an exemplar record (matched to its movie by Radarr id; a format-1 record by IMDb id, then by its folder) and registers the profile file as it is; writes nothing and exits 1 if anything does not match; a second run changes nothing |
| `marquee taste rebuild [--force] [--no-wait]` | Queues a `taste_rebuild` of the active exemplars and follows it |
| `marquee taste status [--json]` | Exemplars by state and polarity, the active profile and whether a rebuild is due, agreement, and the residual's state: whether runs use it and why, its evidence against its thresholds, the active artifact, and the last training |
| `marquee taste evaluate [--movie ID ...] [--limit N] [--wait]` | Queues a blind evaluation (see [Blind evaluation](#blind-evaluation)); refused while one runs or when a rebuild is due |
| `marquee taste evaluation [ID] [--results] [--json]` | An evaluation's summary (the newest by default), seeds apart from feedback; `--results` adds one line per movie |
| `marquee taste residual status [--json]` / `marquee taste residual train` | The residual's state; one training now, recorded whatever comes of it |
| `marquee review list [--json]` / `marquee review show <run> [--json]` | Runs waiting for a review; one run with its ranked candidates' ids, whether it was blind, and its events |
| `marquee review approve <run>` / `pick <run> --candidate N` / `rank <run> --order IDS [--hate IDS]` / `reject <run> [--hate IDS]` | One act of feedback (see [Review and learning](#review-and-learning)); approve, pick, and rank also deploy unless given `--no-deploy`. Follows the jobs it queued when a worker runs |
| `marquee review revoke <event>` | Takes one act of feedback back |
| `marquee run "<title>" [--year Y] [--movie-id N] [--no-wait] [--json]` | Finds the movie in the database (exact title, case ignored), queues a `poster_run`, and follows it, printing the stages and the summary; with no worker running it queues nothing unless `--no-wait` |
| `marquee runs list [--movie-id N] [--state S] [--masked false\|true\|any] [--json]` / `marquee runs show <id> [--json]` | The newest 50 runs (masked runs only when asked); one run, its scorer, and its candidates |
| `marquee runs batch --scope never-run\|no-poster\|needs-poster\|all [--limit N]` | Queues a batch of runs, one line per job |
| `marquee deploy <run id> [--candidate N]` | Queues the owner's deploy of the run's pick, or of another candidate |
| `marquee deployments list [--movie-id N] [--json]` | The newest 50 deployments, with what a restore of each would put back |
| `marquee restore <deployment id>` | Queues a restore of any deployment of a movie: it puts back what was in the folder before it |
| `marquee deployments verify [--json]` | Read-only: for each movie's newest deployment, whether the file it wrote (by the name it recorded) still holds what it recorded, was replaced since, is gone, or cannot be read; for every backup a deployment names, whether it exists with its recorded hash. Compares hashes, never times. Exits 1 when a backup is missing or damaged |
| `marquee deployments recover [--dry-run] [--json]` | Scans present movies with a file whose active poster is Marquee's: backfills missing deployed backups from intact files on disk, and restores missing deployed posters from their backups without overwriting existing files |
| `marquee db backup` | Dumps the database now, in this process (no worker or job), to `backups/db/manual-<UTC time>-<revision>.dump`; never deleted by Marquee |
| `marquee db backups [--json]` | Every dump in `backups/db/`, newest first |
| `marquee db restore <file> --yes` | Replaces the database's contents with a dump (see [Database dumps](#database-dumps)); in the container it stops the web app, the API, and the worker first and starts them again afterwards |
| `marquee retention [--dry-run] [--json]` | One retention pass now, or with `--dry-run` the list of what it would delete, per rule, with counts and bytes (see [Retention](#retention)) |
| `marquee db upgrade` | Applies every migration the database lacks |
| `marquee db status` | Shows the database's revision and the newest one; exits 1 when they differ |
| `marquee db revision -m "<text>"` | For developers: writes a new migration from the difference between the models and a database at the newest revision |
| `marquee sync [--dry-run] [--json]` | Checks that Radarr's root folders map to folders here, copies Radarr's movie list into the database, records each folder's poster, and fetches TMDB details once per movie; exits 1 when a movie failed or the path check failed |
| `marquee api [--host] [--port]` | Serves the HTTP API under uvicorn, on `API_HOST` and `API_PORT` by default |
| `marquee account create --username NAME` | Makes the administrator account on a machine with no browser at hand; the password is read from standard input (one line) or a prompt, never from an argument. Refused once an account exists |
| `marquee account reset-password` | Sets a new password without the old one (a lost password) and signs every browser out |
| `marquee account show` | The username, when the password last changed, and whether first-run setup is finished |
| `marquee api-key show` / `marquee api-key regenerate` | Prints the API key that scripts send; makes a new one and signs every browser out |
| `marquee api-schema [--check] [--output PATH]` | Writes the API's OpenAPI document to `frontend/openapi.json`, which the web app's types are generated from; it needs no database and does not depend on `MARQUEE_ENVIRONMENT`. `--check` writes nothing and exits 1 when the file is missing or stale; the backend CI job runs it |
| `marquee worker [--drain \| --health]` | Runs the job queue until SIGTERM or Ctrl-C, which stop it gracefully. Only one runs at a time; a second exits with "a worker is already running". `--drain` exits once nothing is running and nothing queued can start (a job that finishes while the worker looks keeps it going), and queues no scheduled work. `--health` runs nothing: it exits 0 when a worker holds the queue's lock and the database answers, 1 otherwise (the worker's part of the container's health check) |
| `marquee jobs list [--state] [--kind] [--json]` | The newest 50 jobs |
| `marquee jobs show <id>` | One job and its events |
| `marquee jobs enqueue <kind> [--payload JSON] [--priority N]` | Queues a job of a registered kind; a kind that allows one active job returns the one already queued or running |
| `marquee jobs cancel <id>` / `marquee jobs retry <id>` | Cancels a queued job, or asks a running one to stop; queues a failed or cancelled job again |

## Database

PostgreSQL, reached through SQLAlchemy 2's async engine on psycopg 3 (`marquee/db/engine.py`
builds it; nothing connects at import time). Constraints and indexes are named by a naming
convention on `Base.metadata` (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`), and every table carries
`created_at` and `updated_at`, both timezone-aware.

**Migrations live inside the package**, in `marquee/db/migrations/` (the environment script,
the revision template, and `versions/`), because the container image installs the package
without its source tree. There is no `alembic.ini`: `marquee/db/migrate.py` builds the
Alembic configuration in code and hands the environment script an open connection, so no
database URL passes through Alembic's configuration. There is one baseline migration
(`0001`); every later schema change is a new numbered migration (`0002` adds the job tables,
`0003` the run and deployment tables, `0004` the taste tables, `0005` the event that ended
an exemplar and `updated_at` on exemplars and taste profiles, `0006` masked runs, the
residual trainings, and blind evaluations, `0007` the `maintenance` job class, `0008` the
`removed` exemplar state and `remove` feedback action, `0009` `connections`, `0010`
`app_settings`, `0011` `evaluations.engine`, `0012` `notification_targets`, `notifications`,
and `notification_watch`, `0013` `health_checks`, `0014` narrowing `notification_targets` to
`webhook`), and a merged migration is never edited.

The library schema is movies only (the job tables are described under [Jobs](#jobs)):

| Table | Holds |
|---|---|
| `movies` | Every movie Radarr lists, with or without a file (`has_file`): Radarr's id (unique), the TMDB and IMDb ids (`tmdb_id` is indexed but not unique), title, sort title, year, genres, Radarr's folder path, the movie file's relative path, size, and Radarr id, the TMDB details the text gate uses (director, production companies, tagline, and `tmdb_titles`: the original title, the countries of origin, and every alternative title as TMDB gives them; null until a sync has asked), and presence: a movie Radarr stops listing is kept, with `is_present` false and `retired_at` set |
| `artwork` | One row per movie per artwork kind, for the file in the movie folder: the file's name (never a path), its SHA-256, size, and modification time when it was hashed, its origin, and when it was first and last seen. The origin is `library` (found there by a sync: the owner's) or `marquee` (written by a deploy). `subject_kind` and `artwork_kind` accept one value today (`movie`, `poster`); every value set is a check constraint, and adding a value is a migration. Rows go with their movie (`ON DELETE CASCADE`) |
| `poster_runs` | One row per pipeline run of one movie: the movie (no cascade: movies are retired, never deleted), the job that ran it (unique, so a job has one run; set null if the job is deleted), the state (`running`, `completed`, `failed`, `cancelled`), the run folder's name inside the runs directory (never a path), the engine's run id and status, the scorer that ranked it and, when that was the residual, which training's artifact (`residual_id`), the model, the taste profile's SHA-256 when it started, the counts and stage timings (JSONB), each poster source's part in it (`providers`: asked or skipped and why, found, downloaded, errors), how many candidates and how many ranked, a one-line error, when it started and finished, `run_type` (`ranked` or `unranked`, see [Unranked runs](#unranked-runs); migration `0024`), and `masked`: a blind evaluation's run, never part of the product loop and always ranked. Migration `0019` adds `text_policy` (the policy the run is sorted with: the profile's key, name, and rules and the additional text; null for a run made before) and `resorted_at` (the last re-sort) |
| `run_candidates` | One row per candidate a run considered (unique per run and file name: TMDB's own, `fanart-<id>.jpg`, or `mediux-<uuid>.jpg`), with its source (`provider`: `tmdb`, `fanart`, `mediux`; migration `0018`), the source's id for the image (`provider_ref`), and what the source said about it (`provider_meta`: size, language, likes, and for Mediux the creator, set, and edition): the SHA-256 of the 500 px file it downloaded (null when it never downloaded it), the stage it reached, its gate decision and rejection reason, its rank, final score, and design stack, and whether it is the pick (a partial unique index allows one per run). A poster an unranked run shows has its design's number and its place in it there, and no rank, score, or gate decision. Feature values stay in the archive. Rows go with their run |
| `deployments` | Append-only (`created_at`, no `updated_at`): every write to a movie folder, a `deploy` or a `restore`, who asked (`owner` or `policy`), the run, candidate, and file it came from with its source (`provider`, `provider_ref`, `provider_meta`, kept after the run is gone; null for a restore), the run's type (`run_type`, kept the same way; null for a restore, a recovery, and a deploy whose run was gone before migration `0024`), the job (unique: a job writes at most one row), the file's name, the new file's SHA-256 and size (null when the write removed the poster), the previous poster's SHA-256 and origin (null when there was none), its backup's name relative to the backups directory, and for a restore the row it undoes |
| `preference_events` | Append-only (`created_at` only; no code updates or deletes a row): one act of feedback (`approval`, `override`, `rank`, `reject`, `revoke`, `remove`, and for an unranked run `select` and `dismiss`) on a movie's run (set null if the run is deleted). It keeps its own copy of what was shown, because candidate rows go with their run: `exposed`, one object per shown candidate (TMDB's file name as `candidate_id`, its SHA-256, `baseline_rank`, `baseline_score`, `stack`, and `normalized_features` from the archive), at most 100; `context` (`order`, `hated`, `selected_candidate`, as file names); the chosen and the picked file, the chosen file's hash, the run's profile hash and scorer, and `blind` (null: unknown). A `revoke` names the event it revokes (unique). `idempotency_key` is unique, 1 to 160 characters |
| `exemplars` | A poster the taste profile is built from: the movie, `positive` or `negative`, a weight in (0, 1], the source (`seed`, or `feedback` with its event and file, and that file's poster source in `provider` and `provider_ref`), the state (`active`, `superseded`, `revoked`, `removed`, when it ended, and the act of feedback that ended it, `ended_by_event_id`: null while active, and for rows ended before `0005`), the kept image's SHA-256 and name in `data/ml/exemplars/`, the name the trainer sees (`staged_name`, positives only), and the exemplar it replaced. Partial unique indexes allow one active positive per movie and one active row per movie, polarity, and image |
| `residual_trainings` | Every training of the residual, whatever came of it: the rebuild job (or null from the command), the profile it was trained for (id and SHA-256), the engine's outcome (`activate`, `no_change`) or `failed`, the reason, movies, pairs, events, the evidence digest, and the engine's report (JSONB). A row that activated keeps its artifact's SHA-256 and name (`<sha256>.npz` in `data/ml/residuals/`); a partial unique index allows one active row, and `deactivated_at` says when it stopped |
| `evaluations` | One blind evaluation: its batch's parent job (unique), the active profile and residual artifact when it was queued, the scorer the runs were expected to use, the engine settings snapshot (`engine`, migration `0011`), and how many movies it asked for and queued. Its state is its batch's |
| `evaluation_results` | One row per evaluation and movie (unique): the exemplar and its source (`seed` or `feedback`), the masked run (set null when a newer one replaces it; the numbers stay), the outcome (`ranked`, `gated`, `not_offered`, `failed`), how the match was found (`file` or `cosine`), its file, hash, and cosine, the closest candidate and its cosine, how many candidates had no cached embedding, rank of ranked count, card of cards, the pick's file, whether the pick is the match and whether it is the same design, and a gate's stage and reason |
| `taste_profiles` | Every profile built or registered: its SHA-256 (unique), the exemplar revision it was built from, `seed` or `rebuild`, its positive and negative counts, the movie ids of its positives (sorted; what makes a run blind), its copy's name in `data/ml/profiles/`, the job that built it, and whether it is the active one (a partial unique index allows one) |
| `connections` | Stored Radarr, TMDB, and fanart.tv connections (migration `0009`; fanart.tv from `0018`, with its optional personal key encrypted in `extra_secret`): encrypted secret, last-4 hint, last check status/detail, Radarr version and mapped root folders (see [Connections](#connections)) |
| `app_settings` | Page-editable settings key/JSON value store (migration `0010`): automation, backup/retention, `engine_*`, and notification event switches (see [Settings the page edits](#settings-the-page-edits)) |
| `text_profiles` | Text profiles (migration `0017`): an id, a `key` (`title_only`, `textless`, or `custom-<id>`), a name unique without regard to case, `builtin`, `rules` (each element the profile allows and its rule; one not named is not allowed), and `is_active`, true on exactly one row. The two built-ins are inserted by the migration, Title only active (see [Engine settings the page edits](#engine-settings-the-page-edits)) |
| `movie_text_settings` | A movie's own text settings (migration `0019`; see [A movie's text settings](#a-movies-text-settings)): the movie (primary key, cascade), the profile it overrides with (null: it follows the active profile; set null when that profile is deleted), `extra_allowed` (a JSON array of at most 10 phrases), and when it changed. A movie with neither has no row |
| `notification_targets`, `notifications`, `notification_watch` | Webhook destination, delivery outbox, and watcher state for connection/worker alerts (migrations `0012`, `0014`; see [Notifications](#notifications)) |
| `health_checks` | Saved browser health-check snapshots (newest 10 kept, migration `0013`; see [The health check](#the-health-check)) |

**The database never stores a local path.** The host and the container see the library at
different paths and share one database, so a movie row holds its folder as Radarr reports
it, and an artwork row holds a file name inside that folder.

## Path mapping

`marquee/fs/paths.py` is the only place a path from Radarr becomes a local path. It
translates by **the library folders**: pairs of a folder as Radarr sees it and the same
folder as this process sees it. One resolver, `marquee/library/library_folders.py`, says
which pairs apply:

1. `MOVIE_ROOTS` set in the environment: each folder in it pairs, by position, with the
   folder `RADARR_MOVIE_ROOTS` names for it (with `RADARR_MOVIE_ROOTS` unset, Radarr is
   taken to see the library where Marquee does). On top of these pairs come the mappings
   saved on the Settings page, in an `app_settings` row of their own
   (`library_folder_mappings`), read and written only while `MOVIE_ROOTS` is set. The
   environment stays the limit of where the library is: a mapping whose folder here is not a
   `MOVIE_ROOTS` folder or inside one (judged lexically, by whole components) is not used,
   and the card lists it under "Not used: outside MOVIE_ROOTS". The pairs that apply are the
   environment's, minus any whose Radarr folder a used mapping names too, plus the used
   mappings; since the most specific Radarr folder is tried first, a mapping for the same or
   a more specific Radarr folder wins. `library_folders.combine` does this, and the
   resolver and the doctor both use it.
2. Otherwise the pairs saved on the Settings page (Connections, Library folders), one
   `app_settings` row (`library_folders`). **These two rows are the one place the database
   stores a local path**; movie and artwork rows still hold Radarr's paths only. They are
   kept apart because a host process (with `MOVIE_ROOTS`) and a container (which
   blanks it) may share one database and see the library at different paths.
3. Otherwise none, and anything that needs a movie's folder stops with "Library folders are
   not set" (the sync, a run's deploy, a restore, poster recovery, verify, the seed); the
   health check and the Activity page's "Needs attention" say so.

`marquee.fs` cannot read the database, so a caller asks the resolver in its own session and
hands the resulting `PathMapper` down: to the translation and, through
`PathMapper.boundary_roots()`, to the filesystem boundary. Nothing keeps a mapper between
requests or jobs, so a save on the page applies to the next request and the next job.
The container blanks both variables, so it uses the page's folders;
a host process can still be given `MOVIE_ROOTS`.

The page's card (`GET /api/library-folders`) asks Radarr for its root folders and, for each,
says what this process finds at its local folder (found, not set, not found, not a folder,
unreadable) and how many of that root's movie folders are there, counted off the event loop
within five seconds. Under `MOVIE_ROOTS` each root also says where its folder comes from
(`origin`: the environment or the page) and what the environment's pairs alone give it
(`environment_local`), the answer lists `movie_roots`, and `unreported` holds only the
page's mappings. "Detect" (`POST /api/library-folders/detect`) proposes a folder for
each root without a working one, from up to 25 of its movie folders: the same path first,
then a breadth-first walk of at most four levels from `/` (system folders, hidden folders,
and the data folder skipped; five seconds and 20,000 folders at most), or under
`MOVIE_ROOTS` from each of its folders and only inside them; it saves nothing. The
folder picker lists folders through `GET /api/filesystem` (folders only, never hidden ones,
never the data folder's `secrets`). A save (`PUT /api/library-folders`) is all or nothing and
refuses, naming the row, a Radarr side that is not absolute, has `..` or a null byte, or
appears twice, and a local side that is not absolute, does not exist, is not a folder, is
the filesystem root, or is inside or contains the data folder. Under `MOVIE_ROOTS` the
save holds the page's mappings: each local side must also be inside `MOVIE_ROOTS`, as
written and once resolved (a symbolic link cannot lead out), and a mapping that says what
the environment's pairs already say is dropped, not stored. A mapping's folder may sit
inside an environment pair's; the filesystem boundary takes the first root that holds a
path, and either keeps it confined. Whether the worker can write
in each local folder is judged by the worker's half of the health check (from the mount
table and the permission bits, without writing), and the card shows that answer.

Translation is lexical: it matches whole path components (`/movies2` is not under
`/movies`), uses the most specific root, and refuses a null byte, a `..` component, or a
result outside its root, rather than collapse or guess. Nothing opens, stats, or lists a
path from Radarr before it has been translated, and files are opened through
`fs/boundary.py`, which refuses symbolic links.

## Poster sources

A run's candidates come from TMDB (required) and, when switched on, from fanart.tv and
Mediux, mixed at the engine's fetch stage into one pool. From the SHA-256 dedup on the
engine does not know where a poster came from: the same gates, stacks, ranking, and pick.

- **One candidate type** (`marquee/integrations/sources/candidate.py`): what the engine
  reads (`width`, `height`, `aspect_ratio`, `language`, `vote_average`, `vote_count`) plus
  `provider`, `provider_ref`, and `provider_meta`. A poster from fanart.tv or Mediux has no
  votes, so `provenance` gives it the prior a TMDB poster without votes gets; its language
  is `en` or none (fanart.tv `00`, Mediux `xx`), as TMDB's `en,null`.
- **One address function** (`sources/urls.py::source_url`): (provider, reference,
  metadata) to the `working`, `large`, or `original` file. Ids are stored, never addresses;
  fanart.tv's path is kept after checking it is on its asset host.
- **Clients**: `integrations/fanart/` (project key and optional personal key; a 404 is no
  posters), `integrations/mediux/` (the lookup by TMDB id, then the movie's assets once a
  run; `GET /config` says whether its `jpg` rendition is served, kept an hour per process).
  Both send Marquee's `User-Agent` and wait on a 429 as asked (`sources/http.py`).
- **The 500 px working copy.** Neither service sends 500 px, so the run fetches fanart.tv's
  original or Mediux's `jpg` rendition, keeps it in `data/cache/sources/<run id>/`, and
  writes a 500 px JPEG (Lanczos, quality 85, measured against TMDB's `w500`;
  `sources/renditions.py`). The same fetched bytes always give the same copy.
- **An optional source that fails** (off, no key, an error, a 429 that does not clear) is
  left out of that run; its report in `poster_runs.providers` and on the run page says why.
  TMDB failing fails the run.
- **Switches**: `provider_fanart_enabled` and `provider_mediux_enabled` (app settings, on by
  default), read by the worker for each run and handed to the GPU child through the pipe
  with fanart.tv's keys (`library/poster_sources.py`). A blind evaluation records them in
  `evaluations.engine["sources"]` and its runs use what it recorded.
- **Large copies** (`artwork/large.py`): fanart.tv's from the file the run fetched; Mediux's
  from the rendition for a poster at most 1000 px wide, else its original. The run's
  `cache/sources/` folder goes once the copies are made; retention's `leftovers` rule
  sweeps one left behind.
- **Deploy** fetches the candidate's original from its source and writes it untouched when it
  is a JPEG at most 1500 px wide; otherwise a JPEG scaled to 1500 px wide (quality 95). A
  folder that already holds exactly the fetched original is left alone.
- **Checks**: fanart.tv joins the 15-minute connection check once it has a key; Mediux's
  check is its `GET /config`, kept in `notification_watch`. Either failing while switched on
  is an Attention issue, never Offline.

## Connections

Radarr's address and API key and TMDB's read access token live in the database, in the
`connections` table (migration `0009`), and the Settings page edits them
(`marquee/library/connections.py`, routes in `marquee/api/routes/connections.py`).

- **How a secret is kept.** The key or token is stored encrypted with Fernet
  (`cryptography`), in `connections.secret`; the key that encrypts it is a file of its own,
  `<data>/secrets/connections.key` (folder mode 700, file mode 600), made the first time it
  is needed (written under a temporary name and hard-linked into place, so the API and the
  worker starting together share one key). A database dump alone therefore holds no usable
  secret; a dump restored without that file leaves each connection "Key unreadable. Enter the
  key again.", which a save with a new key fixes. Retention never lists `secrets/`. The last four
  characters are kept beside the secret (`secret_hint`) so the page can show them without
  decrypting.
- **Write-only.** A request may carry a key; no answer ever does, in any field. The API's
  answer to a body it cannot validate never repeats what was sent. A stored key is sent only
  to the scheme, host, and port it was saved for (`check_reuse`): a test or save with no key
  typed and an address at another origin is refused before any request, so a session cannot
  have the key sent to an address of its own. The page asks for the key again in that case.
- **The environment is a starting value.** `RADARR_URL`, `RADARR_API_KEY`, and
  `TMDB_READ_ACCESS_TOKEN` are read once: the first resolve of a kind with no row (the
  Settings page's list, a sync, a run, the doctor) copies them in under an advisory lock, and
  after that the environment is not read for that kind. The library folders are not a
  connection: see [Path mapping](#path-mapping).
- **One resolver.** Every reader goes through `resolve_radarr` or `resolve_tmdb_token`: the
  sync, the doctor, and a poster run. A run's token is read by the worker for each job and
  handed to the GPU child through the pipe only (never in a stored payload), and the engine
  takes it as a parameter, so a token saved on the page reaches the next run without a
  restart. Each secret read is remembered for scrubbing in that process.
- **Testing a connection** makes read-only requests and gives `connected`, `unreachable`,
  `key_refused`, or `error`: for Radarr its system status (5 s), then its root folders
  (30 s; Radarr measures each one), each checked against the path mapping as readable, not
  readable, or not mapped, by looking only; for TMDB one authenticated request. The address
  is fetched by the server, so only `http` and `https` addresses without a user or password
  are taken, and no redirect is followed. A save tests again on the server and refuses a
  failure (409). The last check is kept on the row, written by a test of the stored row and
  by every sync. The schema allows several rows of a kind; the code allows one
  (`MAX_PER_KIND`).
- **Radarr's certificate validation** (`connections.verify_tls`, migration `0022`): on unless
  the page turns it off, which only Radarr may (a check constraint), and only for an `https`
  address; an `http` address stores it on, as there is nothing to check. Off, Radarr's
  certificate is not checked (for a self-signed one), by every client that reaches Radarr: the
  sync, the folder report, the connection test, and the doctor. The card warns while it is
  off.

### The outbound proxy

Every outbound request but the model downloads can go through one HTTP or HTTPS proxy, saved
on the Settings page (General, Network) as seven `app_settings` keys (`proxy_enabled`,
`proxy_kind`, `proxy_host`, `proxy_port`, `proxy_username`, `proxy_ignored`,
`proxy_bypass_local`). Its password is kept apart, encrypted like a connection's secret, in
one row bound to the proxy's address (`marquee/library/proxy_settings.py`): a save that moves
the proxy to another scheme, host, or port without a new password, or its removal, is
refused, so a stored password is never sent to an address it was not entered for, and no
answer carries it (only whether one is set and its last four characters).

`marquee/integrations/http_proxy.py` turns the settings into an `httpx` transport that routes
each request: through the proxy, or direct when its host is in the ignored addresses or, with
the bypass on, is local by address (loopback, private, link-local, `100.64.0.0/10`) or by name
(`localhost`, no dot, or a local suffix such as `.lan`). Names are not resolved: the proxy
does that. An `https` target goes through a `CONNECT` tunnel, so TLS runs end to end and the
target's certificate is checked as it is without a proxy; an `https` proxy's own certificate
is checked too. The download guard's promises hold through it: no redirect is followed, every
poster address is built from a fixed host, and every image is checked for its type and size
before a byte is kept. Every caller resolves the settings in its own session and hands the
transport to its client: TMDB, fanart.tv, and Mediux (in the GPU child, through the job's
payload), the deploy's and large copies' downloads, Radarr, the notification webhook and
Mediux's check, and the doctor. With the proxy off the transport is `None` and every client
builds its own as before, so the environment's `HTTPS_PROXY` still applies then; with it on,
the environment's proxy is not read. `marquee models fetch` reads only the environment's.
`POST /api/settings/proxy/test` asks TMDB through the proxy in the form (with the stored
password only when the form's address is the one it was entered for) and saves nothing.

## Settings the page edits

Nine settings can be changed on the Settings page and take effect without a restart: the
deploy policy (`DEPLOY_POLICY`), new-movie runs (`RUN_NEW_MOVIES`), the poster file name
(no environment variable; see [The poster file name](#the-poster-file-name)), the four schedule
intervals (`SYNC_INTERVAL_MINUTES`, `POSTER_RECOVERY_INTERVAL_HOURS`,
`DB_BACKUP_INTERVAL_HOURS`, `RETENTION_INTERVAL_HOURS`), the scheduled dumps kept
(`DB_BACKUP_KEEP`), and the retention days (`RETENTION_DAYS`). A value the page saved lives in the `app_settings` table (migration
`0010`: `key`, `value` as JSON, `updated_at`) and wins; with none saved, the environment's
value or the code's default applies, so the `.env` lines are starting values. Unlike
connections nothing is imported: the table holds only what the page saved.

- **One resolver.** `marquee/library/app_settings.py` (beside `connections.py`, at the
  library layer, so `maintenance/retention.py` can reach it) reads one value, reads all
  eight, and saves a partial set. Its `SPECS` is the one place the bounds live (`off`,
  `missing`, `all`; a boolean; sync 0 to 10080 minutes; backup and retention 0 to 720 hours;
  1 to 365 dumps; 1 to 3650 days), and the API's request schema is built from them. A save is
  all or nothing: an unknown key or a bad value raises before anything is written. A stored
  value this code would refuse is ignored with a warning, so its setting falls back.
- **No cache.** Every reader asks when it needs the value: `run_due` on every check, the
  policy deploy when it is queued and again when it writes, the sync job after a sync, the
  backup job before it prunes, retention on every pass, `GET /api/system`, the doctor's
  dump line, and `marquee retention`'s header. A test holds that nothing outside the resolver
  and `marquee/config/` reads these names from `settings`.
- **Schedules.** A save that turns a schedule on from off (0 to an interval) sets its next
  due time to now plus that interval, in the same transaction, so switching retention back on
  never deletes at once; a schedule never seen gets its row then. While a schedule is off its
  row keeps its old due time and the API reports no next time. "Run now"
  (`schedules.run_now`) queues the schedule's job under its dedupe key at once, whether or not
  the schedule is on, and does not move its due time.
- **Not editable.** GPU idle time and memory limit, the engine settings that are not on the
  Engine tab (next section), the other retention rules (constants), and
  restoring a dump (a command only).

### The poster file name

`poster_file_name` names a movie's poster: text with at most one token, `{filename}`, which
stands for the movie file's name without its extension as Radarr reports it
(`movies.file_relative_path`); Marquee adds `.jpg`, because a deploy writes JPEG only.
`{filename}` gives `Die Hard (1988) [Bluray-1080p].jpg`, `{filename}-poster` gives
`Die Hard (1988) [Bluray-1080p]-poster.jpg`, and `poster` gives `poster.jpg`.
`marquee/library/poster_name.py` is the one module that checks a pattern and builds the name
(pure functions; a test holds that nothing else builds it). A pattern is refused when it is
empty or longer than 100 characters, holds a character Windows refuses in a file name
(`/ \ : * ? " < > |`, the library is usually an SMB share) or a control character, holds a
brace that is not the token or the token twice, starts or ends with a dot or a space, or
already ends in an image extension. A name is refused at use when the pattern has the token
and the movie has no file, or the name is longer than 255 bytes: a deploy or restore then
fails with that reason and writes nothing, and the sync records no poster for the movie.

The setting has no environment variable. With nothing stored it is `poster`, the name every
installation used before it existed; migration `0016` stores `{filename}` when the `movies`
table is empty (a new installation) and `poster` when it is not. Changing it renames nothing
(see [Deferred](#deferred)): from then on the sync looks for, and a deploy writes, the new
name; a restore of a deployment that recorded another file name is refused with the reason;
`marquee deployments verify` checks each deployment against the name it recorded. The
Automation tab offers "Movie file name", "poster", and "Custom", shows an example built from a
real movie (`GET /api/settings/poster-name`), and asks before saving a changed name while
posters are recorded.

## Engine settings the page edits

The Settings page's Engine tab edits a chosen set of engine values: the learned correction
(`auto` is `SCORER=auto`, `off` is `SCORER=weighted`), the eleven non-zero ranking weights,
the minimum width
(`GATE_MIN_WIDTH`), the two aesthetic minimums (`GATE_MIN_AESTHETIC`,
`GATE_MIN_AESTHETIC_RESCUED`, the second not above the first), design grouping
(`STACK_SIM_THRESHOLD`), and the text reader's three rules (`OCR_SMALL_COPY_RETRY`,
`OCR_SECOND_READ_RULE`, `OCR_TITLE_PIECE_RULE`). They live in the same `app_settings` table
under `engine_*` keys, behind their own resolver, `marquee/library/engine_settings.py`, whose
`SPECS` hold the bounds. A saved value wins; with none saved, the environment's value or the
code's default applies, so with nothing saved a run is exactly as before. No default and no
rule of the engine changed.

**The text profile.** The text a poster may carry is not one of these values: it is the
run's text profile, kept in its own table (`text_profiles`, migration `0017`) and edited in
the text profile popup, which the Engine tab's "Text profile" row and the Review page open
(see "The text gate" for the rules). A profile is a name and one rule per element (`title`,
`tagline`, `billing`, `director`, `studio`, `rating`, `format`, `other`): `required`,
`optional`, or `not_allowed`; `other` is never required, and an element a profile does not
name is not allowed. Two are built in and never change: Title only (`title_only`, the title
required; active on a new installation) and Textless (`textless`). The rest are the owner's,
keyed `custom-<id>`, and a name is unique without regard to case. Exactly one profile is
active (a partial unique index), and a change applies to runs started after it; it is not
part of the tab's Save. `marquee/library/text_profiles.py` is the store and holds the
resolver, `resolve(session, movie_id)`, the one place that decides which policy a run
uses: the movie's override profile when it has one, otherwise the active profile, with the
movie's additional allowed text (see [A movie's text settings](#a-movies-text-settings)).
Writes take the settings' advisory lock. The popup shows each element's measured reliability (`RELIABILITY` there):
each rule that lets one element in was proven alone on the same posters as Title only
(those it accepts and Title only rejects, judged by eye against a bar of 90%); the reader
labels release dates, festival laurels, format marks, and names as tagline, director, or
billing (9, 21, and 12 of 25 fit; studio 24 of 25), and never once found a rating alone in
155 movies; format marks and other text were never measured. Textless's own proof let
through posters whose stylised title the reader does not read as text (31 of 36 accepted
posters looked at were textless). Every element is offered, with its figure or "Not
measured". Migration `0017` turned a `custom` text mode the tab had saved
(`engine_text_mode`, `engine_text_allowed`) into an active custom profile ("Title and
studio") and deleted both rows.

**How a saved value reaches a run.** The worker and the API never change their own engine
settings; where they need one (the scorer an evaluation expects, the weights a residual is
trained for and bound to) they ask the resolver. When the worker starts a GPU job (a run, a
masked run, a taste rebuild) it reads the saved values and hands the full set to the GPU
child in the job's payload. The child lays them over its starting values for that job alone
(`marquee.config.pipeline.apply_engine_values`, a copy of the starting values taken at
import): on the engine's `pipeline_settings` object in place, which the engine's modules hold
a reference to, and in the process's environment. The text reader's worker processes are
spawned by the child for each run and build their own settings from that environment, so the
reader's rules reach the process that makes the text decision. Because every job states the
full set, a value one job set never reaches the next. Beside the values the payload carries
the text policy the resolver gave (`engine.text`:
`{"profile": {"key", "name", "builtin", "rules"}, "extra_allowed": [...]}`; a product-loop
run asks for its movie, a masked run takes its movie's from the evaluation's record, a
rebuild asks for none), and the child sets it on the
gate's context. A queued job or an evaluation's record may hold the older shape,
`{"mode": null | "title_only" | "textless" | "custom", "allowed": [...]}`: it is read as the
same policy (no mode or `title_only` is Title only, `custom` the title required and each
category optional, with the id `custom`). `marquee taste seed` applies the saved values in
its own process the same way. The run archive reports what a run used; its gates now include
the aesthetic rescue values.

- **A rebuild** measures exemplars with the reader's rules as saved when it starts. A save
  does not start a rebuild: exemplars keep their old measurements until the next one.
- **A residual** is bound to the weights it was trained on. Changing the weights leaves an
  active one dormant until the next rebuild trains it again, and its state says so.
- **A blind evaluation** records the values it ran with (`evaluations.engine`, migration
  `0011`; null for the five before it, which ran with the code's defaults), and all its
  masked runs use them, so a save while it runs cannot mix two configurations. The text
  policy is recorded per movie as it stood when the evaluation was queued
  (`engine.text_by_movie`, the movies with their own settings; the others take the recorded
  active profile). The values are
  "measured" when the newest succeeded evaluation's recorded values equal the ones in effect,
  compared by value, so a save that is reverted counts as measured again. The text policy
  counts too, by what it does: a built-in by its key, a custom profile by its rules, and the
  additional allowed text, in either shape, never by a name or an id.
- **Nothing starts by itself.** A save queues no run, rebuild, or evaluation; the tab offers
  a blind evaluation when the saved values are not measured.

**The estimate** (`marquee/taste/estimate.py`) scores the newest succeeded evaluation's
archived ranked candidates again with other weights, with no GPU and nothing written: the
engine's own `WeightedScorer`, renormalised over the features a candidate has, and the
owner's design placed by its best poster's score, as the evaluation counts cards, over the
headline hand picks. With the code's default weights it gives exactly evaluation 5's own
figures (77, 109, 121 of 147). The API process keeps the loaded features by evaluation id
(148 archives load in about 0.4 s; one scoring takes a few milliseconds). A hand pick whose
run is no longer kept counts as a miss and is counted. It sees only the weights: gates,
grouping, and the reader need a blind evaluation, and it undervalues taste match, because a
blind run leaves the movie's own exemplar out.

### A movie's text settings

A movie may override the active profile with another one and may list additional allowed
text, kept in `movie_text_settings` (migration `0019`) and edited in the movie's popup (the
Review page's run and the movie page open it). Its policy is its override profile if it has
one, else the active profile, with its phrases either way (`text_profiles.resolve`). A
phrase is 1 to 80 characters after trimming, at most 10 a movie, none listed twice without
regard to case (`text_profiles.checked_phrases`); a movie with no override and no phrases
has no row, and with no row nothing anywhere changes.

- **Saving re-sorts.** `PUT /api/movies/{id}/text-settings` stores both and re-sorts the
  movie's run awaiting review when it can be (see [Runs](#runs)); when it cannot, the save
  still succeeds and says "rerun required". Nothing is rerun unasked.
- **Changing the active profile applies to new runs.** After another profile is set active,
  or the active profile's rules are saved, the web app asks once whether to apply it to the
  movies awaiting review that follow the active profile and whose run is not sorted with it
  (`GET /api/review/text-profile` counts them); with none it asks nothing. Applying re-sorts
  each run that can be re-sorted and queues one batch of runs for the rest. A movie with an
  override is never touched by it.
- **Deleting a profile** that movies override with is allowed; those movies return to the
  active profile (a row left with no phrases is deleted), and their runs awaiting review are
  left as they are.
- Profiles are created and changed only in the text profile popup; the movie's popup shows
  their rules read-only and opens that popup from "Edit profiles".

## Processors

The engine runs on an NVIDIA GPU or on the CPU. Each is a backend in `marquee/ml/backends/`
(`base.py`, `nvidia.py`, `cpu.py`, `registry.py`) that declares, in one module: how it is
detected and its display name ("NVIDIA GPU (GeForce RTX 3070)"); its ONNX Runtime providers;
PaddlePaddle's device, separately from the ONNX side (`gpu:0`, `cpu`); its CLIP batch and its
OCR workers and threads; and its own doctor checks (the GPU's: the CUDA kernel cache). A new
processor is one module there, one extra in `pyproject.toml`, and one image. Backends import
no `db`. `marquee/ml/hardware.py` is the thin resolver the encoders and the text reader ask
for the active backend. `marquee/ml/native_log.py` keeps what ONNX Runtime and PaddlePaddle
print about themselves out of the log: both log errors only, and Paddle's two notes on import
(threads, a compiler cache) are dropped by name. An ONNX Runtime session that did not start on
the processor asked for is a warning of Marquee's own.

- **The setting.** `processor` in `app_settings` (`auto`, the default; `nvidia`; `cpu`), behind
  `marquee/library/processor.py`. Automatic takes the GPU when it is usable, else the CPU. No
  `.env` line: `EXECUTION_PROVIDER` and `OCR_DEVICE` are gone.
- **Detection.** The API in Docker has no GPU, so the worker detects at start (ONNX Runtime
  has CUDA, PaddlePaddle is the CUDA build, NVML sees a card) and stores what it found in the
  `app_settings` row `processor_detection` (not a setting; no migration). `GET
  /api/settings/processor` offers the choices that report allows; `PUT` refuses one it does
  not (422). The Engine tab shows the row; a change saves at once.
- **Per job.** The worker reads the setting for every `gpu`-class job, resolves it against
  its detection, and hands the backend to the GPU child. A child running another backend is
  stopped and a new one started: a change applies from the next job, without a restart. A
  chosen GPU that is not usable fails the job permanently with the reason; the health check
  alone still runs (on the CPU) so it can say so. Commands that run the engine themselves
  (`marquee run`, `taste seed`) resolve the setting the same way.
- **The run record.** The archive's `config` gains `backend` (`nvidia`, `cpu`); an archive
  without it was made on the GPU.
- **Embedding cache.** CLIP on the CPU and on the GPU agree to a cosine of 0.99971 at worst
  (DINOv2: 0.999998), under the 0.9999 needed to share one cache. Each backend keeps its own
  entries: the GPU's where they always were (`EMBEDDING_CACHE_DIR/<model>/`), the others under
  `<model>/<backend>/`, and each entry records its backend.
- **DINOv2** runs with `DINO_ENABLED=auto` on every backend, so both rank with the same
  signals.
- **CPU against GPU.** No rule differs, but the text reader's arithmetic does. On 624 labelled
  posters 2 text-gate decisions differed (0.32%). Of 20 movies run on both, 19 kept their pick;
  the other's title was read on the CPU only. On 14 cores the CPU took 3.1 minutes a title
  (median) where an RTX 3070 took 8 seconds, with a peak of 6.7 GB of memory.
- **Health.** The CPU, chosen or found by Automatic, passes in production too, and on the
  setup pages' system check. A GPU chosen but
  unusable fails. The GPU row reports "none found" as information. The doctor and the System
  tab read the same setting and give the same verdicts.

## Notifications

One destination: a general webhook (`notification_targets`, migration `0012`; `0014` narrows
its `kind` to `webhook`). The whole address is a secret: it is encrypted with the key
file the connections use (`marquee/fs/secrets.py`), registered with `remember_secret`, and
never returned or logged; the API gives its last four characters. The sending client is
`marquee/integrations/notify/client.py`: the address is `http://` or `https://`, printable
ASCII, and one the client can send to; redirects are not followed, the timeout is 10 s, and
of an answer only the kind of failure is kept (No answer, Refused (HTTP n), Rate limited,
Redirect not followed). A webhook gets a JSON object, an
interface: `app` (`marquee`), `event`, `state` (`problem`, `recovered`, or `info`),
`title`, `message`, and `at` (UTC, `YYYY-MM-DDTHH:MM:SSZ`).

**Seven events,** each a switch kept in `app_settings` behind
`marquee/library/notification_settings.py` (problems default to on, activities to off):

| Event | Sent when |
|---|---|
| Failed run | a product-loop run ends failed after its last attempt; for a batch, one message when the batch ends, with the count and up to five titles. Never a cancelled or a blind run |
| Failed poster write | a deploy or restore job ends failed (one that stepped aside did not fail) |
| Failed backup | a `db_backup` job ends failed; says when the last good one was made |
| Lost connection | Radarr or TMDB fails two of the worker's checks in a row; once more when one succeeds |
| Worker stopped | the API has seen no worker holding the queue's lock for 5 minutes; once more when one runs again |
| Ready for review | a run completes with ranked posters, or an unranked one with any, and its movie is in the Review list; one per batch |
| Poster written by the deploy policy | a policy deploy wrote a poster; the writes of one batch gather in one message, sent a minute after the last |

**Recording.** `marquee/library/notifications.py` writes an event into the outbox
(`notifications`, one row a destination, unique by a key, so recording twice sends once)
in the transaction that ends the job: `jobs/queue.py::_finished` (only final states reach it,
so a retried attempt never does) calls `on_job_finished`, and
`jobs/batch.py::finish_parent_if_done` calls `on_batch_finished`. Each runs in a savepoint:
a fault there is logged and the job ends as it would have. Nothing is recorded with no
destination set or the event's switch off. **A message never holds a raw job error, a
path, an address, or a key:** a failure is mapped to one of a fixed list of plain reasons
(`REASONS`), with "See the Activity page" when none fits. Movie titles are allowed; there
is no link to Marquee.

**Watchers.** The worker checks each stored connection every 15 minutes the lightest way
(Radarr's status alone, so its stored folder list stays; TMDB's one request), stores the
result as a check does, and counts failures in a row in `notification_watch`. The API
watches the worker's lock once a minute and counts the 5 minutes from when it first saw no
worker, so a restart of both sends nothing; whether a "stopped" message went out is kept in
`notification_watch`, so an API restart never sends it twice. One message when a problem
begins and one when it ends, never a repeat between.

**Sending.** Both the worker and the API run the sender (the API so that "Worker stopped"
can leave). A due row is claimed with `FOR UPDATE SKIP LOCKED` and held while it is sent, so
two senders never send one message; a crash between sending and recording it may send it
once more. Three attempts, a minute and then five minutes apart, longer when a 429's
`Retry-After` header asks; then it is failed, and the destination's card says so. A message older
than 24 hours is dropped, not sent late. An address that cannot be decrypted (a lost key
file) fails its messages and reads "Address unreadable" on the tab. Retention deletes
messages finished more than 30 days ago (its rule `notifications`). Nothing is sent while
the whole app is off.

## The health check

The System tab runs `marquee doctor`'s 20 checks from the browser, in two halves. **In
Docker only the worker has the GPU,** and a check that loads models holds GPU memory for as
long as it runs, so the engine checks (ONNX Runtime, the GPU, the text reader, and the chosen
processor's own, the kernel cache for the GPU) run as a `health_check` job in the worker's GPU
child, on the processor the setting gives (see [Processors](#processors)). They live in
`marquee/maintenance/health.py`, which the doctor imports them from (`marquee.jobs` may not
import the doctor); the doctor's output, its `--json`, and its exit codes are unchanged. The
other 16 run in the API process, off its event loop (`doctor.run_checks(engine=False)`),
which loads no model.

`POST /api/health/check` starts one (one at a time: 200 with the running one) and
`GET /api/health/check` gives the last; opening the tab starts nothing. Each half is kept in
`health_checks` (migration `0013`, the newest ten kept) as the doctor's own rows. The page
never shows a row's detail, which names folders and addresses: each row has a plain name, a
state (Passed, Warning, Failed, Not checked), and for a problem one line written for the
page (`marquee/api/health_check.py::PAGE`). With the worker stopped the GPU rows read "Not
checked" with the line "The worker is stopped", and the check is finished once the API's
half ends (it can be run again; a GPU job still queued from an earlier check gives its
results to every check waiting on it, found by `gpu_job_id`); queued behind other work,
"Waiting" with "Job N"; neither counts
as passed. The worker's row always follows the live lock, so a kept result never says it is
stopped once it runs. The tab's live "Needs attention" list stays as it was, and a problem
it already names (the schema, the models, the worker, the dumps) is not repeated by the
check. No schedule, and no notification from a health check.

## The Radarr sync

`marquee/library/sync.py`, run by `marquee sync`:

1. Every root folder Radarr reports must translate to a folder that exists here. If one
   does not, the sync stops before it reads or writes anything else: a missing share must
   never look like a library whose posters were all deleted.
2. One request for Radarr's movie list, and one listing of the top level of each of Radarr's
   root folders (`library/folders.py`). A root folder that shows no visible folder while
   Radarr lists a movie with a file in it stops the sync the same way as step 1.
3. Under a PostgreSQL advisory lock (a second sync started meanwhile exits with "another
   sync is running"), every Radarr movie is upserted by its Radarr id. A movie that cannot be
   stored is counted and logged, and the others go on. Movies Radarr no longer lists are
   retired, and come back if they return, but only when no movie failed.
4. A movie's folder is the local form of the path Radarr reports for it
   (`PathMapper.to_local`), at whatever depth it sits; no id is read from a file or folder
   name. Whether it is there comes from its root folder's listing, or a stat when it is not
   directly in one. Its poster is the file the poster file name setting names
   (`library/poster_name.py`), stat'ed directly; it is read and hashed only when it has no row
   yet, its row names another file, or its size or modification time changed (compared for
   equality, never "newer than"). When the file is gone from a folder that is there, its row
   is deleted, also when the row names a file the setting no longer gives (a file still there
   under that name is counted as "under another name" and left alone); a folder that is not
   there, or cannot be read, leaves its row alone. A movie whose poster cannot be named (the
   name needs a movie file it does not have) is counted and its row left alone. A row of origin `marquee` is treated
   the same way, except that new bytes make it origin `library` (see
   [Writing a poster](#writing-a-poster)).
5. TMDB details for movies with a file that were never enriched, one request a movie and at
   most five at a time. A changed TMDB id clears them, so they are fetched again. A movie
   enriched before its titles were kept is asked for once more, and only the titles are taken
   from that answer; when TMDB no longer has the movie, it is not asked for them again. A failure
   is logged and does not fail the sync, and any other one is tried again by the next. Characters
   PostgreSQL refuses (the null character, half of a surrogate pair) are taken out of every text
   before it is kept, and a title of nothing else is left out.

Everything happens in one transaction, committed at the end (rolled back for `--dry-run`).
Filesystem work runs off the event loop, and the sync checks an optional cancellation signal
(`marquee.cancellation`) between phases. It returns a report of the movies it created,
updated, left unchanged, retired, and failed, the posters it found, hashed, and removed, the
folders on disk no Radarr movie points at, and the movies with a file whose folder was not
found.

## Jobs

`marquee/jobs/` is a small job queue on PostgreSQL and the one worker that runs it, `marquee
worker`. There is no third-party queue library.

| Table | Holds |
|---|---|
| `jobs` | One row per job: its kind and class, state, priority, JSON payload and result, a one-line error with every secret blanked out, the latest progress, how many times it has started (`attempt`) and may start, `run_after` (a queued job is not claimed before it), an optional dedupe key, the batch it belongs to (`parent_id`), and whether a cancel was asked for, and `dismissed_at` (from migration 0015): when the owner set a failed job aside, so it no longer counts as an issue; a retry clears it. A partial unique index allows one queued or running job per dedupe key; a partial index on (`priority` descending, `id`) where `state = 'queued'` serves the claim |
| `job_events` | Append-only: what happened to a job and when (`queued`, `started`, `progress`, `retry_scheduled`, `succeeded`, `failed`, `cancel_requested`, `cancelled`, `requeued`, `retried`, and from migration 0015 `dismissed`), with a message and data. Its id is the cursor of the API's event feed. It has `at` instead of the usual timestamps |
| `job_schedules` | When each schedule declared in code is next due, and the last job it queued |
| `worker_gpu` | One row (`id` is always 1, migration 0015): whether the worker's GPU child is up (`loaded`) and since when (`changed_at`). The worker writes it when it starts (not up) and whenever the child starts or is gone, for any reason (an idle stop, a replacement for its memory, a death, the worker stopping); never on a timer. It means something only while a worker holds the lock, and a row older than the running worker's connection was left by an earlier worker, so the API then reads the GPU as asleep since that worker came |

**States.** A job is `queued`, then `running`, then `succeeded`, `failed`, or `cancelled`.
Every change is one `UPDATE` guarded by the state it expects (`queue.py`) and writes its event
in the same transaction, so a late or repeated change does nothing; queueing, cancelling, and
retrying also notify the worker in that transaction.

```
queued ──claim──> running ──> succeeded
  ^  │               │  ├───> failed     (permanent error, last attempt, or cancel asked)
  │  │               │  └───> cancelled  (the handler stopped as asked)
  │  └──cancel──> cancelled
  └── back to queued: a failed attempt with attempts left (retry_scheduled), a graceful stop
      (requeued, attempt not counted), an orphan with attempts left (requeued), or a failed
      or cancelled job retried by hand (retried: attempt 0, same row, history kept)
```

A failed attempt is retried after 30 s, doubling each time, at most 10 minutes, while the job
has attempts left. An error marked permanent (`PermanentJobError`) fails at once.

**One worker.** At start the worker takes a PostgreSQL advisory lock on a connection of its
own and holds it for its whole life; a second worker finds it taken and exits. Because no
other worker can exist, a job still `running` when the worker starts was left by one that
died: it goes back to `queued` if it has attempts left, and fails otherwise. There are no
heartbeats. Whether a worker is alive is read from `pg_locks` (`marquee doctor`'s Worker line
and `GET /api/worker`), without taking the lock. The lock's connection also listens for "new
job" and "cancel" notifications; the worker polls every five seconds as well, which is how it
sees a `run_after` come due and what keeps the queue correct when a notification is missed.
If that connection is lost, the lock is gone with it and the worker stops.

**Classes.** Each kind belongs to a class, and the worker runs at most `gpu` 1, `network` 4,
`media_read` 2, `media_write` 1, and `maintenance` 1 jobs of each at once (`maintenance`, the
database dump and retention, from migration 0007). It claims the highest-priority,
oldest queued job whose class has a free slot, with `FOR UPDATE SKIP LOCKED`, and runs it as
a task with its own database sessions, a cancel signal (the `is_set()` shape of
`marquee.cancellation`), a progress function that writes at most about once a second, and its
kind's timeout.

| Kind | Class | Attempts | Timeout | Does |
|---|---|---|---|---|
| `library_sync` | network | 3 | 15 min | One Radarr sync (`library.sync.sync_from_settings`). Another sync holding its lock is a success marked skipped; folders that do not map or do not exist are a permanent error, while a share or Radarr that did not answer in time is an ordinary failure, retried with backoff. One active job at a time (dedupe key) |
| `gpu_selftest` | gpu | 1 | 5 min | In the GPU child, loads CLIP as the doctor does (once per child) and embeds one batch; reports the provider, the time, and whether the session was already loaded |
| `poster_run` | gpu | 2 | 10 min | One movie (`{"movie_id": N}`) through the pipeline, with its run record (see [Runs](#runs)). One active run per movie (`poster_run:<movie id>`) |
| `poster_run_masked` | gpu | 2 | 10 min | The same run against the active profile without the movie's own exemplars (`{"movie_id", "evaluation_id"}`), recorded as masked, and the evaluation's result for the movie (see [Blind evaluation](#blind-evaluation)). Its own dedupe key (`poster_run_masked:<movie id>`), so it and a normal run never swallow each other |
| `poster_large` | network | 2 | 4 min | Fetches the large copies of the posters a re-sort newly ranked (`{"run_id", "run_folder", "files", "sources"}`, where `sources` names each file's poster source as its candidate row records it; no address and no key); the same fetch a run makes when it completes (see [Runs](#runs)), except that what the run fetched from fanart.tv and Mediux is gone by then, so each copy is a fresh download |
| `poster_deploy` | media_write | 3 | 5 min | Writes a candidate's original into the movie folder (`{"candidate_id", "initiated_by", "movie_id"}`, and `event_id` when feedback asked for it); see [Writing a poster](#writing-a-poster). No dedupe key: the newest write request for a movie wins |
| `poster_restore` | media_write | 3 | 5 min | Puts back what was in the folder before a deployment, any deployment of the movie (`{"deployment_id", "movie_id"}`); the newest write request wins here too |
| `poster_recovery` | media_write | 3 | 30 min | Scans movie folders for active Marquee deployments, backfills missing deployed backups from intact posters on disk, and restores any missing posters from `backups/deployed/` (`action='recover'`). Never overwrites an existing file. One active job (`poster_recovery`) |
| `db_backup` | maintenance | 3 | 2 h | Dumps the database (`maintenance.dumps.make_dump`) to `backups/db/marquee-<UTC time>-<revision>.dump`, checked with `pg_restore --list` before it is renamed into place, then keeps the newest `DB_BACKUP_KEEP` scheduled dumps. With `{"kind": "manual"}` ("Back up now") it writes `manual-<UTC time>-<revision>.dump` and deletes nothing. Its result: the file's name, kind, size, SHA-256, schema revision, seconds, and, for a scheduled dump, what was deleted, the limit, and how many are kept. Missing or old client tools are a permanent error; anything else is retried. One active job (`db_backup`) |
| `retention` | maintenance | 2 | 30 min | Deletes what the retention rules name (see [Retention](#retention)); its result holds counts and bytes per rule, never a path. A data folder that overlaps a movie root is a permanent refusal. One active job (`retention`) |
| `taste_rebuild` | gpu | 2 | 15 min | Builds the taste profile from the active exemplars and publishes it (`{"revision", "force"}`), then trains the residual for it and queues the profile's `taste_map`; see [Review and learning](#review-and-learning). The first profile's build goes ahead of queued runs. One active rebuild per exemplar revision (`taste_rebuild:{revision}`) |
| `taste_seed` | gpu | 2 | 60 min | The first taste profile, queued from the setup pages (`POST /api/taste/seed`): what `marquee taste seed` and `marquee taste import-seed` do, with the same refusals (`marquee/jobs/handlers/taste_seed.py`). The worker reads the library from the database and refuses as the command does; the GPU child, the one process that decodes images, reads each recorded library poster (its progress: "Reading library posters", one step a poster), stages them, and builds the profile with the trainer as the command does ("Building the profile"); the worker then imports the staged set as exemplar records. A staged set already on disk is built from as it is (`--reuse`), and a second run after its own import finishes as "already imported". With `{"build": false}` (queued by jump start, ahead of queued runs) it stages and imports the same way and builds no profile; see [Jump start](#jump-start). One active at a time (`taste_seed`) |
| `taste_map` | maintenance | 2 | 10 min | Lays out the active profile's posters (`{"profile_sha256", "fresh"}`); see [The taste map](#the-taste-map). One active build per profile (`taste_map:{profile_sha256}`) |
| `health_check` | gpu | 1 | 2 min | Runs the engine checks (`ONNX Runtime`, `GPU`, `OCR`, and the processor's own, such as `CUDA kernel cache`) in the worker's GPU child, against the Processor setting it is given for the System tab health check (see [The health check](#the-health-check)). One active job (`health_check`) |

A dedupe key may name payload fields in braces (`poster_run:{movie_id}`), so a kind can allow
one active job per movie. A batch's children keep their kind's key: a child whose key an active
job already holds is left out, and the parent's `queued` event counts it as skipped.

**The GPU child.** No model ever loads in the worker. GPU jobs run in one child process,
started with the spawn method (CUDA does not survive a fork) on the first GPU job and kept
between jobs. It is not a daemon process, because the pipeline starts OCR worker processes
of its own. The parent sends one job at a time over a pipe; the child sends back progress and
then a result or an error, and cancel is a shared event. The child runs all its async work on
one event loop for its whole life: the engine creates asyncio semaphores when it is imported,
and a second loop in the same process would fail its downloads. The child leads its own
process group, which its OCR workers join: if it dies mid-job (a crash, an out-of-memory
kill, `kill -9`), the job fails with "The GPU process died" and the exit code or signal, the
worker kills what is left of the group, and the next GPU job starts a new child. If the
worker dies, the child sees its parent change within a second and kills its whole group.
After the idle timeout (`gpu_idle_seconds` in the settings store, starting from
`GPU_IDLE_SECONDS`, default 300) without a job the worker stops the child, which frees
the GPU memory it holds. The child's resident memory also grows with every run (about
150 MiB, without levelling off), so when a GPU job ends and the child holds more than
the memory limit (`gpu_child_max_rss_mb`, starting from `GPU_CHILD_MAX_RSS_MB`, default 4096;
0 turns it off; read from `VmRSS` in
`/proc/<pid>/status`), the worker stops it the same way and logs the size; the next GPU job
starts a new one. The check runs while the finished job still holds the gpu class's slot, so
it never happens during a job.

A gpu kind either names a function the child runs (`gpu_function`, as `gpu_selftest` does), or
has a handler that runs in the worker and calls the child for the part that needs the GPU:
`await ctx.gpu("module:function", payload)`, which goes through the worker's GPU lock with the
job's own cancel signal and progress function. That is how a handler can read the database,
await the child, and write the result while the child itself never touches the database. A
handler of any other class that calls `ctx.gpu` fails for good.

**Timeouts, cancel, and stopping.** A job past its kind's timeout fails with "timed out"; a
GPU job's child is killed, since it is still busy. Cancelling a queued job cancels it at
once; a running one gets `cancel_requested`, which the worker passes to the handler, and a
handler that stops raises `JobCancelledError` and ends `cancelled`. On SIGTERM or SIGINT the
worker stops claiming, signals cancel to what is running, waits up to ten seconds, puts what
did not finish back in the queue without counting the attempt, stops the GPU child, and
exits 0.

**Batches.** A batch is a parent row (`kind` and class `batch`) with child jobs. The worker
never runs the parent; the transaction that moves its last active child to a final state
also finishes it, after locking the parent's row: succeeded if every child did, cancelled if
a cancel was asked for, otherwise failed, with the counts in its result. Cancelling a batch
cancels its queued children and asks its running ones to stop. A child retried after its batch
finished does not reopen it: the batch stays finished (never claimed, its `started_at` and
`finished_at` unchanged) while the child waits and runs. When the child reaches a final
state, in that transaction and once no other child is active, the batch's state and counts are
worked out again from its children: succeeded when every child succeeded (even if a cancel
was once asked for), otherwise cancelled when a cancel was asked for, else failed. A change
is written as one event on the batch with the new counts; an unchanged batch gets none, and
nothing is announced again. A blind evaluation whose failed masked runs are retried can so
become succeeded; each retried run records its own result (measured against the profile
active then, so a profile rebuilt in between records that movie as "the taste profile
changed while the evaluation ran", as during a first pass).

**Schedules** are declared in code (`schedules.py`), with their intervals in the settings
store (see [Settings the page edits](#settings-the-page-edits)), read on every check; the
table holds only when each is next due. A schedule seen for the first time is due at once,
unless it is declared to wait one whole interval first; the sync and the poster recovery also
wait until setup is finished, as neither can do anything before. When one is due, its job is queued
under a dedupe key and its due time moves on by the interval, in one transaction, so a
schedule never has two jobs active and a long stop does not queue a burst. Three schedules:
the library sync, every `SYNC_INTERVAL_MINUTES` (default 360); the database dump,
`db_backup`, every `DB_BACKUP_INTERVAL_HOURS` (default 24); and `retention`, every
`RETENTION_INTERVAL_HOURS` (default 24), which waits one interval after it is first seen, so
an updated installation deletes nothing before its owner has looked. 0 turns any of them
off. Asked for by hand (`POST /api/schedules/{name}/run`), `db_backup` makes a manual dump. With
`RUN_NEW_MOVIES` true, and a taste profile or the run type unranked, a sync job that succeeds then
queues a batch of runs of every eligible movie that has no run yet. While
[jump start](#jump-start) is active it queues none, and the job's result says so.

Handlers must be safe to run twice: a job interrupted by a restart runs again.

**The worker's state and issues** (`marquee/api/issues.py`, what `GET /api/worker` answers).
The state is `offline` when no worker holds the lock, `running` when one does and a job that
is not a batch parent runs, and `standby` otherwise. The page and the top bar's badge say it
in four words with one rule (`frontend/src/lib/features/jobs/activity.ts`): Running (green),
Standby (blue), Attention (yellow: standby with an issue open), Offline (red), and Unreachable
(red) when the API does not answer. A job running while an issue is open stays green, with the
issue count beside it. An issue clears itself when its cause is gone:

- a connection (Radarr or TMDB) that is not set, whose key cannot be read, or whose last
  check failed (a connection never checked is not one); read from the database only;
- a failed job that still counts: not dismissed, not a batch parent, of a kind the registry
  has, and no job of the same kind (for a kind whose payload names a movie, of the same
  movie) has succeeded since it finished (`jobs.queries.counts_as_issue`). Only these can be
  dismissed;
- a job waiting for a retry (queued, with an attempt behind it);
- the newest finished health check with a failed row (a warning is not one, and neither is
  its live Worker row: the state already says when no worker runs);
- the scheduled database dump overdue (`BackupsInfo.stale`), read at most once a minute.

At most twenty issues are sent, with the total. Every page asks every 15 seconds, so it is a
handful of queries and never walks a folder.

## Runs

**A run needs a taste profile.** Without an active one whose file is kept, nothing queues a run
(`jobs/handlers/poster_run.py::require_profile`): the API answers 409 with the code
`no_taste_profile`, for a run, a batch, and the retry of a run; `marquee run` and `marquee runs
batch` print the same reason; a sync skips its runs of new movies. The pages ask
`GET /api/taste` (`profile_ready`) first and show a dialog that leads to the Taste page
instead of queuing.

A run is a `poster_run` job. Its handler (`jobs/handlers/poster_run.py`) runs in the worker
and keeps the database work around the GPU child's:

1. It loads the movie and refuses for good unless Radarr still lists it, it has a file, a
   TMDB id, and TMDB details (the text gate reads the director, studios, and tagline; a run
   without them would decide differently without saying so).
2. `artwork/runs.py::start` finds or creates the run's row for the job, and commits. The run's
   folder is named after its record, `<runs dir>/<run id, 8 digits>-<title slug>`. On a second
   attempt of the same job the row is reused: its candidates and its old folder are deleted
   and it is set running again, so a job never has two rows, folders, or sets of candidates. A
   run of the same movie still marked running whose job is no longer active is marked failed.
3. It awaits the child with a plain JSON payload: the folder's name, the movie's id, title, and
   TMDB id, the four text-gate fields from the `movies` table, and the active profile's and
   active residual artifact's identity (id, SHA-256, file name). In the child,
   `jobs/handlers/gpu.py::poster_run` hands the engine those fields by the names it reads
   (`production_companies_json` for the table's `production_companies`), builds the residual's
   runtime context when an artifact is active (namespace `movies`, the scorer weights'
   signature, the profile's checksum and id, the artifact's id and checksum), runs
   `pipeline/single_run.py::run_single_subject` on the child's one event loop with the
   artifact's path and that context, and returns a small result: the status, counts, stage
   timings, the scorer the engine says ranked, engine run id, the taste profile's SHA-256, and
   the pick's file name. The engine decides whether the artifact ranks (`SCORER=auto` uses a
   compatible one, `weighted` never does) and otherwise falls back to the weighted scorer with
   a log line. The archive stays on disk.
4. Back in the worker it reads `pipeline_run.json` off the event loop, hashes each downloaded
   candidate (the images at the top of the run folder, one per candidate, named by TMDB's file
   name), and `runs.complete` stores the candidates and marks the pick in one transaction. The
   run is recorded as ranked by `residual` (with the training's id) only when every ranked
   candidate's contributions in the archive carry the residual's; the engine can fall back part
   way through a run, and then the run says `weighted`.
5. The handler then deletes the engine's stage folders in the run's folder
   (`artwork.runs.remove_stage_folders`; the names are `runs.STAGE_FOLDERS`, the current ones
   of the engine's `_GENERATED_DIR_NAMES`, which a test checks): each file there is a copy of
   a top-level download, or in `ranked/` an original the engine fetched for itself, and
   nothing outside the engine reads them. The downloads, the archive, `pipeline.log`,
   `large/`, and any other folder stay. A link in a stage folder's place is left alone, and a
   failure is logged and never fails the run; retention's `run_copies` sweeps what is left.
6. A run of the product loop (never a masked one) then fetches a large copy of each ranked
   candidate for the web app (`artwork/large.py`): TMDB's original-size file, scaled down to
   at most 1500 px wide and never enlarged, kept as `large/<TMDB file stem>.jpg` in the run's
   folder. The engine never reads them and nothing is ranked with them; a deploy still fetches
   its own original and writes those bytes untouched. It is best effort: the run is complete
   before it starts, four files are fetched at a time for at most three minutes, and a poster
   TMDB will not send is logged and left out. A run made before this step existed has none.

A cancel that was asked for marks the run cancelled and removes its folder; a stopping worker
puts the job back instead, and its next attempt starts the run over. A failure marks it failed
with the one-line error and keeps the folder for its log. A completed run is never run again:
when an attempt starts and the job's run already completed (the worker died between completing
it and finishing the job), the handler returns the recorded result and changes nothing, since
feedback and deployments point at its candidates.

**What a run records to be re-sorted.** A run of the product loop writes
`resort.json.gz` beside its archive (`pipeline/resort.py::build_record`): the engine values
the run used (the `OCR_`, `GATE_`, `STACK_`, `WEIGHT_`, `RESIDUAL_`, and `DEDUP_` settings and
`SCORER`), the movie's gate context and the policy's extras, the scorer and, when the
residual ranked, its artifact's file name and context, the candidates' order and
resolutions, every poster's `TextReading`, the style features, and the detail features of
every poster that reached that stage, with its DINOv2 signal (base64) and title box. The
posters the text gate or the style gate rejected are measured too, after the run's own
measuring and in a separate call, so the survivors' batches and every value the run ranks with are exactly as
before; a masked run measures none of them. The record is about 2 KB a measured poster (144
to 412 KB for runs of 60 to 164 candidates, beside their 12 to 19 MB of downloads), and
measuring the rejected posters adds about 8% to a run's time. The job stores the policy on the run (`text_policy`).

**A re-sort** (`artwork/resort.py`, with the engine's `pipeline/resort.py::resort`) sorts a
run again under its movie's policy now from that record alone: no reader, no download, no
GPU. It decides every poster from its recorded reading, then runs the post-gate steps the
run itself runs (`runner.gate_by_style`, `dedup_survivors`, `score_and_gate`,
`rank_passed`), with the run's own recorded engine values swapped in for the call. **A run
keeps the rules it was made with:** a switch added after runs were already waiting for review
(`resort.ADDED_SWITCHES`) that a record does not name is off for that record, whatever this
process has, so an older run is never re-sorted under a rule it was not made with. Any other
value a record lacks keeps this process's. A poster's DINOv2 vector depends on the
other posters in its batch (by up to 2e-4 a component), so a re-sort and a real rerun
under the new policy agree on every reason and the ranked set and differ in score only
through `dino_knn`, by at most about 1e-5. Only the movie's run awaiting review can be
re-sorted, and only when it is a completed run of the product loop, no run of the movie is
queued or running, it has no answer, it recorded its policy and its record, and a residual
that ranked it is still kept; a decision that would move a poster's title box needs a rerun
(possible with the title-piece rule on, and for a movie with a poster whose title only the
letter-folding look recognizes). That second case is a change of profile that changes which
look decides such a poster: between Textless and any profile that takes a title, and also
from Title only to a custom profile that allows the text beside the title. One such poster
stops the re-sort of the whole movie, and the rerun settles that one change only: the next
change of the same kind needs a rerun again. Each refusal says which. It happens in the
request under the movie's write lock: the archive is replaced through a temporary name, the
candidate rows are updated in place (ids kept; the pick moves), the run's `text_policy` and
`resorted_at` are set, and a `poster_large` job is queued for the newly ranked posters'
large copies (the page shows the 500 px file until then). Where each poster came from is
the run's to say: the archive's rows keep their `provider`, `provider_ref`, and
`provider_meta`, and the run keeps its `providers`. Nothing is deployed, no policy
deploy is queued, and no notification is sent; a repeat does the same again. On runs of 60 to 164
candidates the request takes about 150 ms (the engine's part 20 to 200 ms). Runs made before this change have no record and need a rerun.

**The pick is the engine's recommendation:** the highest-scoring candidate, rank 1. Stacks are
how designs are shown, not what is deployed. A run of a movie whose own poster seeded the taste
profile picks that poster, because the poster's exemplar is its candidate's nearest neighbour.

**Batches.** `enqueue_scope` builds a list of eligible movies and queues one batch of runs:
`never-run` (no run record of the product loop), `no-poster` (no `artwork` row), `needs-poster`
(no `artwork` row, not awaiting review, and no active run), or `all`. A movie whose run is
already queued or running is left out by its dedupe key.

**The embedding cache** (`data/cache/embeddings/<model>/<sha256>.npz`) is keyed by the model
name and the SHA-256 of the candidate file's bytes, and each entry records that hash; TMDB
serves different bytes under one file name, and a name key would pair an embedding of one
encoding with features measured on another.

### Unranked runs

The setting `run_type` (Settings, Automation; `ranked` by default, stored only, with no
environment variable) says what a run does with the posters it fetched. It is read when a run
starts, so a job queued before a change runs as the setting says then, and the run's row keeps
what it ran as (`poster_runs.run_type`). A blind evaluation's runs are always ranked. While
[jump start](#jump-start) is active and no profile exists, Ranked cannot be saved.

An unranked run (`pipeline/unranked.py::run_unranked`, called in the GPU child by
`jobs/handlers/gpu.py::poster_run_unranked`) is the ranked run's fetch stage, with the same
sources, the same language and size rules, and the same 500 px copies; then the removal of
byte-identical files; then the design grouping. It checks nothing and scores nothing: no gate,
no text reader process, no taste profile, no pick. So it needs no taste profile to start, and
nothing deploys by itself after one, whatever `DEPLOY_POLICY` says.

**Designs** follow the ranked run's own rule: the same signal (`STACK_SIGNAL`: DINOv2, or
CLIP where DINOv2 is off or missing) and `stacker.group_designs`, which is `build_stacks`'
clustering with the same thresholds. A ranked run groups the few posters that passed its gates
and an unranked one groups all of them, often over a hundred, so it finds the same clusters
with a faster loop (`unranked.cluster_average_linkage`; a test compares the two). Posters keep
the order the sources gave them, TMDB's first; a design sits where its first poster does. A
poster that does not decode is a design of its own, and with `STACK_ENABLED` off every poster
is.

The run's record is `run.json` in its folder: each candidate with its source, its size there,
its design and place, or why it is not shown. There is no `pipeline_run.json` and no
`resort.json.gz`, so an unranked run has no evidence and cannot be re-sorted; a change of text
profile leaves it alone.

**Large copies** are fetched one at a time, when the owner looks closely at a poster
(`POST /api/runs/{id}/candidates/{candidate_id}/large`): a run shows too many to fetch ahead.
The copy is kept in the run's `large/` folder like a ranked run's.

**Answers** are `select` (this poster: it is deployed, and becomes a training poster) and
`dismiss` (none of them: the deployed poster stays, and nothing is learned); see
[Review and learning](#review-and-learning). A deployment records the type of the run it came from. The movie page calls the poster in the folder unranked when
the movie's newest deploy that wrote those bytes came from an unranked run, so a poster put
back by a restore or a recovery is what it was when it was deployed
(`library/queries.py::_poster_unranked`).

### The ranking weights

The weighted scorer adds each ranked candidate's normalised features, each times its
`WEIGHT_*` setting in `config/pipeline.py`, and divides by the total weight of the features
that candidate has. The defaults were fitted on 2026-11-25 from the run archives of the
fourth blind evaluation (147 movies whose poster the owner picked by hand, with each
movie's own exemplars masked): a pairwise logistic fit of the owner's poster against
posters of other designs, pulled towards the earlier weights, trained on four fifths of the
movies and measured on the other fifth, over six shuffles. Held out, the pick is the
owner's design about 73 times in 147, against 53 with the earlier weights; the owner's
design is in the first three cards about 107 times, against 93.

| Feature | Weight | Earlier |
|---|---:|---:|
| `knn_sim` (taste similarity) | 0.20 | 0.30 |
| `face_area` | 0.19 | 0.15 |
| `taste_typicality` | 0.18 | 0.12 |
| `official_family` | 0.18 | 0.12 |
| `text_residual` | 0.14 | 0.10 |
| `aesthetic` | 0.10 | 0.12 |
| `quality_artifacts` | 0.10 | 0.03 |
| `sharpness` | 0.06 | 0.03 |
| `title_colorfulness` | 0.04 | 0.15 |
| `provenance` | 0.04 | 0.02 |
| `dino_knn` | 0.03 | 0.12 |
| `resolution`, `lang_match` | 0 | 0 |

They sum to 1.26, as the earlier ones did. Taste similarity stays the largest weight on
purpose: it is how feedback reaches later picks, and a blind fit undervalues it because a
masked run has the movie's own exemplar removed. Since the fit used the hand picks, a
later blind evaluation is in sample by about four picks. Any weight can still be set in
`.env` by name.

### The order of the stages

Fetch (the resolution floor before any download), exact duplicates, resolution, style
features (CLIP: taste similarity, aesthetic, the axes), the text gate, the style gate, design
grouping or the perceptual dedup, detail features, the last gate, and the ranking.

**The style gate runs after the text gate** (`GATE_STYLE_AFTER_TEXT`, on by default): the
reader reads every poster past the resolution and duplicate checks, and the style gate (the
aesthetic floor with its taste rescue, and the off-style floor) removes from what the text
gate accepts. It asks only for the style features, so with the switch off it runs first, as it
used to, and spares the reader a few posters a movie. The ranking is the same either way. What
changes is what is known about a poster under a floor: it has a kept reading and
measurements, it shows its text reason when it has one, and a re-sort, which applies the same
gate at the same point, can move it. The no-text fallback (`OCR_ACCEPT_NO_TEXT`, off by
default) still looks only among the posters that pass the style gate. In this order the
gate reports no progress event of its own: the Activity page names it and the style
features alike and joins them only side by side, so what it removes shows with the next
stage that reports. That is the detail stage while stacking is on and there is a taste
profile. When the perceptual dedup runs (stacking off, or no profile yet) it is the dedup, so
the page counts those posters as duplicates. The run's log, timings, and counts
(`style_gated`) have the gate as before.

### The text gate

`pipeline/ocr_filter.py` decides which text a candidate may carry by the run's text profile
(see "Engine settings the page edits"). Under the built-in Title only (`title_only`) it keeps a
candidate only when it shows the movie's title and nothing else; the rules below are for it,
and Textless keeps a candidate with no title and no significant leftover text. It reads the candidate at the working size, 500 px wide,
with PaddleOCR: the whole poster, the top and bottom strips at twice their size, a
contrast-boosted copy when nothing was read, and a low-threshold title recovery when nothing
read matches the title. A box whose text matches the title (whole, a word of it, a fuzzy or
letter-spaced read) is title evidence; every other box is leftover text. One significant
leftover box (a word of four letters or more that is not the title's, or a box past a size
limit) rejects the poster as `text_heavy`; a poster where no title was found is rejected as
`no_title`, or `no_text` when nothing was read at all. The title's words are matched in a fixed
order (sorted, and each word once in reading order when scores are summed), so the same reader
answers give the same decision and trace in every process, whatever Python's hash seed.

**Reading, then deciding.** The gate is two steps. `read_poster` reads a poster with every
pass and returns a `TextReading`: every box with the pass that read it, the image's size,
the passes that ran, and whether the contrast retry, the title recovery, and the smaller
copies ran (JSON, `READING_VERSION` 1). `decide_reading` takes a reading, the movie's
`GateContext` (its title and director tokens, studios, and tagline, the same under every
policy), and the policy (the profile and the additional allowed text), and makes the
decision and the trace: the classification, the three rules below, and every rejection.
The reading does not depend on the policy. Which passes run is decided from what was read
alone: the title recovery runs when no title box was found, no significant leftover box was
read, and no format word was read; the smaller copies run when no title box was found and no
format word was read. Under Title only these are exactly the conditions they had before, so
every decision and trace is unchanged (proved on 1,001 posters of 20 runs, trace included);
under another profile a poster may now be read by a pass it skipped before, because that
profile's decision no longer stops it. `_process_image` is the two steps in a row.

Both steps also look for season text, on a movie's posters too, and a phrase of it may be split
over two to five boxes. Only boxes that form a chain along one line or down one stack, each
related to the next, can be such a phrase, so only those chains are tried
(`_season_span_candidates`). The answer is the same as from trying every set of boxes, which took
minutes on a poster covered in text.

The title recovery and the smaller copies read at a low confidence, where one or two stray
characters often resemble the title ("d" for Ad Astra, on a poster with no title). So such a
pass has found the title only when its title evidence spells three characters or more (or the
whole of a shorter title), or when every box of it was read at the full pass's confidence
(`OCR_CONFIDENCE_THRESHOLD`) and is exactly a piece of the title; otherwise it keeps nothing it
read, and the reader goes on as if nothing had matched (`OCR_RECOVERY_SHORT_PIECE_RULE`, on by
default). The rule belongs to the reader, so it reaches new runs only: a re-sort never reads.

**Additional allowed text.** A movie may list phrases (see [A movie's text
settings](#a-movies-text-settings)). They are always optional, never required, and work
under every profile, built-ins included. A leftover box is covered when every word of it is a word
of one phrase, by the gate's own fuzzy word matching (`allowed_extra_boxes`): the whole
phrase or a piece of it, never a box with a word outside it; a covered box never counts toward rejection and is never read as a
format word. Nothing else changes: it is not title evidence and stays among the leftover
boxes the ranking's `text_residual` counts. With no phrases nothing runs and no trace
changes; with phrases each region carries `is_allowed_extra`, the decision `extra_allowed`
and `allowed_extra_count`, and the run page labels a covered region "Additional allowed text".

**Eight rules of the deciding step,** each behind a switch and on by default. They change what
is decided from a reading and never what is read (`_DecidingRules`; the reader's choice of
passes takes none of them), so a record can be decided again with any of them on or off. Their
bounds are constants beside each rule. The first six were measured on the 2,128 readings of 26
runs (997 posters accepted before, 993 after: 16 with other text now rejected, 12 title-only
ones recovered, none lost) and the first three on 6,926 readings of the fifth blind
evaluation (22 of 3,085 accepted posters now rejected, none of them the owner's).

- **Confident text near the title counts** (`OCR_CONFIDENT_NEAR_TITLE_COUNTS`). A small box
  whose centre lies within `OCR_TITLE_PROXIMITY_PIXELS` of the title's was never counted,
  because pieces of a misread title land there. So do studio marks and dates set over the
  title. Garble is read with low confidence, so from 0.80 the ordinary word rule decides.
- **The director's words count** (`OCR_DIRECTOR_WORDS_COUNT`): "A FILM BY ..." is other text.
  Only a custom profile that allows the director still excuses them.
- **Short studio marks count** (`OCR_SHORT_STUDIO_MARKS`): A24, MGM, FOX, HBO, and WB, as whole
  words read at 0.80 or more. The word rule needs four letters. A box that is nothing but
  such a mark is classified `studio`.
- **Format marks are whole marks** (`OCR_FORMAT_WHOLE_MARKS`): "ray" alone is none (Ray
  Winstone; a "Blu-ray" still has its "blu"), and neither is a word of the movie's own title.
- **Column titles** (`OCR_COLUMN_TITLE`). When nothing else is the title, large single letters
  stacked in one column that spell at least 60% of it, in order, are (`letter_column`).
- **A second look with letters folded** (`OCR_FOLD_RESCUE`). The reader answers full-width
  letters for some thin, spaced capitals, and the comparison drops everything outside a to z
  and 0 to 9, so a title it read well was "no text". A poster the gate rejects is decided once
  more with full-width, accented, and look-alike letters read as plain ones, on both the text
  and the movie's words, and that answer stands only when it accepts and the title found holds
  at least three letters. It never rejects a poster. The movie's words in this form are kept
  in the gate context (`GateContext.folded`) and in the run's record when they differ.
- **Made-up tokens** (`OCR_IGNORE_BRACKET_TOKENS`). The reader invents tokens such as "[Table]"
  on artwork. A whole token in square brackets is never title evidence, unless what stands in
  them is the title or a whole word of it ("[REC]").
- **A studio mark is never a piece of the title** (`OCR_STUDIO_MARK_NEVER_TITLE`). A mark beside
  the title was taken into it ("MARVEL THEDARKWORLD", "HIGH LIFE A24") and so never counted. A
  box read at 0.80 or more that has a studio's name as a whole word (a known one, or one of the
  movie's own production companies) is left out before a title is looked for, unless the title
  or a kept other title holds that word (The Marvels). Of the 9,615 readings of the sixth blind
  evaluation it rejects eight of 4,397 accepted posters, each with such a mark on it.

**A movie's other titles** (`OCR_TITLE_ALIASES`, **off by default**). The library knows one title
for a movie, and a poster may carry a longer one: "2010: The Year We Make Contact" for "2010". With
the switch on, a poster rejected under Title only is decided again with each of the movie's other
titles, one at a time and never pooled, through the way a movie's additional allowed text already
takes: a leftover box counts for nothing when each of its words is a word of that title. The
library title must still be found on the poster, whatever `OCR_REQUIRE_TITLE` says, and an accepted
poster is never looked at again. A title is refused when a box it covers holds a studio, format, or
edition word that neither title has, also one run together with other words ("THEATRICALCUT"). The
first title that accepts wins, and each region it covers names it (`semantic_source` `title_alias`,
`semantic_span_text`), which the run page shows beside the region. Textless and custom profiles know
no other titles.

The rule itself moves no title box, but the box of a poster it accepts can differ from the rejected
decision's, in two cases: the look with folded letters (`OCR_FOLD_RESCUE`) is the one that accepts,
or a piece has joined the title (`OCR_TITLE_PIECE_RULE`). Such a poster is one of those a re-sort to
another text profile can need a rerun for.

`pipeline/title_aliases.py` says which titles count, from what TMDB lists (`movies.tmdb_titles`,
kept unfiltered). A title counts when it comes from the original title, an English-speaking country,
or the movie's own; keeps every distinguishing word of the library title, or has all its letters in
a row with the spaces left out; is neither an edition nor French; and adds a real word that is no
name before the title, company, studio word, or word of the director's. The letters in a row are
meant for "Spiderman", and may also cross words: "The Heathen" holds "Heat". Every run works its
titles out when it starts, records them in its gate context (`title_aliases`) whatever the switch
says, and is re-sorted with the ones it recorded. The rule is off because it was settled after the
posters it was measured on had been seen: on 128 movies it was not made on, the first form was right
for 14 of the 32 posters it admitted, the final one for 12 of 12.

**Four rules for the newer recognition model,** each behind a switch and all **off by default**.
They answer what `PP-OCRv6_medium_rec` (`OCR_RECOGNITION_MODEL`, below) reads differently, change
little with today's model, and stay off until a blind evaluation has scored the two together. None
is on the Settings page. Like the eight above they apply to new runs only, and a run's record says
which of them it was made with.

- **A character or two is not the title** (`OCR_SHORT_FIND_RULE`). The newer model reads stray digits
  and letters out of artwork with confidence, and a lone "2" is a word of "Zootopia 2". A box that is
  the title by itself, not as part of a line or a row of letters, needs two characters, and one of two
  or three must be exactly a word or a piece of the title; the title needs one find of three
  characters. A title shorter than that needs all of itself. It is the only one of the four the
  reader asks as well: a poster on which nothing longer was found is read again by the title
  recovery and the smaller copies, and those keep nothing they read when a short find is all they
  found. So it also changes what is read; a re-sort applies its deciding part alone.
- **One piece of lettering is one letter of a row** (`OCR_BAND_GLYPH_ONCE`). Large boxes close
  together on one line can be a title set in spaced letters. Three passes' reads of one mark ("007",
  "0075", "L00") looked like such a row. Of boxes that share at least half of the smaller one's
  rectangle, the most confident alone takes part in the search, and the others are the title only if
  it is.
- **Odd spellings of the title** (`OCR_ODD_SPELLING_RULE`). A box that spells a stretch of the title
  with other signs in place of some letters ("POSS三22OR") is the title (`stray_signs`): at least five
  letters, and three signs in five. A leftover box that is the title read upside down ("NOSSIW" on
  Mission: Impossible) is set aside as a second read of it.
- **Misreads at the title's size** (`OCR_TITLE_SIZE_MISREAD_RULE`). A leftover box at least 0.8 times
  as tall as the title's boxes (their median glyph height), with no word of four letters or more and
  not only a number, is title lettering read as something else ("M:1-4"), and is set aside in the same
  way.

What the last two set aside is handled in the second-read rule's step, and so only on a poster
already rejected for other text, and only while `OCR_SECOND_READ_RULE` is on. A box the gate
classifies as a studio mark or the director's credit is never set aside. The region is marked
`is_second_read` like any second read, and the trace's `second_read_rule` says how many were
`turned_reads` and `title_size_misreads`.

**Big title lettering** (`OCR_BIG_TITLE_LETTERING_RULE`, **off by default** until a blind evaluation
has scored it). A large leftover box that is read with confidence counts as other text whatever it
says, and most clean posters lost to that are lost to their own title, misread ("PANTHER E") or read
in pieces ("BL"). With the switch on, and where the text profile allows the title, such a box does
not count for its size when its letters are a stretch of the title's, or when it has four or more, is
at least 0.70 like such a stretch, and was read under 0.99 (what is read more surely is print). It is
then judged by its words like a small box; neither what is read nor the title found changes, and like
the four it applies to new runs only.

The reader is built in `_load_ocr`, once per OCR worker: PaddleOCR 3.7.0 with the
`PP-OCRv5_mobile_det` detector and `PP-OCRv5_server_rec` recogniser, and text-line
orientation on (`PP-LCNet_x1_0_textline_ori`; a single line set vertically is read through it).
All three models are named there, because the ones the library takes by itself change with its
release: from 3.7.0 its recogniser is a PP-OCRv6 one. With them named, 3.7.0 reads as 3.6.0 did.

The recogniser is a setting, `OCR_RECOGNITION_MODEL`: `PP-OCRv5_server_rec`, or the newer
`PP-OCRv6_medium_rec`, which is **off**. On labelled posters the newer one reads stylised titles
better and finds more of the other text, and it also reads stray digits out of artwork, which then
pass for a title; a blind evaluation has to score it first. It is not on the Settings page. The run
archive reports it as `config.ocr.recognition_model`; an archive without that field was read with
`PP-OCRv5_server_rec`. It changes what is read, so it applies to new runs only: a run that is sorted
again is never read again. After a change, `marquee models fetch` downloads the model, checks it
against its pin, and lists in the manifest the three folders the reader then opens. Until then the
library downloads a model it lacks by itself, unchecked, when a reader starts. The taste profile
holds title measurements made with the reader, so it is rebuilt too (`marquee taste rebuild
--force`).

PaddleOCR's **document preprocessor is off**. It is made for scanned pages: it classifies the
whole image as upright or turned and turns it by 90°, 180°, or 270°, then unwarps it as if it
were a photographed sheet. On posters the classifier turned about a third of them before reading, so their text
boxes came back in the turned image's coordinates, every rule about size and position saw the
wrong place, and the title often went unread; the unwarping bent every poster, turned or
not. With it off the reader reads the poster as it is and every box is in the poster's own
frame. It is a constant, not a setting (`OCR_DOCUMENT_PREPROCESSOR` in `config/pipeline.py`,
`False`), so two coordinate frames never live side by side, and the run archive reports it as
`config.ocr.document_preprocessor`; an archive without that field was made by the reader
before the change. The reader opens three model folders under `data/models/paddlex/`
(detection, recognition, text-line orientation). An installation from before the change also
holds the preprocessor's two folders (`PP-LCNet_x1_0_doc_ori` and `UVDoc`); nothing opens them.

Three rules, each behind a switch, recover title-only posters the reader gets wrong. The first
and the third are on by default, the second off:

- **Smaller copies** (`OCR_SMALL_COPY_RETRY`). When every pass ends with no title found and the
  poster is rejected, the reader reads the whole poster again on copies at 60% and 40% of its
  size, made from the 500 px image, at the title recovery's confidence threshold
  (`OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD`). Large or letter-spaced titles that come back
  empty or as one stray letter at 500 px are often read on a smaller copy. The boxes are mapped
  back to the poster's own coordinates and merged with what was read before, and when the
  merged reads hold the title the poster is decided again by the same rules; otherwise it
  keeps its reason. A poster where a title was found, an accepted poster, and a poster with a
  format word never get these passes.
- **Title pieces** (`OCR_TITLE_PIECE_RULE`). When a poster with a title found is rejected for
  leftover text, a leftover box counts as part of the title when it sits with a box that has
  title evidence (on its line, or directly above or below it while overlapping it), its glyphs
  are about as tall as that box's and not far below the poster's tallest title box, three
  quarters of its letters are letters of the title, and it holds no more letters than the
  title does. Glyph height and letters together carry the rule: a studio mark or a credit
  line beside a title shares many of its letters but is set smaller, and a small subtitle
  line does not take in a tagline set at its own size. An accepted poster is never looked at
  again. The bounds are constants beside the rule, each saying what it was tuned on. The rule
  is off by default: on a blind sample, measured before the reader's document preprocessor
  was switched off, 72% of the posters it let through held only their title, against a bar of
  90% (actor names, character names, and studio marks set at a title line's size). With the
  reader fixed, 80% of a sample of what it would let through held only their title; the
  misses were of the same kinds. Set `OCR_TITLE_PIECE_RULE=true` to run it.
- **Second reads** (`OCR_SECOND_READ_RULE`). The passes read a big title more than once, and
  `_dedupe_boxes` drops a box only when another one has the same text. A second read that comes
  back as other text ("NATT" lying on the RIVER of WIND RIVER, read by the bottom strip; "si"
  and "ns" inside "signs") is not the title, so it was left over and rejected the poster. When
  a poster with a title found is rejected for leftover text, a leftover box that counts toward
  rejection is set aside as a second read when it was read by another pass than a box with
  title evidence, at least 75% of its own polygon lies inside that box's polygon, its glyphs
  are at least a fifth as tall as that box's, and the gate's classifier does not call it a
  studio mark or a director's credit; a box whose polygon is in a turned frame takes no part.
  Overlap is measured on the polygons, never on their bounding rectangles: the rectangle of a
  slanted title covers the credit line above it. Marks, credits, and names often lie inside a
  title box's slack, read by a strip while the title came from the whole poster; they are set
  much smaller than the title, which the height bound uses. A box set aside stops counting
  toward rejection and nothing else: it is not title evidence, so the title box, the title
  geometry, and the taste profile's title rows do not change, and it stays among the leftover
  boxes the ranking's `text_residual` feature counts. An accepted poster is never looked at
  again. The bounds were tuned on half of a labelled set drawn from what a loose form of the
  rule admits among the third blind evaluation's `text_heavy` rejections (133 posters in 57
  movies, labelled by eye) and measured on the other half: 42 of the 46 posters it let through
  there held only their title (91%, against a bar of 90%). On the session E5 labelled set it
  accepts six more title-only posters and rejects none that was accepted. Set
  `OCR_SECOND_READ_RULE=false` to switch it off.

With these three, the eight above, and the reader's rule for short finds off, each decision and
the OCR trace are what they were before them. With the second look on, a `fold_rescue` block says whether it ran and whether its
answer stands. With one of these three on, the trace says what happened: `passes_run` lists `small_60` and `small_40`
when they ran, a `small_copy_retry`, a `title_piece_rule`, and a `second_read_rule` block say
whether each rule ran and what it found, and every region carries `is_title_piece` with the
title-piece rule on and `is_second_read` with the second-read rule on. The run archive then
keeps every candidate's regions, accepted ones too, each with the pass that read it, whether
it counted as a piece of the title, and whether it was set aside as a second read.

**Custom profiles.** A built-in hands the gate only its mode (`{"mode": "title_only"}` or
`{"mode": "textless"}`), exactly as before custom profiles, so its decisions and traces are
unchanged; only a custom profile reaches the rules here. A custom profile hands its rules
(`{"mode": "custom", "rules": {...}}`), and `effective_gate_knobs` derives the knobs from them
alone: an element is allowed when its rule is `optional` or `required`, the title is required
when its rule is `required`, and the residual tolerances are the engine's own
(`OCR_MAX_RESIDUAL_BOXES`, `OCR_MAX_RESIDUAL_AREA_FRACTION`), as for the built-ins. Each
significant leftover box is classified (title, director, rating, studio, tagline, billing,
other) and the poster is rejected as `text_heavy` on the ones the profile does not allow;
then `has_title` (a title not allowed but found) and `no_title` (a required title not found)
as before.

- **Format marks are an element** under a custom profile: a leftover box with a word of
  `FORMAT_BLOCKLIST` is classified `format` (straight after the title and season checks), and
  when the rule allows format marks the `format_blocklist` rejection is skipped. With format
  marks not allowed a custom profile rejects as `format_blocklist`, as the built-ins do. Under
  a built-in the classifier never answers `format`, so no trace or region label changes.
- **Other text is an element**: a box classified `other` is allowed when the rule is
  `optional`; it cannot be required.
- **Required elements.** After those checks pass, each element other than the title whose
  rule is `required` must be read, or the poster is rejected as `missing_required`. An element
  is read when a leftover box is classified as it. The leftover boxes under the significance
  filter are classified for this too, without the position guesses, and count only by a
  pattern or a name (`PRESENCE_BY_PATTERN`: a rating mark, a format word, the director's
  credit, a studio, TMDB's tagline); a centred short box as a tagline or a bottom box as
  billing counts only when it is significant. Boxes under the filter still never reject a
  poster, apart from a format word. With nothing read at all a custom profile accepts only
  when it requires nothing; otherwise the reason is `no_text`.
- **The trace** of a custom profile's decision adds `required` (the elements other than the
  title that it requires) and `missing` (those not read), and its `allow_map` names `format`
  and `other`. A built-in's trace has neither.

The three added rules above work the same under every profile. The run page explains
`missing_required` under "Required text missing" and labels a `format` region "Format mark".

## Writing a poster

`artwork/deploy.py::write_poster` is the one path that writes a poster into a movie folder,
for a deploy and for a restore, in this order:

1. The folder comes from `PathMapper.to_local(movie.radarr_path)` every time; it must exist
   and is never created. The target is the file the poster file name setting names; a movie
   whose poster cannot be named is refused before anything is read. The target is confined
   to the movie roots through `fs/boundary.py`; a symbolic link, as the folder or as the
   poster, is refused.
2. The new bytes arrive validated: a deploy fetches the candidate's file at TMDB's `original`
   size (asked for as `.jpg`), through `fs/download_guard.py`, and decodes it fully off the
   event loop; it must be a JPEG of 500 to 10,000 px on each side, and it is never converted.
   A truncated file is refused even though the engine makes Pillow tolerate one. The fetched
   bytes are kept (`data/cache/deploys/<job id>.jpg`) until the job records its write, so a
   retry writes the same bytes. A restore reads its bytes from a verified backup, or has none
   when it puts back "no poster".
3. If the target already holds exactly the new bytes, nothing is written.
4. Whatever is in the way is backed up and the backup verified: content-addressed,
   `data/backups/posters/<movie id>/<sha256>.jpg`, written under a temporary name, synced,
   renamed, and read back. A backup already there with the right hash is kept; one with the
   wrong hash is an error.
5. What the write is about to do is kept beside the staged original,
   `data/cache/deploys/<job id>.json` (written under a temporary name and renamed): the movie,
   the new hash, and the previous poster's hash, origin, and backup. Then the new bytes go to a
   temporary file in the same folder, flushed and synced, and are renamed over the target (the
   replaced file's mode is kept; a new one gets 0644). A failure removes the temporary file.
6. The target is read back and its hash compared; if it differs, the previous poster is put
   back and the write fails loudly.
7. One transaction, under the sync's advisory lock so a sync in progress cannot overwrite the
   change with what it saw, updates the `artwork` row (origin, hash, size, and the
   modification time the file has now) and inserts the `deployments` row.

Every step is safe to repeat. A job that already wrote its `deployments` row is done. When
step 3 finds the new bytes in place because an earlier attempt renamed them and died, the
previous poster is the one that attempt's intent names, not the `artwork` row, which a sync may
have rewritten in between (it records what it finds: the new bytes, as the library's); its
backup must exist. The intent is removed once the write is recorded. A refusal no retry can
change (a poster that is a symbolic link or not a regular file, a movie folder that is
missing or a link, a path outside the roots) fails the job on its first attempt; a read-back
mismatch or an I/O error retries. When
the row and the newest deployment already describe the new bytes, nothing is added and the
result says the poster was already deployed; a deploy of the candidate already deployed does
not even fetch it again.

**The newest write request for a movie wins** (`jobs/handlers/poster_write.py`). A deploy or
a restore is always queued, except a request identical to the movie's newest write job (same
kind and payload) while that job is still queued, which is returned instead; requests for one
movie are queued one at a time under a transaction-level advisory lock. A deploy that feedback
asks for carries its event's id, so each act of feedback names its own deploy. When a write
job starts, first attempt or retry, and another write job of the same movie wins over it, it
succeeds with `skipped: Replaced by job N` and writes nothing, unless it already wrote its
row (it is done) or kept an intent (it may have renamed its file into place, so it records
that write first and the winner writes over it). Two write jobs still never run at once: the
class allows one.

**An owner's request always beats the deploy policy.** Every restore and every deploy the
owner asked for is the owner's; a deploy the policy queued is the policy's. An owner's job
steps aside only for a newer owner's job that is queued, running, or succeeded. A policy
deploy steps aside for any newer write job, and also for any owner's job of the movie,
whatever its id, that is queued or running, or that succeeded after the policy deploy was
queued. The worker runs the older job first, so when the owner picks and a run's policy deploy
is queued just after, the owner's job writes and the policy's then steps aside instead of
writing the engine's pick over it. A policy deploy queued after the owner's write had
finished (a later run's) still deploys under the policy.

**Restore** works on any deployment of a movie, not only the newest: restoring deployment N
backs up what is in the folder now, whatever it is, and puts back what was there before N
(from its backup, with its origin), or removes the poster when there was none, and records a
`restore` row naming N. Restoring the same deployment twice in a row writes nothing the
second time. A restore is itself a deployment, so it can be undone in turn.

**Deploy policy.** Nothing deploys by itself unless `DEPLOY_POLICY` says so. When a run
completes with a pick: `off` (the default) queues nothing; `missing` queues a deploy only when
the movie has no poster or its poster is the one the policy itself deployed last; `all` queues
one whatever is there. A deploy the policy queued accepts only the pick, and checks the policy
again when it runs: under `missing` the file in the folder must be absent, or be the file the
policy deployed last (the movie's newest deployment was initiated by `policy`, its
`new_sha256` is the file on disk, and the `artwork` row still says origin `marquee` with that
hash), or the job finishes as skipped and writes nothing. So a poster the owner chose in a
review (an owner's deploy), put back (a restore), replaced by hand, or already had is never
replaced by `missing`. A deploy the owner asks for
accepts any downloaded candidate of a completed run.

**The sync and Marquee's posters.** A poster row of origin `marquee` is kept, hashed again, or
deleted the way a library row is; when its bytes changed, the owner replaced it by hand, so it
becomes origin `library` with the new hash and the sync's report counts it. A sync never
touches `deployments`. `marquee taste seed --rescan` is refused once any deployment exists.

## Review and learning

The loop: a run picks (rank 1), the pick may be deployed, the owner reviews the run, and the
review changes the exemplars, which a rebuild turns into the next taste profile.

**Exemplars are records.** `marquee taste import-seed` makes each poster the seed staged
(`data/ml/seed/movies.json`, matched to its movie by Radarr id, or a format-1 record by IMDb
id, then by its folder) an active positive with source
`seed`, keeping a copy of the staged PNG in `data/ml/exemplars/<sha256>.png`, and registers the
profile file built from them as it is (a `taste_profiles` row, source `seed`, active, with a
copy in `data/ml/profiles/`). It writes nothing when an entry matches no movie or the profile
does not hold exactly the listed files. From then on, the profile is built from the records.

**Feedback** goes to a movie's latest completed run only, and each act is one
`preference_events` row (`marquee/taste/feedback.py`):

| Action | Chosen | Positive exemplar | Negative exemplars | Deploys (unless told not to) |
|---|---|---|---|---|
| `approval` | the run's pick | weight 0.75, only when the movie has no active positive | none | the pick |
| `override` | the candidate named | weight 1.0, replaces the active positive | none | that candidate |
| `rank` | first of the order | weight 1.0, replaces the active positive | each hated candidate ranked `FEEDBACK_HARD_NEGATIVE_RANK_MAX` (10) or better | first of the order |
| `reject` | none | none | the same, from every shown candidate when none is named | nothing |
| `select` | the candidate named, of an unranked run | weight 1.0, replaces the active positive | none | that candidate |
| `dismiss` | none, of an unranked run | none | none | nothing |
| `revoke` | (undoes one earlier event) | its exemplars are revoked, then what revoked events ended comes back, as far as the rules allow (below) | | nothing |

`select` and `dismiss` answer an unranked run only, and the four before them a ranked one
only. A `select` makes an exemplar as an `override` does, and its revoke takes it back; a
`dismiss` makes and ends none and queues no rebuild, nor does revoking it. Neither compares
posters, as nothing was ranked: such an event keeps no copy of what was shown, no profile, no
scorer, and no `blind`, and agreement and the residual's evidence leave it out
(`db/models/taste.py::about_taste`). `GET /api/feedback` lists every event that can make or end
an exemplar, so a `select` and its revoke but no `dismiss` (`about_training_posters`). A
`select` recorded before unranked choices were learned from stays without an exemplar.

An override that names the pick is recorded as an approval. A hated candidate whose bytes are
the movie's active positive ends that positive. A movie has at most one active positive (a new
one supersedes it) and 8 active negatives (a ninth ends the oldest, never one the same event
made). When one event hates more hard negatives than that, the best-ranked 8 become negatives
and the rest make nothing. Every exemplar that feedback ends records the event that ended it.
A revoke revokes the exemplars its event made; then a superseded exemplar of the movie whose
ending event is revoked is eligible again: the newest eligible positive becomes active if the
movie has none, and eligible negatives become active, newest first, up to 8. The revoke event
keeps the ids it brought back in its `context` (`reactivated`), so a replayed revoke answers
the same. Each new exemplar keeps a
copy of the candidate's 500 px file from the run folder, checked against its recorded hash. A
positive's `staged_name` is `<title> (<year>)<suffix>` from the movies table, with `/` replaced:
the trainer reads the title for OCR from it. An exemplar is active as soon as its event is
recorded, whatever happens to the deploy. A key already used returns the event it made and
changes nothing. A revoke leaves the library alone; restoring a deployment is how a poster is
put back. `marquee/jobs/review.py` records the feedback, queues the owner's deploy and, when
the exemplars' revision changed and a build could publish (below), a `taste_rebuild`, and commits
once. Then it deletes the
movie's older runs of the product loop, rows, candidates, and folders
(`artwork.runs.remove_superseded`): every run with a lower id than the answered one that is
not running and that no queued or running `poster_deploy` names (a deploy reads its
candidate and records its run). A masked run is never one. Events, deployments, and
evaluation results that named a deleted run keep their rows with a null link, and exemplars
keep their own image copies, so a revoke, a rebuild, the residual, and agreement read nothing
from the deleted run. A failure there is logged and never undoes the answer; retention's
`runs` rule deletes what is left. A revoke or a remove deletes nothing, and a deleted run
does not come back.

**The revision** is a SHA-256 over the active exemplars (polarity, image hash, weight to six
places, staged name), sorted: two sets that would build the same profile share it.

**A rebuild** (`taste_rebuild`, `marquee/jobs/handlers/taste_rebuild.py`) succeeds as skipped
when its revision is no longer the current one, or when the active profile already has it and
`force` is false. Otherwise it stages the active exemplars' kept images (each checked by its
hash) into `data/cache/taste-build/<job id>/positive/<staged_name>` and
`negative/<sha256>.<ext>`, and the GPU child runs `taste/trainer.py::rebuild_profile` on them
as it is, with both weight maps. Below `TASTE_SEEDING_MIN_POSTERS` (30) active
positives it succeeds as skipped: the current profile stays, and a first one is not built (no
profile file, and none ever registered; an answer then queues no rebuild at all, so the one that
makes the 30th queues the first). A registered profile whose file is gone is
built from any number of them, or its kept copy is put back. It refuses for good
when two active positives share a staged name. The new file must load and hold
exactly what was staged. Publishing: a copy in `data/ml/profiles/<sha256>.npz`, a marker in the
build folder, then a copy beside `TASTE_PROFILE_PATH`, synced and renamed over it, then one
transaction that makes the new `taste_profiles` row the active one. The file goes first: a
crash before the row leaves a complete profile in place that the doctor reports as not the
registered build, and the job's next attempt publishes the kept build without building again.
`TASTE_PROFILE_PATH` always holds a complete profile, the old one or the new one. The build
folder is then removed, and only the five newest profile copies, the seed's, and the active
one are kept. A run queued before a rebuild uses the profile that was in place when it
started; `poster_runs.profile_sha256` says which.

**Blind.** A run is blind when its movie had no positive exemplar in the profile it used (the
`taste_profiles` row with the run's `profile_sha256`), and "unknown" when that profile is not
registered. A movie's own exemplar makes its run pick the owner's earlier choice, so only blind
runs measure taste.

**Agreement** (`marquee/taste/agreement.py`) is counted over events that are not revoked, on
blind runs, the first such event of each run: agreed when the chosen file is the run's pick, in
the top 3 when the chosen candidate ranked 3 or better in the run (an exposed row's `rank`;
events from before M5c have only `baseline_rank`, which was the same then); a `reject` is
reviewed and neither.
Reviews of runs that were not blind, or unknown, are counted apart. Counts are always given
("3 of 4"), a percentage only from 10 reviews, in total and by profile and month.

**The residual** (`marquee/taste/residuals.py`) is a bounded correction to the weighted score,
learned from preference events only: the hand-picked seed posters never train it, so the blind
evaluation stays a clean measurement of it. Its life:

1. **Evidence.** `feedback.residual_events` gives every stored event in the shape the engine
   reads (a revoked event names the revoke that revoked it, and gives no pairs); the engine's
   `freeze_residual_evidence` fixes their order and digest, and `build_residual_pairs` turns
   them into pairs within a movie.
2. **Training**, at the end of every rebuild that published a profile (inside that job; a
   training that fails or raises never fails the rebuild, and the job's result says what it
   did) and by `marquee taste residual train`, one at a time under a transaction lock. The
   engine's `train_residual` gets the namespace `movies`, the scorer weights' signature, the
   active profile's SHA-256 and id, the evidence digest, `RESIDUAL_MIN_SUBJECTS` (25) and
   `RESIDUAL_MIN_PAIRS` (200), and the active artifact when there is one. It splits by movie,
   and activates only on a held-out improvement of 0.02 or more and never below the active
   artifact. Nothing here adds a gate or changes a threshold.
3. **Keeping.** Every training is a `residual_trainings` row. An activation saves the artifact
   under its SHA-256 in `data/ml/residuals/`, writing a pending record beside it first, then
   commits its row as the active one; the next training records a pending record a crash left
   behind. The five newest artifact files and the active one are kept.
4. **Binding.** An artifact is bound to the profile it was trained for: the transaction that
   registers another profile makes the active row inactive, and the engine would treat it as
   dormant anyway. Training straight after each rebuild is what keeps one active.
5. **Use.** Runs pass the active artifact to the engine (see [Runs](#runs)); a masked run
   passes the same artifact with the active profile's identity. The Settings page's Engine tab
   switches Learned correction between `Auto` and `Off` (`SCORER=weighted` is the environment
   default); no button or route trains or activates it directly.

**How the engine trains it** (`ml/residual.py::train_residual`). Scoring
(`score_residual_candidate`, at run time and in the held-out check) is the reference: a
candidate's correction is `weights · features + bias`, clamped at `delta_max` (0.75), then
multiplied by `alpha` (0.5) and added to the baseline's logit. The trainer trains exactly
that. It centres the features on the mean of the training partition's distinct candidates
(a candidate is one movie's one feature vector, counted once however many pairs it is in;
never the validation or test movies), and the artifact's bias, `-(weights · mean)`, carries
the centring into scoring. A pair's logit is the baseline's logit margin plus `alpha` times
the difference of the two clamped corrections, the weighted logistic loss is minimised from
zero weights, and a candidate whose correction is at the clamp passes no gradient. The
held-out check scores with the trained weights and bias. The report holds the weights' feature
names, the `bias`, `feature_means`, and each held-out partition's metrics, including
`clamped_share` (the share of candidates whose correction is at or beyond the clamp). An
owner who agrees with the baseline can get a lower held-out accuracy with a residual; the
activation rules refuse it. (Until M5d the trainer clamped the difference between a pair's
corrections instead, so with real feature values a trained residual changed nothing.)

**The baseline stays the weighted scorer's.** An event's `exposed` rows carry `baseline_rank`
and `baseline_score`, which the trainer reads as the weighted scorer's. For a run the residual
ranked they come from the archive's contributions (`baseline_score`) and the rank by that
score, not the run's own, or each training would learn from the one before; feedback on such a
run whose archive lacks them is refused. Each row also keeps the run's own `rank`.

### Jump start

From no taste profile to the first one, for a library that does not hold
`TASTE_SEEDING_MIN_POSTERS` (30) hand-picked posters: Marquee keeps unranked runs of random
movies ready, the owner chooses a poster for each, and the 30th builds the profile.
`marquee/taste/jump_start.py` holds the state, what the pages show, and the choice of movies;
`marquee/jobs/jump_start.py` starts, stops, and finishes it and queues its runs.

**State.** One `app_settings` row (`jump_start`, not a setting of the Settings page) holds what
cannot be worked out: `active`, `stopped`, or `complete` (no row: `off`), the owner's answer
about the library's posters, when it started, and the batches it queued. Everything else is
read each time: the target, the liked posters (active positives, whatever they came from),
the phase while active (`collecting`; `building` while a rebuild is queued or running with no
profile file; `ready` once the file exists), the movies it may still take, and the `problem`
that keeps it from going on by itself (the newest runs all failed, the library's posters were
not read, the profile was not built).

**Whose posters.** Marquee cannot tell the owner's choice from a file Radarr or a media server
wrote, so the pages ask once (`hand_picked`). Yes: the library's posters are read
(`taste_seed` with `{"build": false}`: staged and imported as the first exemplar records by the
seed's own code, with no profile built or registered), they count, and their movies are not
queued. With 30 or more a first start is refused, as the library is enough for the full seed. No:
they are never learned from, their movies may be queued, and the review page stops asking before
"Use this poster" replaces one. The answer holds after jump start has ended or was stopped. While
the library is being read, no run is queued and an answer that would change the exemplars is
refused.

**The queue** (`top_up`). Wanted in play, awaiting review or with a run queued or running, is
the number still missing plus 20%, rounded up: 36 at the start. When fewer are, the difference
is queued as one batch of movies drawn uniformly at random: movies that can be run, with no
completed run and no liked poster (and, with hand-picked posters, no library poster), those
never run before those whose runs failed or were canceled. It runs at the start, after an answer
or an undo, when a run completes or fails, when the library read or a rebuild ends, and after a
sync that succeeded; a canceled run is no reason for it, and once none is left the Review page
says so, with "Try again" (a start). When the newest five runs all failed, a failure queues no
replacement, and anything else queues one run to see whether runs work again.
One advisory lock covers every change of state and every top-up, so two at once queue once; a
top-up never fails or undoes what it followed.

**While it is active** Run type is locked to Unranked until the profile exists, and runs of new
movies are paused. Runs started by hand are not limited, and their choices count.

**The end.** The answer that makes the 30th liked poster queues the first build, ahead of queued
runs. Then the owner chooses the run type, on the Review page or in Settings, and the state
becomes `complete`; nothing switches by itself. Stopping before that cancels the queued runs and
a queued library read; what is running finishes, the runs awaiting review stay, and later choices
still count and still build the profile at 30. Starting again goes on from there. An update
starts nothing: an installation with no profile is offered it on the Taste page.

### Blind evaluation

A blind evaluation measures where the owner's poster lands when the pipeline runs without it.

**A masked run** is a run of one movie against the active profile with every active exemplar of
that movie left out, positives and negatives. The mask is a derived profile file
(`marquee/taste/blind.py`): the GPU child copies the active profile's kept file without the
movie's rows (every per-exemplar array, from a list of the arrays the trainer writes, refusing
one it does not know), recomputes the centroid with the trainer's `compute_centroid`, keeps it
at `data/cache/blind-profiles/<profile sha256>-<movie id>.npz` while the run lasts, and deletes
it whatever happens. The unchanged taste store loads it. The other exemplars' DINO self-kNN
values and calibration samples stay as built, an accepted approximation. The run's
`profile_sha256` is the active profile's.

**A masked run is never part of the product loop.** One condition,
`db/models/run.py::in_product_loop`, decides what "the movie's latest run" means: the review
queue, the run feedback goes to, the Library pages' latest run and has-run filter, `never-run`
batches, and the runs list (by default) use it. Feedback on a masked run and a deploy from one
are refused with the reason, and the deploy policy never acts on one. It can be opened by id,
read-only, and its candidates' images are served. `feedback.blind_for` says a masked run is
blind. A movie keeps only its newest masked run: when one completes, the movie's older masked
runs are deleted, rows and folders; a normal run is never touched.

**Queueing.** `POST /api/taste/evaluations` and `marquee taste evaluate` queue one batch of
`poster_run_masked` jobs: every movie a run accepts that has an active positive exemplar, or the
movies named. One evaluation at a time (409 while one runs), and none while a rebuild is due:
the mask names the movie's rows of the profile by the active exemplars, so they must agree.

**The match.** The owner's choice for a movie is its active positive exemplar. When the
exemplar has a TMDB file name (feedback exemplars do) and the run has that candidate, that is
the match (a candidate removed as a duplicate leads to the one kept). Otherwise the exemplar's
row in the profile is compared with each candidate's CLIP embedding from the embedding cache
(keyed by model and the file's SHA-256; nothing loads a model), and the closest candidate is
the match when its cosine is at least `EVAL_MATCH_MIN_COSINE` (0.95). A candidate rejected
before the style stage has no embedding and is counted, not guessed.

**The outcome** of each movie, written by its masked run's job: `ranked` (rank, of how many,
and card, where cards are design stacks in the order the Review page shows them; whether the
pick is that exact candidate and whether it is the same design), `gated` (the stage and
reason), `not_offered` (the closest candidate's cosine is kept), or `failed` (the run did not
complete, or it ran against another profile than the evaluation names: a review answered while
an evaluation runs queues a rebuild, and runs that start after it publishes measure the new
profile; such a result says "the taste profile changed while the evaluation ran"). **The summary** is computed from the rows whenever asked, for seed exemplars (the
headline: posters the owner picked by hand with nothing shown first), feedback exemplars, and
both: evaluated, ranked, gated by stage and reason, not offered, failed, and over the ranked:
exact, same design, first 3 and first 5 cards, the median card, and the mean reciprocal card.
A cancelled batch's runs that never ran are counted as not run.

### The taste map

The posters the taste profile is built from, laid out by likeness in 2D and in 3D, on the
page `/taste/map`. It only reads: nothing about what Marquee decides depends on it.

**The layout** (`marquee/taste/map.py`) takes the profile's liked embeddings and its disliked
ones, stacked and L2-normalised. Fewer than 5 rows make no map; 5 to 19 are laid out by PCA
(SVD, each component's sign fixed); from 20, UMAP (`n_neighbors=min(15, n-1)`,
`min_dist=0.1`, cosine, `random_state=42`), falling back to PCA, with the reason recorded, if
the fit raises or gives a value that is not finite. 2D and 3D are fitted separately, each
centred and scaled to a largest coordinate of 1; the 3D is then turned (orthogonal
Procrustes, rotation and mirror) and scaled so its first two axes sit on the 2D as closely as
they can, and its depth's sign follows the previous map (else the row deepest from the screen
is put in front), so the 2D/3D switch on the page is one smooth move and the same input never
comes out mirrored. When at least half the rows are in the previous map, the 2D fit starts
from the previous positions (a new row at the mean of its five nearest placed rows), with a
gentler optimisation than a fresh fit (learning rate 0.05, 100 epochs, so it does not re-flow
the start: on the real profile a rebuild adding 8 posters moves the 2D a median 0.06 of its
width, against 0.17 at UMAP's defaults, and stays as accurate as a fresh fit), and the result
is turned to face the previous map. Groups, from 12 rows: Ward linkage
(`AgglomerativeClustering`), `k = min(8, max(3, round(sqrt(n / 2))))`, every row in one,
numbered by size. Each row also gets its eight nearest rows by cosine. The same input gives
byte-identical output in two processes; anything not finite fails the build.

**The file** is `data/cache/taste-map/<profile sha256>.npz`, written atomically through
`marquee/ml/artifact_codec.py` (kind `taste_map`) and never pickled: a format number, the
profile's hash and model, when and how it was built (and from which earlier map), and per row
the poster's hash (liked rows) or the profile's name for it (disliked rows), liked or not,
both positions, the group, the nearest rows and their similarities, and `darkness`,
`global_colorfulness`, `aesthetic`, and `face_count` from the profile's calibration (NaN where
a row has none). A file of another format or model reads as no map.

**The job** (`taste_map`, `marquee/jobs/handlers/taste_map.py`) builds the active profile's map;
a payload naming another profile is skipped as superseded, and one whose map exists as up to
date unless it says `fresh` (which also means "do not start from the previous map"). A
profile with fewer than 5 posters is skipped. The fit runs in a short-lived process of its own
(spawned; never the worker's process or the GPU child), which points numba's compile cache at
`data/cache/numba/` (`NUMBA_CACHE_DIR`; the image's package folder is read-only) before UMAP is
imported. The worker waits for it without blocking its loop; a cancel or a timeout kills it
and removes anything half written, and a process that dies fails the attempt with how it
died. Afterwards the job keeps the active profile's map and the newest one other. A taste
rebuild queues it once its profile is published; a failure to queue never fails the rebuild.

**The read** (`marquee/taste/map_view.py`, `GET /api/taste/map`) serves the active profile's
map, or the newest older one with `current: false` while a new one is built. Rows are tied to
exemplars by hash (liked) and by kept file name (disliked), as the mask in `blind.py` names
them, preferring an active exemplar, never by a title read from a file name; a row tied to
nothing is left out and counted. Titles, years, genres, and where each movie's hand pick
landed in the newest succeeded blind evaluation are joined from the database on every read. A
group's name comes from its liked members' two most common first genres.

**The page** draws the map on a canvas of its own, with no chart or 3D library
(`frontend/src/lib/features/taste/map/`). `camera.ts` is the camera as plain data and pure
functions: one camera for both views, 2D being the scene face-on without perspective; it moves
only on the owner's gesture (drag moves in 2D and turns in 3D with the tilt stopping short of
the poles, Shift-, right- or two-finger drag moves, the wheel or a pinch zooms at the pointer,
a double-click centres on a poster, arrow keys, `+`, `-`, `0`), the 2D/3D switch (one
animated move), Reset view, Find a poster, or a click on a nearest poster; zoom has a floor and
a ceiling and the centre stays within a fifth of the cloud's box. `colour.ts` is the colour
settings as one table and one function, `colourise`, which decides every point's class and
colour; the canvas and the legend read only what it returns. Genre, where it landed (the Taste
page's labels and colours, from `evaluation.ts`), decade, group, where it came from, and four
measured values (five equal-width bins between the 5th and 95th percentiles); a value's
colour is decided from all the points, a missing value is its own hollow class, and a setting
with nothing to show stays in the menu, disabled, with its reason. The colours are tokens in
`app.css` (`--map-*`, `--land-*`), each at least 3:1 against the map's background in both
themes. Zoomed in, posters are drawn as their thumbnails (loaded only on screen, six at a
time, at most 400 kept); disliked posters are diamonds. It draws only when something changed.

## Database dumps

`marquee/maintenance/dumps.py`. A dump is `pg_dump`'s custom format of the whole database,
in `backups/db/` under the data folder: `marquee-<UTC time>-<revision>.dump` from the
`db_backup` schedule, `manual-<UTC time>-<revision>.dump` from "Back up now" and `marquee db
backup`, and
`pre-restore-<UTC time>.dump` from a restore. The tools come from PostgreSQL's own apt
repository in the image (see [Container image](#container-image)); before every dump and
restore the code checks that each is the server's major version or newer and says which is
not. The connection reaches each tool through libpq's environment (`PGPASSWORD` among it),
never its arguments, and nothing else of the process's environment is handed on; whatever a
tool prints is scrubbed of every secret, connection-string credentials, and `password=`
words before it is shown or logged.

A dump is written under a temporary name in the same folder (mode 600; the folder is 700),
read back with `pg_restore --list`, and only then renamed into place; a dump that fails or
does not read back leaves nothing. The job keeps the newest `DB_BACKUP_KEEP` scheduled dumps,
a restore the newest three pre-restore dumps, and manual dumps are never deleted.

**Restore** is a command only, never a job or a route. It refuses unless `--yes` is given,
the file reads as a dump of a schema revision this code knows, no worker holds the queue's
lock, and no other session is connected to the database. In the container the `marquee`
wrapper sees to the last two: for `db restore … --yes` it stops the `web`, `api`, and
`worker` services, runs the command, and starts them again whatever came of it; meanwhile
the health check, which would open a connection of its own, only says that a restore is in
progress. It dumps the database as it is
first (skipped when it has no tables), checked like any dump. Then `pg_restore` writes the
whole dump out as one SQL script to a private temporary file and must succeed, and `psql
--single-transaction` runs, in one transaction, a block that drops every table, view, and
sequence in the `public` schema followed by that script; any error rolls it all back.
(Streaming one tool into the other would let `psql` commit a partial restore when
`pg_restore` stopped part way at the end of a statement; dropping the schema's objects
first means a newer migration's tables do not survive a restore of an older dump.) When the
dump's revision is older than the newest migration, the restore then upgrades the schema.

## Retention

`marquee/maintenance/retention.py`, run by the `retention` job and `marquee retention`. One
pass plans what each rule would delete and, unless it is a dry run, deletes exactly that,
checking each item again just before it goes.

| Rule | Deletes |
|---|---|
| jobs | A top-level job finished more than `RETENTION_DAYS` ago, with its children and their events (they cascade). Never a queued or running job, a batch with a child that is not old enough, a job an evaluation names or its children (the evaluation's state and the Taste page's headline are read from them), or a schedule's `last_job_id` |
| runs | A run (row, candidates, folder, through `artwork.runs.delete_runs`). In the product loop: a run an answer replaced (`artwork.runs.superseded_by_answer`: not running, a lower id than a run of the same movie with an answer, and no queued or running `poster_deploy` names one of its candidates), at any age; the answer deletes these itself, and this sweeps what it could not. A masked run: older than `RETENTION_DAYS` (by `finished_at`, else `started_at`), not running, and not a run of the newest evaluation or the newest that succeeded. A deployment's, event's, or result's link to a deleted run becomes null; the row stays |
| run_copies | The stage folders (`artwork.runs.STAGE_FOLDERS`) in the folder of any run with a row, masked ones included, that is not running and that `runs` does not delete whole in the same pass. No age wait: the run job deletes them itself, and this sweeps a failed, cancelled, or interrupted run, or one made by older code. Rows stay |
| run_slim | `large/` in the folder of a run of the product loop that is not running, whose newest answer (a preference event on it that is not a revoke) was recorded more than `RUN_SLIM_DAYS` (30) days ago, and that `runs` does not delete whole. A run with no answer keeps `large/` at any age; a masked run has none. The run's downloads, archive, and log stay, so its page and evidence still answer; only `large_image_url` becomes null. Rows, candidates, answers, and deployments stay |
| run_folders | A folder in `runs/` that no `poster_runs.run_folder` names, untouched for 7 days |
| thumbnails, embeddings | A file in `cache/thumbs/` untouched for 30 days; in `cache/embeddings/`, for `RETENTION_DAYS` |
| leftovers | Anything in `cache/deploys/`, `cache/blind-profiles/`, `cache/taste-build/`, `cache/sources/` (a run's fetched fanart.tv and Mediux files), a dump's or restore's temporary file in `backups/db/`, and a `.part` file in `ml/profiles/` or `ml/residuals/`, untouched for 24 hours and owned by no queued or running job (by the job id in its name where there is one, else by kind). A residual's `.pending-<sha256>.json` goes only once a `residual_trainings` row records that artifact; until then the next rebuild reads it, so it is kept and the report says so |
| profiles, residuals | A copy in `ml/profiles/` or `ml/residuals/` that is not the active one, not among the newest 20 rows, and (profiles) not the seed's, or (residuals) not named by a pending record. Rows stay |
| deployed_backups | A folder in `backups/deployed/<movie id>/` whose movie was retired in Radarr more than 30 days ago, or that names no movie in the database and has been untouched for 30 days |
| notifications | Notification outbox rows finished (sent, failed, or dropped) more than 30 days ago |

A pass runs `runs` before `run_copies` and `run_slim`, so a run that goes whole is listed once.
Each `run_copies` and `run_slim` item is a path relative to the data folder
(`runs/<folder>/ranked`, `runs/<folder>/large`); just before it goes, its run must still have
a row that meets the rule, and the path must not be a link (a link is said in the report's
kept notes). `run_folders` only looks at folders no row names, so it never meets theirs.

"Untouched" is the modification time; for a folder, the newest of anything in it. Never
deleted: `backups/posters/`, deployments, preference events, exemplars and their images,
evaluations and results, `ml/seed/`, models, the kernel cache, the taste maps
(`cache/taste-map/`, which the map job keeps to two) and numba's compile cache
(`cache/numba/`), dumps, anything outside the data folder, and anything in it the rules do not name. Every file deletion goes through
`marquee/fs/boundary.py` with the data folder as its root (run folders with the runs folder
as theirs), so nothing outside it, and no symbolic link, is followed. The pass refuses to run
when the data folder is inside a movie root or a movie root is inside it. The job's result
holds counts, rows, and bytes per rule; paths are logged at DEBUG only. The schedule waits
one whole interval after it is first seen.

## The HTTP API

`marquee/api/app.py` builds the app; its lifespan creates the database engine and disposes
of it. `marquee api` serves it under uvicorn.

| Route | Key | Answers |
|---|---|---|
| `GET /health/live` | no | the process is up |
| `GET /health/ready` | no | the database answers and its schema is the newest migration; 503 otherwise |
| `GET /api/auth/state` | no | `{required, valid, account_exists, setup_complete}`: whether `/api` needs a credential, whether the one presented is valid, whether the account exists, and whether setup is finished; what the web server asks before it sends a page |
| `POST /api/auth/sessions` | no | `{username, password}`: 201 with a session token, shown once; 401 for a wrong pair; 409 while no account exists; 429 while the address must wait |
| `DELETE /api/auth/sessions/current` | yes | ends the caller's session |
| `GET /api/auth/api-key` / `POST /api/auth/api-key/regenerate` | yes | the API key, or a new one (every other session ends); a credential is needed even in developer mode |
| `GET /api/setup/checks` | until the account exists, no | the Welcome page's system check: database, worker, model files, processor, library mount; looks only |
| `POST /api/setup/account` | see answer | `{username, password}`: makes the administrator account and answers a session, 201. No credential on a fresh installation; on one set up before accounts existed, the API key or a session (401 "Enter the API key" without). 409 once an account exists (counted as a wrong key); 422 for a username or password the account refuses |
| `GET /api/setup/state` | yes | `{complete, completed_at, missing}`: what setup still needs, of the account, a stored Radarr connection, library folders, and a stored TMDB connection |
| `POST /api/setup/complete` | yes | finishes setup; 409 naming what is missing; again changes nothing |
| `GET /api/account` | yes | the username and when the password last changed; 404 with no account |
| `PUT /api/account` | yes | `{username}`: another username; sessions stay |
| `PUT /api/account/password` | yes | `{current_password, new_password}`: changes the password and ends every other session; 401 for a wrong current password, counted with the wrong passwords |
| `GET /api/movies` | yes | one page of movies with a file (`include_unavailable` adds the ones Radarr wants), with `q` (case-insensitive title search), `has_poster`, `origin` (`library` or `marquee`: whose poster it is), `has_run` (any run record), `awaiting_review` (in the review queue), `text_settings=custom` (an override profile or additional text), `sort` (`title`, `year`, `added`), `order` (`asc` or `desc`), `page`, and `page_size` (1 to 200). A movie's `poster` carries `version`, the first 12 hex of its hash, and `has_text_settings` says whether it has its own text settings |
| `GET /api/movies/{id}/text-settings` | yes | the movie's override profile id (or null) and additional text, the profile its runs use (`effective`) and the active one, and its run awaiting review: `state` (`none`, `current`, `stale`: sorted with another policy and can be re-sorted, `rerun_required` with the `reason`), `run_id`, and the profile it is sorted with. 404 for an unknown movie |
| `PUT /api/movies/{id}/text-settings` | yes | `{profile_id, extra_allowed}`: stores both and re-sorts the run awaiting review when it is stale; answers what `GET` answers with `result` (`resorted`, `rerun_required`, `nothing`) and the ranked counts before and after. 404 for an unknown movie; 422 for an unknown profile or a bad phrase |
| `GET /api/movies/{id}` | yes | one movie; 404 when absent or retired |
| `GET /api/movies/{id}/poster` | yes | the poster file, with its SHA-256 as the ETag; 404 when there is no poster row or the file is gone or changed. With `width` (160, 320, or 640; 422 otherwise) a JPEG thumbnail, never enlarged, ETag `"<sha256>-<width>"`, made once from the library file (whose bytes must hash to the row's) and kept in `data/cache/thumbs/`; 409 when the poster does not decode. With `v` equal to the poster's current `version`, the answer is `private, max-age=31536000, immutable`; otherwise `private, no-cache` |
| `GET /api/jobs` | yes | one page of jobs, newest first unless `order` says otherwise, with `state` and `kind` filters (each may be given more than once: any of them), `parent_id`, `top_level` (leave out every job with a parent), `q` (jobs about a movie whose title contains it, case ignored), `order` (`newest`, by job id descending, the default; or `oldest`, ascending; anything else is a 422), and paging as for movies. Every job answer, here and wherever a route returns a job, carries `subject`: the movie its payload names (id, title, year), or null; `children`: a batch parent's children by state and in all (null for any other job); `dismissed_at`; and `counts_as_issue`. A page's movies, children counts, and issue flags are one query each |
| `GET /api/jobs/summary` | yes | the Activity page's counts, in the IANA time zone `tz` (unknown or missing: UTC): top-level jobs in all, queued or running, and failed; jobs and failed jobs created in the last 24 hours; for each kind with at least five succeeded jobs, the median duration of its newest twenty; and jobs and failed jobs per local day over the last fourteen days, oldest first. Batch parents are left out of all but the first three counts |
| `GET /api/jobs/events` | yes | events of every job after the event id `after`, oldest first (`limit` 1 to 500), and the cursor for the next poll; `tail=true` returns an empty `items` list with `next_after` set to the latest event id |
| `GET /api/jobs/{id}` | yes | one job; 404 when absent |
| `GET /api/jobs/{id}/events` | yes | one job's events, oldest first |
| `POST /api/jobs/{id}/cancel` | yes | cancels a queued job, or asks a running one to stop; 409 for a finished job |
| `POST /api/jobs/{id}/retry` | yes | queues a failed or cancelled job again, clearing a dismissal; 409 otherwise |
| `POST /api/jobs/{id}/dismiss` | yes | sets a failed job aside, so it no longer counts as an issue, and writes a `dismissed` event; a job already dismissed answers 200 unchanged; 404 for no such job, 409 for a job that is not failed |
| `POST /api/sync` | yes | queues a library sync: 202 with the new job, or 200 with the one already queued or running |
| `GET /api/worker` | yes | whether a worker is running, and how many jobs are queued, running, and failed; its `state` (`running`, `standby`, `offline`); its GPU (`loaded` or `asleep`, null while offline) and since when; the running jobs, batch parents left out; and the open issues (see [Jobs](#jobs)), at most twenty, with the total |
| `POST /api/movies/{id}/run` | yes | queues a run of the movie: 202 with the job, 200 with the run already queued or running; 409 when the movie cannot be run, or, with the code `no_taste_profile`, when there is no taste profile and the run type is ranked |
| `GET /api/runs/batch/preview` | yes | `scope` (`never-run`, `no-poster`, `needs-poster`, `all`): count of eligible movies without queueing |
| `POST /api/runs/batch` | yes | `{"scope": "never-run"\|"no-poster"\|"needs-poster"\|"all", "limit": N}` or `{"movie_ids": [...], "rerun": true}` (`rerun` only names the batch "Rerun all"): 202 with the batch's parent job and how many runs were queued (a movie whose run is already queued or running is left out; with none left, `queued` is 0 and the batch has already succeeded, and the page says that nothing new was queued); 422 names movies that cannot be run; 409 `no_taste_profile` with no taste profile while the run type is ranked |
| `GET /api/runs` | yes | one page of runs, newest first, with `movie_id`, `state`, and `masked` (`false` by default, `true`, `any`) filters |
| `GET /api/runs/{id}` | yes | one run and its candidates, ranked ones first, whether it was blind, whether it is reviewed, whether it is masked, and the residual training that ranked it. `run_type` says whether it is ranked or unranked; an unranked run's posters come by design and place, in the group `shown`, each with its `size` at its source. A ranked candidate carries `score_parts`, what its score is made of: each feature's `contribution` (they sum to the score) and its `value` from 0 to 1, read from the run archive on each request and null when the archive is gone. In a run the residual ranked, the parts are the weighted scorer's and one more, `residual`, holds what the residual changed. `large_image_url` is set when the run's folder holds a large copy of the candidate. `extra_allowed` is the additional text the run is sorted with, and `policy_changed` says whether its movie's policy has changed since (never for a masked run or a run from before) |
| `GET /api/runs/{id}/candidates/{candidate_id}/image` | yes | the 500 px file the run downloaded, confined to the runs directory and checked against its recorded hash (the ETag) |
| `GET /api/runs/{id}/candidates/{candidate_id}/image/large` | yes | the large copy the run kept of a ranked candidate (a JPEG up to 1500 px wide), confined to the run folder's `large` folder; 404 when the run kept none |
| `POST /api/runs/{id}/candidates/{candidate_id}/large` | yes | fetches the large copy of a poster an unranked run shows from its source, keeps it, and answers `{large_image_url}` once it is there (at once when it already is); 409 for a ranked run, a poster the run does not show, or one the source did not send |
| `GET /api/runs/{id}/candidates/{candidate_id}/evidence` | yes | structured gate/OCR evidence for one candidate (reason, key-value lines, detected text regions and polygons, title area, missing fields), read from the run archive; 409 for an unranked run |
| `POST /api/runs/{id}/deploy` | yes | `{"candidate_id": N}` optional (the pick by default): queues the owner's deploy, 202; 200 with the job when the same request is the movie's newest write and still queued; 409 when the candidate cannot be deployed |
| `GET /api/deployments` | yes | one page of deployments, newest first, with a `movie_id` filter; each row includes `backup_image_url` when a backup exists |
| `GET /api/deployments/{id}/backup` | yes | the backed-up previous poster image for a deployment, SHA-256 verified against `previous_sha256`, with optional `width` (160, 320, 640) thumbnail caching and ETag / 304; 404 when no backup exists |
| `POST /api/deployments/{id}/restore` | yes | queues a restore of any deployment, 202; 200 with the job when the same request is the movie's newest write and still queued |
| `POST /api/runs/{id}/resort` | yes | re-sorts the movie's run awaiting review with its policy now, from the run's record; `{run_id, ranked_before, ranked_after, large_job_id}`. 404 for an unknown run; 409 with the reason when it cannot be re-sorted |
| `GET /api/review/text-profile` | yes | the active profile (`{id, name}`) and how many movies awaiting review follow it and are sorted with another policy |
| `POST /api/review/text-profile/apply` | yes | re-sorts each of those runs that can be and queues one batch of runs for the rest; `{resorted, queued, batch_job_id}`. Movies with an override are left alone |
| `GET /api/review` | yes | movies whose latest completed run has no feedback that stands, the one that finished first at the top, each with `ranked`, `designs`, the movie's `poster`, `pick_image_url`, and `design_image_urls` (up to 6 top design representative URLs in rank order), plus `running` and `queued`, the movies with a run in progress or waiting (left out of the list until it ends); each names its `run_type`, and for an unranked run `posters` is how many it shows, `ranked` is null, and the designs are its first ones |
| `GET /api/review/summary` | yes | `{awaiting, running, queued}`: how many runs the list holds and the same two counts, without the list |
| `POST /api/runs/{id}/feedback` | yes | `{"action", "candidate_id", "order", "hated", "shown", "deploy" (default true), "idempotency_key" (required)}`: 201 with the event, the exemplar changes, and the job ids; 200 with the same body when the key was used before; 404 for an unknown run or candidate; 409 with the reason when refused; 422 for a malformed body |
| `GET /api/runs/{id}/feedback` | yes | the run's events and the revokes of them |
| `GET /api/feedback` | yes | every act of feedback that can make or end a training poster (all but a dismissal), revokes included, newest first and paged, with an optional `movie_id`; each with its movie's title and year, how many candidates were shown (not the copy itself), and `revoked_by` |
| `POST /api/feedback/{id}/revoke` | yes | revokes one event: 201, or 200 when it was revoked under the same key; 409 when it is a revoke or already revoked |
| `GET /api/taste` | yes | what `marquee taste status` prints, and the blind evaluation's headline: the latest evaluation that succeeded, the one that succeeded before it, and one running (a cancelled or failed one is neither; it stays in the list and on its own page) |
| `POST /api/taste/evaluations` | yes | `{"movie_ids", "limit"}`, both optional: queues a blind evaluation, 202 with it and its batch job; 409 while one runs or when a rebuild is due; 422 names movies that cannot be evaluated |
| `GET /api/taste/evaluations` | yes | evaluations, newest first and paged, each with its state, progress, and summary |
| `GET /api/taste/evaluations/{id}` | yes | one evaluation and its summary |
| `GET /api/taste/evaluations/{id}/results` | yes | one page of its results by title, with `outcome` and `source` filters; each with the movie's title and year, the exemplar's image URL, and the match's and the pick's image URLs while their run exists |
| `GET /api/taste/seed/preview` | yes | read-only: `{posters, movie_ids, staged, exemplars, refusal, job}`: how many recorded library posters a first seed would read (and the movies, by Radarr's path), the staged set's size when one is on disk, the active exemplars, why a seed cannot run (the command's refusals, missing model files, no movies, no recorded poster, folders not set), and the newest `taste_seed` job |
| `POST /api/taste/seed` | yes | queues the `taste_seed` job, 202; 200 with the one queued or running; 409 with the preview's refusal |
| `GET /api/jump-start` | yes | where [jump start](#jump-start) stands: `state`, `phase`, `target`, `liked`, `movies`, `available`, `hand_picked`, `library_posters`, `reading`, `locked`, and `problem` (`{kind, text}`, or null) |
| `POST /api/jump-start/start` | yes | `{"hand_picked": true\|false\|null}`: starts it, or goes on with one that was stopped, and answers the status; safe to repeat. 409 with no synced library, with a taste profile, or, at the first start, when the hand-picked posters cannot be read or are enough on their own; 422 when the library holds posters and the question was never answered |
| `POST /api/jump-start/stop` | yes | stops it and cancels what it queued; 409 when it is not active or a profile exists |
| `POST /api/jump-start/finish` | yes | `{"run_type": "ranked"\|"unranked"}`: saves the run type and ends it; 409 before the profile is built or when it is not active |
| `POST /api/taste/rebuild` | yes | `{"force": bool}` optional: queues a rebuild, 202; 200 with the one already queued |
| `GET /api/taste/exemplars` | yes | one page of exemplars, newest first, with `movie_id`, repeatable `movie_ids`, `state`, `polarity`, and `source` (`seed` or `feedback`) filters and `q`, a case-insensitive search in the movie's title (at most 100 characters, `%`, `_`, and `\` matched literally; `total` counts the filtered rows); each with its movie's title and year, `updated_at`, and `ended_by_event_id` |
| `POST /api/taste/exemplars/{id}/remove` | yes | stops learning from an active exemplar (records a `remove` event, marks the exemplar `removed`, queues a `taste_rebuild`), idempotent by `idempotency_key`; 409 if inactive or removing would drop below `TASTE_SEEDING_MIN_POSTERS` |
| `GET /api/taste/exemplars/{id}/image` | yes | the kept image, checked against its hash (the ETag). With `width` (160, 320, or 640; 422 otherwise) a JPEG thumbnail, never enlarged, ETag `"<sha256>-<width>"`, made once from the kept image (read through the store's confined path, its bytes hashing to the row's) and kept in `data/cache/thumbs/`, as the poster route does; 409 when the kept image does not decode |
| `GET /api/taste/map` | yes | the taste map (see [The taste map](#the-taste-map)): `state` (`ready`, `none`, `too_few`, `no_profile`), `current`, the newest map job while it is queued or running or when it failed after the map shown, the method, when it was built, the profile, the rows tied to no exemplar, every point (exemplar, movie, title, year, genres, liked or disliked, source, image URL, 2D and 3D positions, group, four measured values, the eight nearest by exemplar id, where the movie's hand pick landed), the groups with names, and the evaluation the landings come from. It only reads. An `ETag` over the whole answer, 304 to a match, `Cache-Control: private, no-cache` |
| `POST /api/taste/map` | yes | `{"fresh": bool}` optional: queues a build of the active profile's map, 202 with the job; 200 with the one already queued or running; 409 with no active profile or fewer than 5 posters |
| `GET /api/system` | yes | what this installation is and how it is set (below) |
| `GET /api/settings` | yes | the eight editable values in effect (`values`), and for each schedule (`library_sync`, `db_backup`, `retention`) its setting, interval, next due time (null while off), and newest job (id, state, created and finished times) |
| `GET /api/settings/engine` | yes | the engine values in effect and the code's defaults, whether the newest succeeded blind evaluation measured them, its id and headline (top pick, first 3, first 5, of how many), and the learned correction's progress (movies answered, needed) |
| `PUT /api/settings/engine` | yes | any subset of the engine values; all or nothing (422 on an unknown key, a bad value, or a minimum with a strong taste match above the plain one); answers what `GET` answers. Applies to runs started after it; starts nothing |
| `POST /api/settings/engine/estimate` | yes | all eleven weights in; the newest succeeded evaluation's three figures with them and with the code's defaults, and how many hand picks were missing. Writes nothing; 409 when no evaluation can be used |
| `GET /api/text-profiles` | yes | every text profile (id, key, name, builtin, active, its rules as a full element-to-rule map, its own measured reliability or null, and `movies`, how many movies override with it; the built-ins first, then the custom ones by name) and every element (key, the rules it takes, its measured reliability or null); a reliability is `{fit, sample}` |
| `POST /api/text-profiles` | yes | `{name, rules}`: a new custom profile, not active; 201 with it. 422 for an unknown element or rule, `other` required, or a bad name (1 to 64 characters after trimming); 409 for a name in use, case ignored |
| `PUT /api/text-profiles/{id}` | yes | a new `name`, new `rules`, or both; answers the profile. 404 for an unknown id; 409 for a built-in or a name in use; 422 as for a new one |
| `DELETE /api/text-profiles/{id}` | yes | 204; movies that override with it return to the active profile. 404 for an unknown id; 409 for a built-in or the active profile |
| `POST /api/text-profiles/{id}/activate` | yes | makes it the active one, for runs started after; answers what `GET` answers. 404 for an unknown id |
| `GET /api/notifications` | yes | the seven switches and their defaults; for the webhook whether an address is set, its last four characters, whether it can be decrypted, and the last attempt's time and outcome; one sample message an event (the tab's preview) |
| `PUT /api/notifications/events` | yes | any subset of the switches, all or nothing |
| `POST /api/notifications/targets/{kind}/test` | yes | sends one test message to the typed address, or to the stored one when none is given; its outcome in words. 422 for a wrong shape, 409 with none set, 429 within 5 s of the last test of that kind |
| `PUT /api/notifications/targets/{kind}` | yes | stores the address, encrypted, after checking its shape again; sends nothing |
| `DELETE /api/notifications/targets/{kind}` | yes | forgets the address and its messages; 404 when none is set |
| `GET /api/health/check` | yes | the last health check: when it started and ended, whether it runs, its rows (check, plain name, state, a line for a problem), and "passed of total"; none before the first |
| `POST /api/health/check` | yes | starts one (202), or answers the running one (200): the API's 16 checks here, the four that touch CUDA as a `health_check` job in the worker |
| `GET /api/settings/poster-name` | yes | one present movie's file name as Radarr reports it (for the poster file name's example; null when none has a file), and how many posters are recorded |
| `PUT /api/settings` | yes | any subset of the eight; all or nothing (422 on an unknown key or a bad value, with no request input in the answer); answers what `GET` answers. A schedule turned on from off is next due one interval from now. 409 with the code `jump_start_active` for Run type Ranked while jump start holds it at Unranked |
| `POST /api/schedules/{name}/run` | yes | queues that schedule's job under its dedupe key without moving its due time, even while it is off: 202 with the job; 200 with the one already queued or running; 404 for an unknown name. `POST /api/sync` stays as it is |
| `GET /api/backups` | yes | every dump in `backups/db`, newest first: file name, kind (`scheduled`, `manual`, `pre-restore`), made-at time, size, schema revision. Names, never paths |
| `GET /api/retention/preview` | yes | what the next retention pass would delete now (`retention.plan`): counts, bytes, and database rows per rule, the totals, the items kept, and the days used. Never an item's path; deletes nothing; 409 with the reason when retention refuses |
| `POST /api/storage/thumbnails/clear` | yes | deletes every file directly in `cache/thumbs/` (`maintenance/storage.py`, through the filesystem boundary rooted at the data folder; links, folders, and anything resolving elsewhere stay) and answers the count and bytes; the storage figures' one-minute cache is dropped |
| `GET /api/connections` | yes | every stored connection, and an entry with `status: "not_set"` for a kind with none: name, address, `key_set`, `key_hint` (the last four characters), the last check's `status`, `detail`, `checked_at`, `app_version`, Radarr's `folders` (Radarr's paths with their state here), and `env_ignored` (the environment still holds lines no longer read; never their values). Imports a kind once from the environment; makes no outside request. Never a secret |
| `POST /api/connections/test` | yes | `{kind, address, api_key, id}`: tests the typed values without saving; with no `api_key` and an `id`, the stored key with the typed address, only when that address has the stored one's scheme, host, and port (the path may differ). 200 with the outcome either way; 422 for an address the server will not fetch, and 422 "Enter the API key again: the address changed" (nothing sent) for a stored key at another origin |
| `POST /api/connections` | yes | saves a new connection after the server's own test passes (201 with the entry); 409 with the outcome when the test fails, or past the one-per-kind limit |
| `PUT /api/connections/{id}` | yes | saves new values after the server's own test passes; no `api_key` keeps the stored one, under the same rule (same scheme, host, and port, or 422 and nothing sent); 409 with the outcome when the test fails |
| `POST /api/connections/{id}/check` | yes | tests the stored connection as it is, records the outcome on it, and answers the entry |

Every `/api` route but sign-in, `GET /api/auth/state`, and two of the setup routes requires a
credential, as `Authorization: Bearer <value>` or `X-Api-Key: <value>`: the API key or a
session token. **The account** (`marquee/library/account.py`, migration `0023`) is one row:
the administrator's username and a scrypt hash of the password (n = 2^17, r = 8, p = 1, a
16-byte random salt, a 32-byte result, the parameters stored with the hash; compared with
`hmac.compare_digest`, and hashed off the event loop). One hash takes about 128 MiB and a
third of a second, so a process makes at most two at once and lets sixteen more wait; past
that the answer is 429, nothing is checked, and no limiter counts it. The password is never
logged, sent back, or put in an error, and a 422 never repeats a request body. The first
visitor of a fresh installation makes it (`POST /api/setup/account`, with no credential);
from then on that route refuses. An installation that already held movies when the
migration ran is marked set up, so its account page needs the API key or a session.
`marquee account create` and `reset-password` do the same from the command line. **Setup is
finished** when its mark is set (`POST /api/setup/complete`, refused until the account, a
stored Radarr connection, library folders, and a stored TMDB connection exist). **The key**
lives in the database (migration `0021`), encrypted like a connection's secret
(`marquee/library/api_access.py`): the first process to need it stores `API_KEY` from the
environment, or a new random key when that is empty, and the environment is not read again.
`marquee api-key show` prints it and `marquee api-key regenerate` replaces it; the Settings
page's General tab does both through `GET /api/auth/api-key` and
`POST /api/auth/api-key/regenerate`, the two answers in the API that carry a secret, which
need a credential whatever the mode. A key is compared by SHA-256 digests in constant time.
The key is for scripts: it does not sign in to the web app. **A session** is what signing in
makes: `POST /api/auth/sessions` takes the username and password and answers a random token
(`mqs_` and 43 characters) once; only its SHA-256 is stored, it lasts 30 days
and is not extended by use, `DELETE /api/auth/sessions/current` ends it, and a new key ends
every session but the caller's, as a new password does. `GET /api/auth/state` tells a caller
only whether a credential is needed, whether the one it presented is valid, whether the
account exists, and whether setup is finished. After ten wrong passwords within a minute from
one address, no password from it is checked, not even the right one, until the minute has
passed (429, a count of its own; each wrong password also counts as a wrong key). Missing or wrong is 401; a key that
cannot be read (no database, or the key file lost) is 503. There is no bypass for loopback
clients, and never a credential in a query string. **Developer mode** (an `app_settings`
key with no environment variable; turning it on needs a credential) lets every route but the
key's own answer without a credential, refusing with 403 a request the browser marks as
another site's (`Sec-Fetch-Site` other than `same-origin` or `none`, or an `Origin` whose
host and port are not the request's own) unless it carries a valid credential. That rule
does not hold against DNS rebinding: a page whose own name was pointed at the API's address
is the same site to the browser, both for reads and for changes. The API's port is not
published by the container; at the web address, changes are still refused (see
[The web app](#the-web-app)), but reads are not. After ten requests with a missing or wrong key
within a minute from one client address, that address gets 429 with `Retry-After` until the
minute has passed (`marquee/api/rate_limit.py`, in memory, per app, at most 10,000
addresses); the right key is never slowed and clears nothing, and the health probes are
outside `/api`. In the container only the web server reaches the API. It connects from 127.0.0.1 and passes a visitor's own headers on, so uvicorn's `proxy_headers` is off: with it on, uvicorn trusts `X-Forwarded-For` from that address, and a visitor could choose the address the limiter counts. Every response is a pydantic model, so the
OpenAPI schema is fully typed, and no response carries Radarr's path or a local path, except
`GET /api/system`'s movie roots and data directory, which are its point. The
interactive documentation and `/openapi.json` are served only while developer mode is on,
decided for each request; `MARQUEE_ENVIRONMENT` no longer decides it. The web server does not
forward them. Requests are logged as method, path, status, and time taken, never a header
or a query string; uvicorn's own access log is off. Queries live in
`marquee/library/queries.py` and `marquee/jobs/queries.py`, not in the routes. No route
queues a job of an arbitrary kind.

**`GET /api/system`** (`marquee/api/system.py`) is read-only and cheap: the version and
environment; the database's schema revision against the newest in the code; the settings that
shape behaviour (the deploy policy, new-movie runs, and the sync interval from the settings
store; the movie roots; the data directory); library counts (movies, movies with a file, posters by origin, the product
loop's runs by state, blind evaluations' masked runs by state apart (`masked_runs`),
deployments, exemplars by state and polarity, preference events); each file the model
manifest lists, whether it is there and its size (a stat, never a hash); the newest
`library_sync` job's state and times; and the size of `runs/`, `backups/`, `cache/`, `ml/`,
and `models/`, with `cache/thumbs/`, `backups/posters/`, and `backups/db/` on their own,
measured off the event loop and kept for a minute. Every field is named: nothing serialises
the settings object, so no key, token, password, database URL, or environment variable can
reach the answer; a test sets every secret and looks for each in it. It never runs the
doctor or loads a model.

## The web app

`frontend/` is a SvelteKit 3 app (Svelte 5 runes, TypeScript strict) built with
`adapter-node`, configured in `vite.config.ts` (there is no `svelte.config.js`); the unit tests'
`vitest.config.ts` extends it. Modules under `src/lib/` are imported as `#lib/...` with their
extension, through the `imports` map in `package.json`. It talks to nothing but the HTTP API, and
neither the browser nor the web server holds the API key.

**How the browser reaches the API.** The browser calls this site's own `/api/*`. The route
`src/routes/api/[...path]/+server.ts` forwards each request to `MARQUEE_API_URL` with the
browser's session as `Authorization: Bearer <token>` (none in developer mode), or, for a script,
with the key or token the script sent in its own `Authorization` or `X-Api-Key` header, passed
on as `Authorization: Bearer` (`src/lib/server/proxy.ts`, `credential.ts`): it drops hop-by-hop
headers and the browser's cookies; refuses a body over 1 MB (413); gives up after 45 s (504) and
says so when the API is down (502); and streams the answer back with its status, `ETag`, and
`Cache-Control`, so a 304 stays a 304. It uses the plain `fetch`, not SvelteKit's, which would
add the browser's cookies to a request for the same host name. Its one setting,
`MARQUEE_API_URL`, is declared in `src/env.ts` as private and not static, and read through
`$app/env/private` (`src/lib/server/env.ts`) when the server starts; it may be missing, and has
a default.

**Sign-in.** The owner signs in with the account's username and password at `/signin` (a form
action), above which a small theatre sign names the page. The server sends them to the API
(`POST /api/auth/sessions`) and puts the token the API answers in the
session cookie (`src/lib/server/session.ts`), named `marquee_session` and, when the address has a
port, that port (`marquee_session_3000`): a browser shares cookies between the ports of one host,
and two installations there must not sign each other out. It is `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure`
when the site's address (`ORIGIN`) is `https://`, until the session's end. Each request's
session is checked by asking the API (`GET /api/auth/state`); a positive answer is kept for 10 s
per token, and a cookie that cannot be a token is never sent. `POST /signout` ends the session
at the API and deletes the cookie. Five failed attempts within a minute from one address answer
429 until the minute passes (in memory), before the API is asked. Behind a reverse proxy every
visitor arrives from the proxy's address; the adapter's `ADDRESS_HEADER` and `XFF_DEPTH` (from
`MARQUEE_WEB_ADDRESS_HEADER` and `MARQUEE_WEB_XFF_DEPTH`) make it read the visitor's own from
the proxy's header. While developer mode is on, the API says no credential is needed, and a
request with no valid session is let through as open; that answer is never kept, so turning the
mode off sends such browsers to sign-in at their next request.

**Every request** passes one same-origin check, in `src/hooks.server.ts`: a request that changes
something (anything but GET, HEAD, OPTIONS) is refused with 403 unless the browser's `Origin`
(or, with none, `Sec-Fetch-Site: same-origin`) says it came from this site. The refusal names
the site's address, and the sign-in and setup forms show it. SvelteKit's own check, which covers
forms alone and would answer first without the address, is off (`vite.config.ts`). Where a page
goes is decided by one question to the API, in this order: with no account yet, every page
goes to `/setup` (sign-in too, developer mode or not); without a valid session (and not
developer mode), to `/signin?next=...`; while setup is not finished, to `/setup`; once it is,
`/setup` goes to `/`. `/api/*` answers 401 without a session, except the setup's system check
until the account exists.

**Setup** (`/setup`, `src/lib/features/setup/`) is one page of steps under a theatre sign
whose reader board names the step: Welcome (the system check, which must pass before "Begin
setup"), Account, Library (Radarr's connection and the library folders), Poster sources
(TMDB's token, fanart.tv, Mediux), Posters (the poster file name, the deploy policy, runs of
new movies), and First sync (the library sync followed to its end, the first taste profile,
the API key for scripts, and "Open Marquee", which finishes setup). It reuses the Settings
page's cards. The step is in the address (`?step=`), so Back and a reload work, and a step
whose requirement is not met yet sends the page to the first such step (with none unmet and no
step named, to Posters, whose choices matter before the first sync); leaving a card with
unsaved changes asks first. The taste profile panel asks `GET /api/taste/seed/preview` once
the sync is done and asks whether the library's posters were picked by hand. With 30 or more
that were, it queues the `taste_seed` job; otherwise it offers jump start, and "Open Marquee"
then opens the Review page. It follows the seed ("Posters read: N of M"), with
up to 32 of the library's own posters (the existing thumbnail route) filling a small wall as
they are read; it never holds up "Open Marquee". An installation updated from before accounts
sees only the account step, which also asks for the API key. The origin check compares a change's `Origin` with `ORIGIN`, never with
the host the request named, so a page that reaches this server through a rebound DNS name
cannot change anything even in developer mode, though it can read what a page or `/api`
answers then. Static assets are served before the hooks run, from a list made at build
time, and only to GET and HEAD (any other method is 405). Every answer that passes the hooks
carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy:
same-origin`, and, when the site's address is `https://`, `Strict-Transport-Security:
max-age=31536000` (`src/lib/server/headers.ts`); static files and SvelteKit's own refusals do
not.

**The Content-Security-Policy.** Every page carries one, set by SvelteKit itself from
`vite.config.ts`: `default-src 'self'`; scripts from this origin and SvelteKit's per-response
nonce (its own inline scripts and `app.html`'s theme script, which carries
`%sveltekit.nonce%`); styles, fonts, and requests from this origin; images also from `data:`
and `blob:`; `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`,
`frame-ancestors 'none'`. Nothing inline is allowed but style attributes
(`style-src-attr 'unsafe-inline'`), which SvelteKit's own route announcer uses; the app's
components set dynamic styles through the DOM (`element.style`), which the policy allows. In
development SvelteKit adds `'unsafe-inline'` for styles so that Vite can inject them. Every
end-to-end test fails if the browser reports a violation (`e2e/fixtures.ts`). The built server needs
`ORIGIN` set to the address the browser uses (or a proxy's `PROTOCOL_HEADER` and `HOST_HEADER`),
or it takes the request for HTTPS and the same-origin check refuses every form.

**Interface preferences.** The theme (`dark`, `light`, or `auto`), the time format (`12` or
`24`), and the date format (`mdy`, `dmy`, or `ymd`) are `app_settings` keys with no
environment variable, edited on the General tab's Interface card and by the top bar's theme
button. For a page it sends to a signed-in browser (or any, in developer mode), the hooks ask
the API for them with that browser's session and write them on `<html>`
(`src/lib/server/interface.ts`): `data-theme` (the colours), `data-theme-choice` (`auto`
included), `data-time-format`, and `data-date-format`. `app.html`'s inline script turns `auto`
into the system's colours before the first paint, and a store follows the system's changes
after it. The theme also goes in the cookie `marquee_theme` (the word only, not `HttpOnly`),
which the sign-in page, with no session to ask with, follows; dark without one. Every date
and time on the pages is written by `src/lib/format.ts`, which reads the two formats off
`<html>`. Every text colour in the light theme reaches 4.5:1 on the page, the panels, and its
own tinted wash.

**API types are generated, never written by hand.** `marquee api-schema` writes the API's
OpenAPI document to `frontend/openapi.json`, committed and checked in CI. `npm run api:types`
generates `src/lib/api/generated/schema.d.ts` (gitignored) from it with `openapi-typescript`,
on `prepare`, before `check`, and before `build`. `src/lib/api/client.ts` is `openapi-fetch`
over those types; `call()` folds every answer into one result shape, `errors.ts` is the one
place a backend `detail` or a status becomes a sentence, and one middleware sends a 401 back to
sign-in. `src/lib/api/types.ts` only names schemas.

**Layout of `src/lib/`:** `api/` (the client), `server/` (server-only: settings, sessions
and sign-in, a script's credential, the interface preferences, rate limit, origin check,
security headers, proxy), `ui/` (design-system primitives: buttons, notices, the top
bar, navigation, toasts, the confirm dialog), `features/<area>/` (what knows about the library,
runs, jobs, review, taste, or the system), and `stores/` (theme, toasts, how many reviews
wait, how far jump start is). Colours, radii, and fonts come from the tokens in `src/app.css`. The one runtime
dependency besides `openapi-fetch` is `svelte-dnd-action`, for dragging a card in the rank
panel.

**Reads that repeat.** While the tab is in sight, the layout reads `GET /api/review/summary` for
the menu's count (`stores/review.ts`), and the Review page reads its list instead: every 4 s
while runs are queued or running (or jump start reads the library or builds the profile), every
15 s otherwise, and once when the tab is shown again.
With each read comes jump start's status, until it is known to be over. Reads are numbered, so a
late answer never replaces a newer one, and one that fails changes nothing on the page.

**A "Review all" pass** (`features/review/pass.ts`) lives in the browser alone. It is kept in the
tab's session storage, so a reload goes on with it, and any page outside it ends it. `/review/all`
picks the next run from a fresh read of the list, leaving out the movies the pass is through
with; the run page opens with `?pass=1` and, once an answer is recorded, goes back there. The
answer that completes jump start ends the pass.

**The pages** render in the browser (`ssr = false`); the server still checks the session before
it sends one.

| Page | Shows | Can do |
|---|---|---|
| `/` Library | the grid of movies with a file (Unavailable adds movies without one), width-320 thumbnails with their `version`, title and year, badges for no poster, Marquee's poster, and unavailable; search; a Filters button, with the number of filters in use, that opens one popup with the filters (poster, source, runs, awaiting review, text settings, unavailable) and the sort with its direction, each applied at once, with Reset; all kept in the address; more load as you scroll | Sync now (`POST /api/sync`, refreshes the list on completion), Run missing (`POST /api/runs/batch` with `needs-poster`, behind a confirmation showing count and estimated time), and multi-select mode to queue a batch (`Run selected`) |
| `/movies/[id]` | the poster at width 640, the facts (with "Text profile": the profile its runs use, then "Active profile" or the "Override" tag, then Change; and "Additional text": its phrases or None), the latest run (when, blind, reviewed, and its designs as one row of the review page's cards, read-only, cut off at the right where they do not fit; the row leads to the run's review when the run completed), and the poster history, newest first, with thumbnails of backed-up previous posters. An `Unranked` badge marks the poster in the folder, the latest run, and each deployment that came from an unranked run | Run (`POST /api/movies/{id}/run`, follows the job, shows the new run, and refreshes the Review badge); put back what was there before a deployment, behind a confirmation; Change opens the movie's text profile popup |
| `/review` | the active text profile first in the page's top row ("Text profile: <name>", opening the text profile popup: the profiles, one profile's rules with each element's measured reliability, and New profile, Duplicate, Save, Delete, Set as active), then the runs waiting for an answer, as a list or a gallery (a switch, remembered in the browser). The list is two columns of cards (one on a narrow screen): title and year, `Designs: 7 · Posters: 24` (nothing for a run that ranked none), a Blind mark, and a mark when the deploy policy already wrote the top pick, with the Review button on the title's line, then one row of small posters from the left, at most 96 px wide: the movie's current poster (captioned Current) and, after a thin rule, the run's best designs in rank order (from `GET /api/review`'s `design_image_urls`): six on a card at least 580 px wide inside, five on a narrower one. The gallery shows each run's pick alone, with its title and year, the same two marks, and between the poster and the title `6 designs · 9 posters`. An unranked run's card has the `Unranked` badge and no captions under its designs. Above the list, how many runs are running and queued, and, during jump start, its banner: how many posters are chosen of how many, what holds it up, and once the profile is built the choice of run type | opens a run's review from its title, any poster, the Review button, or a gallery tile; Review all (with two or more runs listed); Rerun all (behind a confirmation showing count and estimated time) |
| `/review/all` | "Review all" between two runs: opens the next one, waits when only running or queued ones are left, and at the end shows a short sign and then the list | Back to Review |
| `/review/[runId]` | the movie, its current poster and source (`PreviewCard`), the run's line, earlier answers (newest first), the rank panel (`Ranked` tab; the same cards without their buttons for a run that cannot be answered), and rejected candidates grouped by reason (`Rejected` tab with OCR/gate evidence dialog). An unranked run has no tabs: every poster by design in one grid of the same cards, without place, score, or bar, and the preview gives the poster's source and size | the four answers (for an unranked run Use this poster and Dismiss), Undo, Next, Rerun, keyboard shortcuts (`←`/`→`, `Space`, `Enter`, `n`/`p`, `?`); "Text profile: <name>" left of Rerun (tags "Override" and "Text: n") opens the movie's text profile popup: the movie follows the active profile or overrides it with another (the rules read-only; "Edit profiles" opens the text profile popup), its additional allowed text, and Save, which re-sorts the run in place when it can; the footer names a run sorted with another policy, with Re-sort run, or says a rerun is required. In a "Review all" pass, a bar on top with the place in it and Skip, a line about the movie before with its Undo, and each answer opens the next run |
| `/taste` | one overview page, each section a headline that opens a popup (one at a time; a confirmation may sit on one). A status row (up to date and when built, a rebuild due, rebuilding with its job, or no profile yet; Details opens the profile's number, hash, source, counts by state, last blind evaluation, and revision). Headline cards for the latest succeeded evaluation's Top pick match and First 3 designs, Training posters, and Learned correction. Where your posters landed stacked bar beside the Taste map card; Training posters row; five newest answers with batched exemplar lookup. Each popup (*Evaluation*, *Posters* with Stop learning, *Learning*, *Reviews*, *Answers*) shows details without leaving the page | Without a profile: Build taste profile, or Start jump start (Open Review while it is active); Rebuild; Run blind evaluation (behind a confirmation); Stop learning from an active exemplar; Undo an answer |
| `/taste/map` | the taste map (see [The taste map](#the-taste-map)): a status line and Details, toolbar (2D or 3D, Color by, Find poster, Reset view), canvas beside a detail panel (poster, source, landing, group, measured values, eight nearest neighbors, Stop learning, Open movie), and legend (shape legend shown only when 2+ shapes are present) | Build map, Try again, Rebuild map in Details |
| `/taste/evaluations/[id]` | one evaluation's summary, then a row per movie (linked to `/movies/[id]`): your poster, the blind pick, the outcome badge, how the poster was matched, filtered by outcome and source, paged | opens a movie page or a result's masked run on its review page, read-only |
| `/activity` | the worker's state; jobs newest first with kind (a masked run is a "Blind run"), the movie they are about (linked), state, progress, and times, filtered by state and kind and paged; a job's events, error, linked parent batch, and child jobs list for batch jobs | Cancel, Stop, and Retry where the API allows |
| `/settings` | tabs, the tab in the address (`?tab=connections`, the default, `automation`, `engine`, `notifications`, `backups`, or `system`). **Connections**: Radarr and TMDB cards with live checks on open, Edit/Test/Save, and Sync now on Radarr. **Automation**: Runs and posters (Run type: Ranked, Unranked, locked to Unranked during jump start; Deploy policy: Off, Missing, All, not used while runs are unranked; Poster file name; Run new movies) and Schedules (Library sync, Database backup, Retention intervals + Next/Last, with Run now on Retention). **Engine**: Text profile (the active profile's name; opens the text profile popup, which applies a change at once, outside Save), Learned correction (Auto/Off), and behind Advanced: Ranking weights with live estimate, Filters, Text reader rules, plus Run blind evaluation when unmeasured. **Notifications**: Webhook destination, Problems and Activity event switches with keyboard-accessible live Preview. **Backups and storage**: Database backups with Back up now, Retention days and Preview next pass, and Storage breakdown (including Thumbnails with Clear and Other caches). **System**: live Needs attention with direct links to Activity/Backups, Health check with links to Connections/Activity, Installation/Folders/Library tables, Model files, and Credits. `/system` redirects to `/settings?tab=system` | edit and save connections, automation, engine, notification, and backup/retention settings; Sync now, Back up now, Run retention now, Preview next pass, Clear thumbnails, Run health check, Run blind evaluation |

The navigation is Library, Review (with the number waiting, read from `GET /api/taste` when
the shell loads and after each answer), Taste, Activity, and Settings; on a narrow screen it
shows icons, with the labels kept for screen readers. The Library pages have no deploy, pick,
approve, reject, or revoke button: choosing a poster is feedback, and belongs to the review
page. A movie's page links its latest run to its review when that run completed.

**The rank panel** (`src/lib/features/review/`). One card is one design: a run's ranked
candidates are grouped by design stack (`3B` is stack 3, variant B), and a card shows the
stack's best-ranked variant until the owner selects another in the design's popup. An answer
names one candidate per card, the variant the card shows; the old app sent every variant of a
stack, and eight near-identical negatives teach less than eight different ones. The cards
stand in the owner's order, with a hate pile below, and every card has the same four rows, so
every card is the same height: the poster, the design's place in the order (`#1`, `#2`, with
no gaps) beside its score, the score as a bar, and the buttons (move up, move down, hate, and
in the pile bring back). On the poster a yellow dot at the top right counts the variants of a
design that has more than one, the top pick is tagged "Top pick" at the top left, and a handle at the bottom
right drags the card (with the pointer, by touch, or from the keyboard, which does what the
buttons do). With a mouse the handle shows only while the pointer is on the
poster (it fades in and out), as the popup's magnifiers do; on a touch screen they stay. A card has no magnifier; that is in the popup. A line says whether the order
differs from the engine's.

*The design popup.* A card's poster opens its design: on the left the selected variant,
larger (the run's large copy when it kept one), with its own magnifier, the resolution of
its file under it in faint type, and below that its
score laid out part by part; on the right a gallery of the design's variants as small
posters, numbered within the design (`#1` is its best), each with its score, its bar, and its
own magnifier. A design with more variants than fit scrolls its gallery while the rest of the
popup stays put, and the page behind a popup does not scroll (`lib/ui/Modal.svelte`). On a
phone the selected poster comes first, then the variants, then the score, and the popup's
body scrolls as one. A lone poster has no gallery: it stands on the left at the same size,
with its score to its right. This is the
one place a poster is chosen, for a design with many variants and for a lone poster alike:
select one, then "Use this one", which sits in the same corner either way. Selecting a variant
also makes it the one the card shows. The popup can hate the design or bring it back, and
says when the selected poster was never downloaded and cannot be chosen or hated.

*The score bar* (`score.ts`). The API's score parts are folded into four families, Taste
(`knn_sim`, `dino_knn`, `taste_typicality`), Look (`aesthetic`, `title_colorfulness`,
`sharpness`, `quality_artifacts`, `resolution`), Content (`face_area`, `text_residual`), and
Source (`provenance`, `official_family`, `lang_match`), with one more for what a residual
changed. A bar stacks one segment per family and is as long as the score, so a longer bar is a
better score. The popup's breakdown names every part: how the poster did on it (a bar from 0
to 1) and what it added to the score. A run whose archive is gone shows an empty bar.

*The large view.* A magnifier shows one poster whole, as large as fits the window, with
nothing else on screen: the run's large copy when it kept one (scaled down to fit, so it is
sharp), else the 500 px file enlarged to the same size. The caption gives the resolution of
the file on screen (`1500 × 2250 px`). The arrows, on screen and on the keyboard, step through the variants of
its design. Escape closes one layer at a time.

The four answers, each `POST /api/runs/{id}/feedback`:

| Button | `action` | Body besides the key |
|---|---|---|
| Keep the top pick | `approval` | `shown`, `deploy` |
| Use this one (in a design's popup) | `override` | `candidate_id`, `shown`, `deploy` |
| Save this ranking | `rank` | `order` (the cards not hated, in the owner's order), `hated`, `shown`, `deploy` |
| None of these | `reject` | `shown` (the API hates every shown one and keeps the best-ranked 8) |

`shown` is every card's shown candidate in the order the page first showed the cards (rank
order), at most 100. Choosing a poster (`approval`, `override`, `rank`) always sends
`deploy: true` in the browser (`marquee review ... --no-deploy` stays available on the CLI).
Saving a ranking and rejecting all ask first, saying which poster is written (or that the
folder is unchanged) and that hated designs become negative examples; keeping the top pick and
using another ask only when the folder holds your own poster. Each answer gets its own idempotency key when the button is
pressed, kept while that request is retried after a network failure (no answer, 502, 503,
504) and replaced for the next answer; a 200 instead of a 201 means the key was used before,
and the page shows the event it returned. After an answer the page says what happened until
the owner moves on: the event the API recorded (an override that names the pick is recorded,
and shown, as keeping it), the exemplars made, ended, and brought back, the deploy and rebuild
jobs followed to their end, and why a deploy was refused. Undo revokes the answer and says, in
one sentence (with a link to the movie's Poster history for answers that could have written a
poster), that the folder poster was not changed;
Next opens the next run waiting. A run already answered can be answered again: its earlier
answers are listed above the panel, each with Undo unless it was undone or is an undo. The
review page of a masked run, a run that is not the movie's latest completed one, one that is
not completed, or one with no ranked candidate shows its candidates read-only and says why,
with a link to the latest run. Activity shows the worker's state with what runs now (a batch's
place, elapsed and remaining time) and each open issue with its button, tiles for the last 24
hours, the typical run and fourteen days of jobs, when each schedule is next due, chips for
the state and the type, and a title search. The list is top-level jobs under a header for each
local day; a batch is one row with a bar of its children's states, and its chevron opens its
movies beneath it oldest first (the order they run: the finished ones, then the running
one, then the queued ones), fifty at a time; a refresh reads every page loaded so far again. A search lists every match flat, each naming its batch. A
job's result line, its duration, and a mark for one far past its kind's typical duration come
from its own row; the detail panel adds the wait, a run's stages, and links to the review and
an evaluation's results. Activity polls `GET /api/jobs/events` every 2 s and reads again the
jobs it mentions and every running batch shown, and reads the whole list again every 15 s
whatever the feed says, because the feed can skip an event; on opening it asks
`GET /api/jobs/events?tail=true` once for the latest cursor.

**Tests.** Unit tests (Vitest) cover the server code and the logic in `src/lib/`. End-to-end
tests (Playwright, Chromium) run the built app against a small fake API in `frontend/e2e/`
that refuses any request without the test key and records every JSON body it receives; they
cover sign-in, the session and its cookie, the same-origin check, the proxy, both Library
pages, Activity, the review queue and each of the four answers' bodies (with buttons, from the
keyboard, and by dragging), Undo, Next, a retried request keeping its key, Taste, and System,
at 390 and 1440 px. CI's `frontend` job runs `npm ci`, the types, `check`, `lint`, the unit tests, the
build, and the end-to-end tests.

## Runtime data

Everything the application writes lives under one directory, `DATA_DIR` (default `data/` in
the repository, never committed). Only `marquee/config/` builds these paths.

```
data/
  models/     ONNX and other model files, manifest.json (their checksums and where each came
              from), and paddlex/, the OCR weights
  ml/         the taste profile, residuals/: residual artifacts by hash (<sha256>.npz; the
              five newest and the active one), zero-shot axes, seed/: the staged
              copies of the library posters the first profile was built from (movies/) and
              the record of what was seeded (movies.json), exemplars/: each exemplar's kept
              image (<sha256>.<ext>), and profiles/: a copy of each profile built or
              registered (<sha256>.npz; the five newest, the seed's, and the active one)
  cache/      embeddings (keyed by model and file hash), poster downloads, thumbs/ (the web
              app's poster thumbnails, <poster sha256>-<width>.jpg),
              deploys/ (originals a deploy fetched and the write's intent, <job id>.json, until
              it records its write), taste-build/<job id>/ (a rebuild's staged exemplars and
              its build, removed once published), blind-profiles/ (a masked run's derived
              profile, <profile sha256>-<movie id>.npz, while it runs), sources/<run id>/
              (what a run fetched from fanart.tv and Mediux, until it is recorded and its
              large copies are made), taste-map/
              (the taste map of a profile, <profile sha256>.npz: the active profile's and
              the newest one other), numba/ (what numba compiled for the map's layout),
              and in the container cuda-jit/, the CUDA driver's kernel cache (the driver writes
              it, not Marquee)
  runs/       one folder per run, named <run id, 8 digits>-<title slug>: the candidates it
              downloaded, pipeline.log, the run archive pipeline_run.json, and large/: a copy
              up to 1500 px wide of each ranked poster, for the web app (retention removes it
              30 days after the run's newest answer). An answer deletes the movie's older
              runs, so an answered movie keeps one run folder. The engine's stage folders (ranked/,
              gated/, ...) exist only while a run runs
  secrets/    connections.key: the key that encrypts the stored connection secrets (mode 700
              and 600; never listed by retention); in the container also postgres.password,
              the database's own
  postgres/   in the container only: PostgreSQL's cluster (mode 700; .postgres.lock beside it
              keeps a second container out)
  backups/    posters/<movie id>/<sha256>.jpg: every poster a write replaced,
              deployed/<movie id>/<sha256>.jpg: each movie's last deployed poster for
              automatic restoration, and db/: the database dumps
              (marquee-<UTC time>-<revision>.dump from the schedule, manual-... from
              `marquee db backup`, pre-restore-<UTC time>.dump from a restore)
```

PaddleX keeps its OCR weights wherever `PADDLE_PDX_CACHE_HOME` points. `marquee.ml.hardware`
sets it to `data/models/paddlex` before anything imports PaddleOCR, unless it is already set.

Artifacts are tagged with the model that produced them: a taste profile, embedding cache entry,
or residual built under one model name fails loudly when loaded under another.

## Container image

Marquee is deployed with Docker on a Linux host, with an NVIDIA GPU or without one: one image,
one container, one data folder, one published port. The `Dockerfile` at the repository root
builds it in stages, so that each kind of change rebuilds little:

| Stage | Holds |
|---|---|
| `base` | The slim Python image, three system libraries, and the users `marquee` and `web` |
| `deps` | `base` plus the dependencies of the chosen extra, from `uv.lock` alone, in `/opt/venv` |
| `package-src` | The package's source and lockfile, so a change to the web app does not install the package again |
| `models` | `base` plus the `export` tools (PyTorch, CPU build) and `uv`: builds the model files |
| `s6` | s6-overlay, unpacked |
| `web-build`, `web-deps` | The built web app; its production dependencies |
| `runtime` | The image: `deps` plus PostgreSQL 19 (server and client tools), s6-overlay, Node, the model files, the web app, the package, and the container's scripts (`docker/rootfs/`). No PyTorch and no build tool |

The base images (`PYTHON_IMAGE`, `UV_IMAGE`, `NODE_IMAGE`) are pinned by tag and digest, and
s6-overlay by version and SHA-256. CUDA and cuDNN come from the Python wheels, as on a
bare-metal install; the NVIDIA Container Toolkit on the host supplies only the driver.
`.dockerignore` is an allowlist: no `.env` file and no secret can reach a build.

**The CPU image.** The build argument `MARQUEE_EXTRA` (default `nvidia`) names the dependency
extra. The `nvidia` image runs either processor; the `cpu` image (ONNX Runtime and
PaddlePaddle for the CPU only) is the one for a host without a GPU. `compose.cpu.yaml`, given
after `compose.yaml`, builds it as `marquee:cpu` and reserves no GPU. CI builds this one, since
a hosted runner cannot build the NVIDIA image, and starts the container from an empty folder.

**The models are in the image** (`/opt/marquee/models`, laid out as the data folder, with
their manifest). The `models` stage runs `marquee models fetch` with the `cpu` extra whatever
the image is for, so both variants hold the same files. It keeps what it built in a BuildKit
cache mount, under a key made from the files that decide what a model is (`docker/build-models.sh`
lists them: the pins, the exporters, the loaders, the lockfile). A code change therefore runs
the step again but only copies the files out, and a changed pin builds them again, from cached
downloads where it can. At every start the container copies whatever the data folder lacks
from the image, never over a present file, so a first start downloads nothing and a deleted
model file comes back with a restart. Some of the models' licences do not allow
redistribution ([third-party.md](third-party.md)): the image is for the machine that built it.

**PostgreSQL** comes from the PostgreSQL project's apt repository, set up as postgresql.org
describes it: the repository's signing key, fetched with `ADD` and pinned by SHA-256 (its
fingerprint is in the Dockerfile), and a deb822 source with `Signed-By`. Its tools' folder is
on `PATH`. The build argument `PG_MAJOR` (19) names the version; moving it means a dump and a
restore for every installation.

## The container

`compose.yaml` holds one service, `marquee`; `docker compose up -d` starts it. The development
database is a file of its own, `compose.dev.yaml` (project `marquee`, service `db`, volume
`db-data`, published on loopback), and no part of a deployment.

s6-overlay is the container's init and supervisor. The services are in
`docker/rootfs/etc/s6-overlay/s6-rc.d`, the scripts in `docker/rootfs/opt/marquee/bin`:

| Service | Runs | As | After | Stopping |
|---|---|---|---|---|
| `report` | nothing at the start; the last line of the log at the end | root | | |
| `prepare` | the checks and first-start work below, once | root, then `marquee` | `report` | |
| `postgres` | PostgreSQL on 127.0.0.1:5432; ready when `pg_isready` says so | `marquee` | `prepare` | SIGINT (fast shutdown), up to 30 s |
| `migrate` | `marquee db upgrade`, once | `marquee` | `postgres` ready | |
| `api` | `marquee api` on port 8000, not published | `marquee` | `migrate` | up to 10 s |
| `worker` | `marquee worker` | `marquee` | `migrate` | up to 45 s |
| `web` | `node build` on port 3000, published | `web` | `api` | up to 5 s |

- **`prepare`** refuses to go on without a web address, takes `PUID` and `PGID` (default 1000)
  for the `marquee` user, checks that `/data` can be written, makes the PostgreSQL cluster on
  the first start, and copies in missing model files. The cluster is made under another name
  and renamed when complete, so an interrupted first start leaves nothing that looks like a
  database. A cluster of another major version, or a `postgres/` folder with no database in it,
  stops the start with nothing changed. It changes the owner of nothing it did not make, with
  one exception: a data folder that Docker itself just made (empty, owned by root) is given
  to the `marquee` user. It never touches the library's owner.
- **Failures.** A failed `prepare` or `migrate` stops the container with a non-zero exit code,
  and `report` prints the reason again as the log's last line. Docker's restart policy
  (`unless-stopped`, which a reboot needs) then tries again with growing pauses, each time with
  the same last line, and `docker compose ps` shows it restarting. A long-running service
  that ends by itself is logged and started again alone, at most once a second. When PostgreSQL
  comes back, the API reconnects, and the worker, which lost the queue's lock, ends and is
  started again.
- **Stopping** goes the other way: `web`, then `api` and `worker`, then `postgres`, inside the
  Compose stop grace period (120 s). The worker signals cancel, waits up to 10 s, puts
  unfinished jobs back in the queue without counting the attempt, and stops the GPU child. A
  worker killed outright leaves its job `running`; the next one puts it back as an orphan.
- **Settings.** Compose hands `.env` to the container. `environment`, sourced by every script
  that starts a Marquee process, then sets what is the same everywhere, whatever `.env` says:
  `MARQUEE_ENVIRONMENT=production`, no dotenv file, `DATA_DIR=/data`, `MOVIE_ROOTS` and
  `RADARR_MOVIE_ROOTS` blank, the database's address and password, the API's address, the CUDA
  kernel cache in `/data/cache/cuda-jit` (a container's home folder is discarded with it, and
  compiling again made every run three times slower), and the role: `api` for the API, `worker`
  for everything else.
- **The database's password** is random, made on the first start in `/data/secrets/`
  (`postgres.password`, mode 600) and never printed. If the file is lost, the next start sets a
  new one. PostgreSQL listens on the container's loopback and asks for it on every connection.
- **The web server** runs as a user of its own (`web`), started with an empty environment and
  exactly seven settings: `MARQUEE_API_URL`, `ORIGIN` (from `MARQUEE_WEB_ORIGIN`), `HOST`, `PORT`,
  `BODY_SIZE_LIMIT=1M` (the proxy's own limit; the server's default, 512 KiB, would cut a larger
  body first), and `ADDRESS_HEADER` and `XFF_DEPTH` for a reverse proxy. It cannot read
  `/data/secrets`, the database's files, or the container's environment as s6 keeps it
  (`prepare` closes that folder; s6 leaves it readable by all).
- **One container per data folder.** PostgreSQL's own lock does not see into another container,
  so `postgres` runs under a lock on `/data/.postgres.lock`, and `prepare` refuses to start
  while another container holds it.
- **`docker compose exec marquee marquee …`** finds the wrapper in `/opt/marquee/bin` first: it
  drops to the `marquee` user and loads the settings, so a command needs no flag and leaves no
  file of root's. `docker run --rm marquee:latest <command>` runs one command with no service.
- **Health.** `health` asks PostgreSQL (`pg_isready`), the API (`/health/ready`), the worker
  (`marquee worker --health`: a worker holds the queue's advisory lock and the database
  answers), and the web server (a static file) and names what does not answer. It does not
  prove the worker makes progress: a worker stuck inside a job still holds the lock.
- **Production mode.** `MARQUEE_ENVIRONMENT=production` makes `marquee doctor` strict (see
  "Commands"): it fails when the Processor setting chooses the GPU and it cannot be used, or
  when the library is not writable.
- **Logs.** Each service's output passes through `s6-log`, which puts the service's name before
  every line, into Docker's log (`json-file`, five files of 10 MB). Times are UTC. `httpx` (and
  `httpx2`, the copy huggingface_hub uses) logs warnings only, so request lines with Radarr's
  address and TMDB's URLs stay out; so do Alembic's plugin lines. An OCR process stopped with
  SIGTERM ends quietly instead of printing PaddlePaddle's C++ traceback. The API logs each
  request's method, path, status, and time.

**What one container gives up.** When the API had a container of its own, its mount of the
library was read-only, so even a flaw in it could not write there. Now the API and the worker
share one read-write mount and one user, and only the code keeps the API from writing: no
route writes to the library; each queues a job, and the worker's one write path
(`marquee/artwork/deploy.py`, see [Writing a poster](#writing-a-poster)) backs up what it
replaces. The web server, the only part the network reaches, still runs as another user. The
services also share one memory limit and one fate: a container killed for memory takes the
database down with it, which PostgreSQL recovers from at the next start.

## Adding a module

1. Find its home:

   | If you are writing... | It goes in... |
   |---|---|
   | something that reads an environment variable or derives a path | `marquee/config/` |
   | a client for an outside service | `marquee/integrations/<service>/` |
   | an ORM model or a migration | `marquee/db/` |
   | filesystem safety, path translation, download validation | `marquee/fs/` |
   | a model wrapper, embedding maths, the taste store, the residual learner | `marquee/ml/` |
   | a selection stage, a gate, a scorer, feature assembly | `marquee/pipeline/` |
   | anything that reads or writes library rows, the sync | `marquee/library/` |
   | run records, poster backups, anything that writes artwork into a media folder | `marquee/artwork/` |
   | queue mechanics (the work a job does lives in its domain package) | `marquee/jobs/` |
   | taste profile building, feedback events, exemplars, seeding | `marquee/taste/` |
   | an HTTP route or response schema | `marquee/api/` |

2. Check the layer table: it may import only from layers below it. Run `uv run lint-imports`.
3. Start the module with `from __future__ import annotations`, type every signature, and log
   through `logging.getLogger(__name__)`.
4. Add its tests at `tests/<package>/test_<module>.py`. Unit tests use no network, no real
   media folder, and no GPU; mark tests that need model files `models`, a GPU `gpu`, or
   PostgreSQL `db`. Database tests use the `db_engine`, `db_session`, or `database_url`
   fixtures (`tests/conftest.py`), which work in a throwaway `marquee_test_*` database and
   leave no rows behind.
5. No `utils`, `helpers`, `common`, `misc`, or `core` modules, and no empty placeholder
   packages: a package appears with its first real module.

## Deferred

Items intentionally deferred outside the current scope:

- **Additional notification destinations.** The webhook is the only one.
- **Renaming existing posters, and following a renamed movie file.** Changing the poster file
  name renames nothing: the posters already in the library keep their names, the sync counts
  them as "under another name", and a deployment under the old name cannot be restored.
  Renaming them to the new name, and following a movie file Radarr renamed (which changes
  `{filename}`), is deferred.
