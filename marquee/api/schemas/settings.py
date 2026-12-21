"""The Settings page's editable settings, the schedules they drive, the database dumps,
the retention preview, and the thumbnail clear. The bounds come from the settings store
(``library/app_settings.py``), the one place they live."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from marquee.api.schemas.system import MaintenanceJob
from marquee.library.app_settings import SPECS
from marquee.library.poster_name import EXTENSION, MAX_PATTERN, TOKEN

DeployPolicy = Literal["off", "missing", "all"]
LogLevel = Literal["error", "warning", "info", "debug"]


def _bounds(key: str) -> dict[str, int]:
    return {"ge": SPECS[key].low, "le": SPECS[key].high}


class AppSettingsValues(BaseModel):
    """The effective values: saved on the page, else the environment's or the code's
    default."""

    deploy_policy: DeployPolicy
    run_new_movies: bool
    poster_file_name: str = Field(
        description="The poster's file name without its extension: text with at most one "
        f"{TOKEN} token (the movie file's name without its extension); {EXTENSION} is added"
    )
    provider_fanart_enabled: bool = Field(
        description="Runs ask fanart.tv for posters too (with its project key set)"
    )
    provider_mediux_enabled: bool = Field(description="Runs ask Mediux for posters too")
    sync_interval_minutes: int = Field(description="0: the scheduled sync is off")
    poster_recovery_interval_hours: int = Field(
        description="0: the scheduled poster restoration scan is off"
    )
    db_backup_interval_hours: int = Field(description="0: the scheduled dump is off")
    db_backup_keep: int = Field(description="Scheduled dumps kept")
    retention_interval_hours: int = Field(description="0: retention is off")
    retention_days: int = Field(description="Finished jobs and masked runs older go")
    log_level: LogLevel = Field(
        description="The API at once, the worker by its next job, the GPU process with it"
    )
    run_diagnostics: bool = Field(
        description="Runs keep the full text-reading trace of each candidate"
    )
    gpu_idle_seconds: int = Field(
        description="The worker stops the GPU process after this long without a GPU job; 0: "
        "as soon as it is idle"
    )
    gpu_child_max_rss_mb: int = Field(
        description="The GPU process is replaced after a job once it holds more; 0: no limit"
    )
    developer_mode: bool = Field(
        description="The API needs no credential and serves /docs; never from the environment"
    )


class AppSettingsUpdate(BaseModel):
    """Any subset of the values. All or nothing: one bad value refuses the whole save."""

    model_config = ConfigDict(extra="forbid")

    deploy_policy: DeployPolicy | None = None
    run_new_movies: StrictBool | None = None
    poster_file_name: StrictStr | None = Field(
        default=None,
        max_length=MAX_PATTERN,
        description="Checked like the page checks it; a refused pattern answers 422 with why",
    )
    provider_fanart_enabled: StrictBool | None = None
    provider_mediux_enabled: StrictBool | None = None
    sync_interval_minutes: StrictInt | None = Field(
        default=None, **_bounds("sync_interval_minutes")
    )
    poster_recovery_interval_hours: StrictInt | None = Field(
        default=None, **_bounds("poster_recovery_interval_hours")
    )
    db_backup_interval_hours: StrictInt | None = Field(
        default=None, **_bounds("db_backup_interval_hours")
    )
    db_backup_keep: StrictInt | None = Field(default=None, **_bounds("db_backup_keep"))
    retention_interval_hours: StrictInt | None = Field(
        default=None, **_bounds("retention_interval_hours")
    )
    retention_days: StrictInt | None = Field(default=None, **_bounds("retention_days"))
    log_level: LogLevel | None = None
    run_diagnostics: StrictBool | None = None
    gpu_idle_seconds: StrictInt | None = Field(default=None, **_bounds("gpu_idle_seconds"))
    gpu_child_max_rss_mb: StrictInt | None = Field(default=None, **_bounds("gpu_child_max_rss_mb"))
    developer_mode: StrictBool | None = Field(
        default=None,
        description="Turning it on needs a credential; turning it off, while it is on, does not",
    )


class PosterNameInfo(BaseModel):
    """What the poster file name row shows beside the setting."""

    example_movie_file: str | None = Field(
        description="One movie's file name as Radarr reports it, for the example; null when "
        "no present movie has a file"
    )
    posters_recorded: int = Field(description="Posters the library sync has recorded")


class SourceCheck(BaseModel):
    """The last check of a poster source that has no stored connection (Mediux)."""

    status: Literal["unchecked", "connected", "unreachable", "error"]
    detail: str | None = Field(description="Why the check failed, in words")
    checked_at: datetime | None


class PosterSourcesInfo(BaseModel):
    """What the Settings page shows about the poster sources beside TMDB."""

    fanart_enabled: bool
    mediux_enabled: bool
    mediux: SourceCheck = Field(
        description="Mediux's last check (its GET /config), by the worker every 15 minutes "
        "while it is on, or from this page"
    )


class ScheduleState(BaseModel):
    name: Literal["library_sync", "poster_recovery", "db_backup", "retention"]
    setting: str = Field(description="The setting that holds its interval")
    interval: int = Field(description="In the setting's unit (minutes or hours); 0: off")
    next_due_at: datetime | None = Field(description="Null while the schedule is off")
    last_job: MaintenanceJob | None = Field(description="The newest job of its kind")


class AppSettingsInfo(BaseModel):
    values: AppSettingsValues
    schedules: list[ScheduleState]
    api_key_hint: str = Field(
        description="The API key's last four characters; empty for a key of eight or fewer, "
        "and while developer mode is on (no credential is needed to read this)"
    )


class BackupDump(BaseModel):
    name: str = Field(description="The file's name in the data folder's backups/db")
    kind: Literal["scheduled", "manual", "pre-restore"]
    made_at: datetime
    size_bytes: int
    revision: str | None = Field(description="The schema revision the dump holds")


class BackupList(BaseModel):
    dumps: list[BackupDump] = Field(description="Newest first")


class RetentionRuleTotal(BaseModel):
    rule: str
    count: int
    bytes: int
    rows: int = Field(description="Database rows that would go with the items")


class RetentionPreview(BaseModel):
    """What the next retention pass would delete now. Counts and bytes, never a path."""

    days: int
    rules: list[RetentionRuleTotal]
    count: int
    bytes: int
    kept: int = Field(description="Items a rule names but keeps")


class ThumbnailsCleared(BaseModel):
    count: int
    bytes: int
