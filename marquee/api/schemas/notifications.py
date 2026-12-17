"""The Settings page's Notifications tab: the seven event switches, the two destinations,
and one sample message an event. No address is ever in an answer: only its last four
characters."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from marquee.integrations.notify.client import ADDRESS_MAX

TargetKind = Literal["discord", "webhook"]
Tone = Literal["problem", "recovered", "info"]


class NotificationEvents(BaseModel):
    """The seven switches. Problems default to on, activities to off."""

    failed_run: bool
    failed_write: bool
    failed_backup: bool
    lost_connection: bool
    worker_stopped: bool
    ready_for_review: bool
    policy_write: bool


class NotificationEventsUpdate(BaseModel):
    """Any subset of the switches; all or nothing."""

    model_config = ConfigDict(extra="forbid")

    failed_run: StrictBool | None = None
    failed_write: StrictBool | None = None
    failed_backup: StrictBool | None = None
    lost_connection: StrictBool | None = None
    worker_stopped: StrictBool | None = None
    ready_for_review: StrictBool | None = None
    policy_write: StrictBool | None = None


class NotificationTargetItem(BaseModel):
    kind: TargetKind
    set: bool = Field(description="An address is stored")
    hint: str | None = Field(description="The stored address's last four characters")
    readable: bool = Field(description="False when the stored address cannot be decrypted")
    last_at: datetime | None = Field(description="The last attempt to send to it")
    last_outcome: str | None = Field(description="That attempt's outcome, in words")


class NotificationSample(BaseModel):
    tone: Tone
    title: str
    body: str


class NotificationsInfo(BaseModel):
    events: NotificationEvents
    defaults: NotificationEvents
    targets: list[NotificationTargetItem]
    samples: dict[str, NotificationSample] = Field(
        description="One message an event, as it is sent: the preview"
    )


class NotificationAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=1, max_length=ADDRESS_MAX)


class NotificationTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str | None = Field(
        default=None,
        max_length=ADDRESS_MAX,
        description="The typed address; none tests the stored one",
    )


class NotificationTestResult(BaseModel):
    delivered: bool
    outcome: str = Field(description="Delivered, No answer, Refused: HTTP 404, and so on")
