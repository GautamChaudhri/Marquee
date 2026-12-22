"""Application and infrastructure settings, loaded from the repo-root ``.env``.

This is one of exactly two settings classes. ``Settings`` holds what the app needs to
reach its data directory, database, media library, and outside services;
``PipelineSettings`` (``marquee.config.pipeline``) holds the engine knobs. Both read the
same dotenv file. Every runtime path is derived here from ``DATA_DIR``.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Self
from urllib.parse import quote

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve_env_file() -> Path | None:
    """The dotenv file both settings classes read.

    ``MARQUEE_ENV_FILE`` names a different file; an empty value means read no file at all.
    The test suite sets it empty so tests never see the owner's real settings.
    """
    override = os.environ.get("MARQUEE_ENV_FILE")
    if override is None:
        return REPO_ROOT / ".env"
    return Path(override) if override else None


ENV_FILE = _resolve_env_file()


# Secrets that do not come from the environment (a connection's key read from the database,
# or one typed on the Settings page), so every scrubber that reads secret_values() blanks
# them too. Per process; it only grows.
_remembered: list[str] = []
# Shorter values are not secrets worth scrubbing, and would blank ordinary words.
_MIN_REMEMBERED = 4


def remember_secret(value: str | None) -> None:
    """Have every scrubber blank ``value`` from now on in this process."""
    if value and len(value) >= _MIN_REMEMBERED and value not in _remembered:
        _remembered.append(value)


class Settings(BaseSettings):
    """Application and infrastructure settings."""

    # "production" in the Compose stack: no interactive API documentation, and `marquee
    # doctor` fails where development only warns (no GPU, a mount a service needs).
    MARQUEE_ENVIRONMENT: str = "development"
    # Which service of the Compose stack this process is, so `marquee doctor` checks what that
    # service needs: `api` runs no GPU work and only reads the library; `worker` runs the
    # engine and writes posters; `all` is one machine running everything (development).
    MARQUEE_ROLE: Literal["all", "api", "worker"] = "all"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    # Relative values resolve against the repository root.
    DATA_DIR: Path = Path("data")

    POSTGRES_HOST: str = "127.0.0.1"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "marquee"
    POSTGRES_PASSWORD: SecretStr | None = None
    POSTGRES_DB: str = "marquee"

    # The library folders, comma-separated. Set, they win over the ones saved on the Settings
    # page (marquee.library.library_folders), which then shows them read-only.
    MOVIE_ROOTS: Annotated[list[Path], NoDecode] = Field(default_factory=list)
    # The folders in MOVIE_ROOTS as Radarr sees them, in the same order, comma-separated.
    # Unset means Radarr sees the library at the same paths Marquee does. Read only while
    # MOVIE_ROOTS is set.
    RADARR_MOVIE_ROOTS: Annotated[list[PurePosixPath], NoDecode] = Field(default_factory=list)

    # Starting values only. The first process that needs a connection copies these into the
    # database (marquee.library.connections), and from then on the Settings page's stored
    # details are what is used; these lines are no longer read for that connection.
    TMDB_READ_ACCESS_TOKEN: SecretStr | None = None
    RADARR_URL: str | None = None
    RADARR_API_KEY: SecretStr | None = None

    # The API key's starting value only: the API copies it into the database at its first
    # start (marquee.library.api_access), or makes a random key when it is unset, and never
    # reads it again.
    API_KEY: SecretStr | None = None
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000

    # How often the worker queues a library sync by itself; 0 turns the schedule off.
    SYNC_INTERVAL_MINUTES: int = Field(default=360, ge=0)
    # The worker stops the GPU child process after this long without a GPU job, which frees
    # the GPU memory its models hold.
    GPU_IDLE_SECONDS: int = Field(default=300, ge=0)
    # The GPU child's resident memory grows with every run. When a GPU job ends and the child
    # holds more than this many MiB, the worker stops it and the next GPU job starts a new
    # one; 0 turns the check off.
    GPU_CHILD_MAX_RSS_MB: int = Field(default=4096, ge=0)
    # When true, a library sync that succeeds queues a run of every movie never run before.
    RUN_NEW_MOVIES: bool = False
    # What a finished run deploys by itself: off (nothing; every deploy is asked for), missing
    # (only where there is no poster, or over the poster the policy itself deployed last;
    # never one the owner chose), all (also replaces the owner's).
    DEPLOY_POLICY: Literal["off", "missing", "all"] = "off"
    # How often the worker dumps the database by itself, in hours; 0 turns the schedule off.
    # The dumps go to <data>/backups/db; the newest DB_BACKUP_KEEP scheduled ones are kept.
    DB_BACKUP_INTERVAL_HOURS: int = Field(default=24, ge=0)
    DB_BACKUP_KEEP: int = Field(default=14, ge=1)
    # How often the worker scans movie folders to back up deployed posters and restore any
    # that disappeared (for example after a Radarr upgrade replaced the folder), in hours;
    # 0 turns the schedule off.
    POSTER_RECOVERY_INTERVAL_HOURS: int = Field(default=24, ge=0)
    # How often the worker deletes what the retention rules say has gone stale, in hours; 0
    # turns it off. The first time the schedule is seen it waits one whole interval.
    RETENTION_INTERVAL_HOURS: int = Field(default=24, ge=0)
    # Finished jobs, and runs nothing names, older than this many days are deleted.
    RETENTION_DAYS: int = Field(default=90, ge=1)
    # A blind evaluation matches the owner's poster to a candidate of the masked run by TMDB
    # file name when it can, otherwise by CLIP cosine: the closest candidate at or above this.
    EVAL_MATCH_MIN_COSINE: float = Field(default=0.95, ge=0.0, le=1.0)

    # The CUDA driver reads these two itself: where it keeps the GPU kernels it compiled for
    # this card, and that cache's size limit in bytes. The container image sets the path to
    # the data directory. Marquee only reports on the cache (`marquee doctor`).
    CUDA_CACHE_PATH: Path | None = None
    CUDA_CACHE_MAXSIZE: int | None = Field(default=None, ge=0)

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    @field_validator("MOVIE_ROOTS", mode="before")
    @classmethod
    def _split_roots(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [Path(part.strip()) for part in value.split(",") if part.strip()]
        return value

    @field_validator("RADARR_MOVIE_ROOTS", mode="before")
    @classmethod
    def _split_radarr_roots(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [PurePosixPath(part.strip()) for part in value.split(",") if part.strip()]
        return value

    @field_validator("RADARR_MOVIE_ROOTS", mode="after")
    @classmethod
    def _radarr_roots_are_absolute(cls, value: list[PurePosixPath]) -> list[PurePosixPath]:
        for root in value:
            if not root.is_absolute() or "\0" in str(root):
                raise ValueError(f"RADARR_MOVIE_ROOTS entry {str(root)!r} is not an absolute path")
        return value

    @model_validator(mode="after")
    def _radarr_roots_pair_with_movie_roots(self) -> Self:
        # Without MOVIE_ROOTS the library folders come from the Settings page, and a leftover
        # RADARR_MOVIE_ROOTS is not read.
        if (
            self.MOVIE_ROOTS
            and self.RADARR_MOVIE_ROOTS
            and len(self.RADARR_MOVIE_ROOTS) != len(self.MOVIE_ROOTS)
        ):
            raise ValueError(
                f"RADARR_MOVIE_ROOTS has {len(self.RADARR_MOVIE_ROOTS)} entries and MOVIE_ROOTS "
                f"has {len(self.MOVIE_ROOTS)}; they pair by position, so set one Radarr folder "
                "for each movie root, in the same order, or leave RADARR_MOVIE_ROOTS unset"
            )
        return self

    @field_validator("DATA_DIR", mode="after")
    @classmethod
    def _resolve_data_dir(cls, value: Path) -> Path:
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @property
    def production(self) -> bool:
        return self.MARQUEE_ENVIRONMENT == "production"

    @property
    def cuda_kernel_cache_dir(self) -> Path:
        """Where the CUDA driver caches compiled kernels: its own default when unset."""
        return self.CUDA_CACHE_PATH or Path.home() / ".nv" / "ComputeCache"

    @property
    def cuda_kernel_cache_limit(self) -> int:
        """The cache's size limit in bytes; the driver's default is 1 GiB."""
        return self.CUDA_CACHE_MAXSIZE or 1 << 30

    # Runtime data layout. Read-only; nothing here creates directories.

    @property
    def models_dir(self) -> Path:
        return self.DATA_DIR / "models"

    @property
    def model_manifest_path(self) -> Path:
        return self.models_dir / "manifest.json"

    @property
    def ocr_models_dir(self) -> Path:
        """PaddleX's cache folder; its ``official_models/`` holds the OCR weights."""
        return self.models_dir / "paddlex"

    @property
    def ml_dir(self) -> Path:
        return self.DATA_DIR / "ml"

    @property
    def exemplars_dir(self) -> Path:
        """Each exemplar's kept image, named by its SHA-256: ``<sha256>.<ext>``."""
        return self.ml_dir / "exemplars"

    @property
    def profiles_dir(self) -> Path:
        """A copy of every taste profile built or registered, named by its SHA-256."""
        return self.ml_dir / "profiles"

    @property
    def residuals_dir(self) -> Path:
        """Every residual artifact trained, named by its SHA-256: ``<sha256>.npz``."""
        return self.ml_dir / "residuals"

    @property
    def cache_dir(self) -> Path:
        return self.DATA_DIR / "cache"

    @property
    def blind_profiles_dir(self) -> Path:
        """A masked run's derived profile, ``<profile sha256>-<movie id>.npz``, while it runs."""
        return self.cache_dir / "blind-profiles"

    @property
    def taste_build_dir(self) -> Path:
        """Where a ``taste_rebuild`` job stages its exemplars and builds, one folder per job."""
        return self.cache_dir / "taste-build"

    @property
    def taste_map_dir(self) -> Path:
        """The taste map of a profile, ``<profile sha256>.npz``: the active one's and one
        older, which the map job keeps."""
        return self.cache_dir / "taste-map"

    @property
    def numba_cache_dir(self) -> Path:
        """What numba compiled for the taste map's layout, so a build does not compile again
        (the package folder is read-only in the image)."""
        return self.cache_dir / "numba"

    @property
    def embedding_cache_dir(self) -> Path:
        return self.cache_dir / "embeddings"

    @property
    def poster_cache_dir(self) -> Path:
        return self.cache_dir / "posters"

    @property
    def thumbnail_cache_dir(self) -> Path:
        """Small copies of library posters for the web app, named by the poster's hash."""
        return self.cache_dir / "thumbs"

    @property
    def sources_cache_dir(self) -> Path:
        """What a run fetched from fanart.tv and Mediux, one folder per run (its id, eight
        digits), kept until the run is recorded and its large copies are made."""
        return self.cache_dir / "sources"

    @property
    def runs_dir(self) -> Path:
        return self.DATA_DIR / "runs"

    @property
    def backups_dir(self) -> Path:
        return self.DATA_DIR / "backups"

    @property
    def db_backups_dir(self) -> Path:
        """Database dumps: ``marquee-<UTC time>-<revision>.dump`` and ``pre-restore-*.dump``."""
        return self.backups_dir / "db"

    @property
    def deployed_backups_dir(self) -> Path:
        """Each movie's last deployed poster: ``deployed/<movie id>/<sha256>.jpg``."""
        return self.backups_dir / "deployed"

    @property
    def deploy_staging_dir(self) -> Path:
        """Originals a deploy fetched, kept until the job records its write, so a retry
        writes the same bytes (TMDB's CDN can serve other bytes under one name)."""
        return self.cache_dir / "deploys"

    @property
    def secrets_dir(self) -> Path:
        """Keys Marquee made for itself (mode 700). Retention never lists it."""
        return self.DATA_DIR / "secrets"

    @property
    def connections_key_path(self) -> Path:
        """The key that encrypts the stored connection secrets (mode 600)."""
        return self.secrets_dir / "connections.key"

    def secret_values(self) -> list[str]:
        """Every secret value this process knows, so text can be scrubbed before it is shown:
        the ones set in the environment, and every stored or typed connection secret this
        process has handled (:func:`remember_secret`)."""
        values = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr) and value.get_secret_value():
                values.append(value.get_secret_value())
        values.extend(value for value in _remembered if value not in values)
        return values

    # Database URLs. They embed the password: never log or print them.

    def _database_netloc(self) -> str:
        password = self.POSTGRES_PASSWORD.get_secret_value() if self.POSTGRES_PASSWORD else ""
        credentials = quote(self.POSTGRES_USER, safe="")
        if password:
            credentials += ":" + quote(password, safe="")
        return f"{credentials}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}"

    @property
    def database_url(self) -> str:
        """SQLAlchemy URL on psycopg 3: async with create_async_engine, sync for Alembic."""
        return f"postgresql+psycopg://{self._database_netloc()}/{quote(self.POSTGRES_DB, safe='')}"

    @property
    def database_url_sync(self) -> str:
        """Plain libpq URL, as psycopg.connect() takes it."""
        return f"postgresql://{self._database_netloc()}/{quote(self.POSTGRES_DB, safe='')}"

    def libpq_environment(self) -> dict[str, str]:
        """The connection settings as libpq's environment variables, for a child process
        such as ``pg_dump``: a password in a process's arguments is visible to every user of
        the machine, in its environment it is not. It holds the password: never log it."""
        environment = {
            "PGHOST": self.POSTGRES_HOST,
            "PGPORT": str(self.POSTGRES_PORT),
            "PGUSER": self.POSTGRES_USER,
            "PGDATABASE": self.POSTGRES_DB,
        }
        if self.POSTGRES_PASSWORD is not None:
            environment["PGPASSWORD"] = self.POSTGRES_PASSWORD.get_secret_value()
        return environment


settings = Settings()
