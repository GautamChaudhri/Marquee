"""The System tab's health check. A row has a plain name and a line written for the page;
no answer holds a check's own detail, a path, or an address."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

HealthState = Literal["passed", "warning", "failed", "not_checked", "waiting"]


class HealthRow(BaseModel):
    check: str = Field(description="The doctor's name for the check")
    name: str = Field(description="Its plain name")
    state: HealthState
    line: str | None = Field(description="For a problem, what it affects or how to fix it")


class HealthCheckItem(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    running: bool
    rows: list[HealthRow] = Field(description="Problems first, then passed")
    passed: int
    total: int


class HealthCheckLatest(BaseModel):
    check: HealthCheckItem | None = Field(description="The last check, or none yet")
