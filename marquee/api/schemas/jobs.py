"""Job responses: jobs, their events, the event feed, the Activity page's summary, and the
worker's state with its open issues."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobProgress(BaseModel):
    current: int | None
    total: int | None
    message: str | None


class JobSubject(BaseModel):
    """The movie a job is about."""

    model_config = ConfigDict(from_attributes=True)

    movie_id: int
    title: str
    year: int | None


class JobChildren(BaseModel):
    """How many children a batch has in each state, and in all."""

    queued: int
    running: int
    succeeded: int
    failed: int
    cancelled: int
    total: int


class JobItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    job_class: Literal["gpu", "network", "media_read", "media_write", "maintenance", "batch"]
    state: JobState
    priority: int
    payload: dict[str, Any]
    result: Any | None
    error: str | None = Field(description="One line, with every secret blanked out")
    progress: JobProgress | None
    attempt: int = Field(description="How many times the job has started")
    max_attempts: int
    run_after: datetime = Field(description="A queued job does not start before this")
    dedupe_key: str | None
    parent_id: int | None = Field(description="The batch this job belongs to")
    cancel_requested: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    subject: JobSubject | None = Field(
        default=None, description="The movie the payload names (a run, deploy, or restore)"
    )
    dismissed_at: datetime | None = Field(
        default=None, description="When the owner set this failed job aside; a retry clears it"
    )
    children: JobChildren | None = Field(
        default=None, description="A batch's children by state; null for any other job"
    )
    counts_as_issue: bool = Field(
        default=False,
        description=(
            "A failed job that still counts: not dismissed, and no later job of its kind (and"
            " movie) has succeeded"
        ),
    )


class JobList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[JobItem]


class JobEventItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="Also the feed's cursor")
    job_id: int
    at: datetime
    type: Literal[
        "queued",
        "started",
        "progress",
        "retry_scheduled",
        "succeeded",
        "failed",
        "cancel_requested",
        "cancelled",
        "requeued",
        "retried",
        "dismissed",
    ]
    message: str | None
    data: Any | None


class JobEventList(BaseModel):
    items: list[JobEventItem]


class JobEventFeed(BaseModel):
    items: list[JobEventItem]
    next_after: int = Field(description="Pass as `after` to get the events that follow")


class JobChips(BaseModel):
    """Top-level jobs: all of them, queued or running, failed."""

    total: int
    active: int
    failed: int


class JobLastDay(BaseModel):
    """Jobs created in the last 24 hours, batch parents left out."""

    jobs: int
    failed: int


class JobDay(BaseModel):
    day: date = Field(description="A local day in the summary's time zone")
    jobs: int
    failed: int


class JobSummary(BaseModel):
    tz: str = Field(description="The time zone the days are counted in")
    chips: JobChips
    last_24h: JobLastDay
    typical_seconds: dict[str, float] = Field(
        description=(
            "For each kind with at least five succeeded jobs, the median duration of its"
            " newest twenty"
        )
    )
    days: list[JobDay] = Field(description="The last fourteen local days, oldest first")


IssueKind = Literal[
    "developer_mode",
    "connection",
    "library_folders",
    "failed_job",
    "retry_waiting",
    "health_check",
    "backup",
]


class WorkerIssue(BaseModel):
    """One open issue. The page words it; the fields it needs depend on ``kind``."""

    kind: IssueKind
    job: JobItem | None = Field(default=None, description="failed_job and retry_waiting")
    connection_kind: Literal["radarr", "tmdb", "fanart", "mediux"] | None = Field(
        default=None,
        description="connection; fanart.tv and Mediux are optional poster sources: never "
        "not_set, and only while switched on",
    )
    connection_status: (
        Literal["not_set", "unreachable", "key_refused", "error", "key_unreadable"] | None
    ) = Field(default=None, description="connection")
    failed_checks: int | None = Field(
        default=None, description="health_check: failed rows of the newest finished check"
    )
    backup_newest_at: datetime | None = Field(
        default=None, description="backup: when the newest dump was made; null: none"
    )


class WorkerInfo(BaseModel):
    running: bool = Field(description="Whether a worker holds the single-worker lock")
    since: datetime | None = Field(description="When the running worker connected")
    queued: int
    running_jobs: int
    failed: int
    state: Literal["running", "standby", "offline"] = Field(
        description=(
            "offline: no worker holds the lock; running: a job that is not a batch runs;"
            " standby: neither"
        )
    )
    gpu: Literal["loaded", "asleep"] | None = Field(
        description="Whether the worker's GPU process is up; null while offline"
    )
    gpu_since: datetime | None
    issues: list[WorkerIssue] = Field(description="The open issues, at most twenty")
    issues_total: int
    active: list[JobItem] = Field(description="The running jobs, batch parents left out")
