"""The Settings page's editable settings, the schedules they drive, the database dumps,
the retention preview, and the thumbnail clear. The bounds come from the settings store
(``library/app_settings.py``), the one place they live."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from marquee.api.schemas.system import MaintenanceJob
from marquee.integrations.http_proxy import HOST_MAX, IGNORED_MAX, USERNAME_MAX
from marquee.library.app_settings import SPECS
from marquee.library.poster_name import EXTENSION, MAX_PATTERN, TOKEN
from marquee.library.proxy_settings import PASSWORD_MAX

RunType = Literal["ranked", "unranked"]
DeployPolicy = Literal["off", "missing", "all"]
LogLevel = Literal["error", "warning", "info", "debug"]
ProxyKind = Literal["http", "https"]
Theme = Literal["dark", "light", "auto"]
TimeFormat = Literal["12", "24"]
DateFormat = Literal["mdy", "dmy", "ymd"]


def _bounds(key: str) -> dict[str, int]:
    return {"ge": SPECS[key].low, "le": SPECS[key].high}


class AppSettingsValues(BaseModel):
    """The effective values: saved on the page, else the environment's or the code's
    default."""

    run_type: RunType = Field(
        description="What a new run does with the posters it fetched. ranked: checks and ranks "
        "them, and names a top pick; unranked: groups them by design and shows them all. Read "
        "when a run starts; a blind evaluation's runs are always ranked"
    )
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
    processor: Literal["auto", "nvidia", "cpu"] = Field(
        description="What the engine runs on; the Engine tab edits it (PUT /api/settings/processor)"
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
    proxy_enabled: bool = Field(description="Every outbound request goes through the proxy")
    proxy_kind: ProxyKind = Field(description="How Marquee talks to the proxy itself")
    proxy_host: str = Field(description="The proxy's host name or IP address; empty: none")
    proxy_port: int
    proxy_username: str = Field(description="Empty: the proxy asks for no username")
    proxy_ignored: str = Field(
        description="Hosts that go direct, separated by commas; *.example.com matches the "
        "names under example.com"
    )
    proxy_bypass_local: bool = Field(
        description="Loopback, private, and link-local addresses, names without a dot, and "
        "names under .local, .lan, .internal, .home.arpa, or .localhost go direct"
    )
    theme: Theme = Field(description="The web app's colours; auto follows the system's")
    time_format: TimeFormat = Field(description="12-hour (6:47 PM) or 24-hour (18:47)")
    date_format: DateFormat = Field(
        description="mdy: Dec 20, 2026; dmy: 20 Dec 2026; ymd: 2026-12-20"
    )


class AppSettingsUpdate(BaseModel):
    """Any subset of the values. All or nothing: one bad value refuses the whole save."""

    model_config = ConfigDict(extra="forbid")

    run_type: RunType | None = None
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
    proxy_enabled: StrictBool | None = Field(
        default=None, description="On needs a host, saved or in the same request"
    )
    proxy_kind: ProxyKind | None = None
    proxy_host: StrictStr | None = Field(default=None, max_length=HOST_MAX + 2)
    proxy_port: StrictInt | None = Field(default=None, **_bounds("proxy_port"))
    proxy_username: StrictStr | None = Field(default=None, max_length=USERNAME_MAX)
    proxy_ignored: StrictStr | None = Field(default=None, max_length=IGNORED_MAX)
    proxy_bypass_local: StrictBool | None = None
    theme: Theme | None = None
    time_format: TimeFormat | None = None
    date_format: DateFormat | None = None
    proxy_password: StrictStr | None = Field(
        default=None,
        max_length=PASSWORD_MAX,
        description="Write only: a new password, or empty to remove it. Kept for the proxy "
        "address it was entered for: changing the type, host, or port while one is kept "
        "needs a new one (or empty), else 422",
    )


class ProxyPassword(BaseModel):
    set: bool = Field(description="A password is kept for the proxy")
    hint: str = Field(
        description="Its last four characters; empty for one of eight or fewer, and while "
        "developer mode is on"
    )


class ProxyTest(BaseModel):
    """The proxy the page's form holds, to test before saving."""

    model_config = ConfigDict(extra="forbid")

    kind: ProxyKind
    host: StrictStr = Field(min_length=1, max_length=HOST_MAX + 2)
    port: StrictInt = Field(**_bounds("proxy_port"))
    username: StrictStr | None = Field(default=None, max_length=USERNAME_MAX)
    password: StrictStr | None = Field(
        default=None,
        max_length=PASSWORD_MAX,
        description=("Null: the kept one, only when it was entered for this address. Empty: none"),
    )


class ProxyTestResult(BaseModel):
    ok: bool = Field(description="TMDB answered through the proxy")
    detail: str | None = Field(description="What failed: its kind only, never an answer")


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
    proxy_password: ProxyPassword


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
