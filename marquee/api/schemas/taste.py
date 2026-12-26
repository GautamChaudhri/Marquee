"""Review, feedback, exemplar, and taste responses. None of them carries a path."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marquee.api.schemas.evaluation import EvaluationHeadline
from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.library import Poster
from marquee.api.schemas.settings import RunType
from marquee.db.models import Exemplar, PreferenceEvent
from marquee.db.models.taste import MAX_EXPOSED, MAX_IDEMPOTENCY_KEY

FeedbackAction = Literal["approval", "override", "rank", "reject", "select", "dismiss"]
EventAction = Literal[
    "approval", "override", "rank", "reject", "revoke", "remove", "select", "dismiss"
]
ExemplarState = Literal["active", "superseded", "revoked", "removed"]
Polarity = Literal["positive", "negative"]


class FeedbackRequest(BaseModel):
    """One act of feedback on a run. Candidates are named by their ids in the run. An unranked
    run takes ``select`` and ``dismiss``, a ranked one the others."""

    model_config = ConfigDict(extra="forbid")

    action: FeedbackAction
    candidate_id: int | None = Field(default=None, description="override or select: the one chosen")
    order: list[int] | None = Field(
        default=None, max_length=MAX_EXPOSED, description="rank: best first"
    )
    hated: list[int] | None = Field(
        default=None,
        max_length=MAX_EXPOSED,
        description="rank or reject: the hate pile (reject: every shown one by default)",
    )
    shown: list[int] | None = Field(
        default=None,
        max_length=MAX_EXPOSED,
        description="What the owner was shown, in that order; default every ranked candidate",
    )
    deploy: bool = Field(
        default=True, description="Deploy the chosen poster (approval, override, rank, select)"
    )
    idempotency_key: str = Field(
        min_length=1,
        max_length=MAX_IDEMPOTENCY_KEY,
        description="Sent again with the same request, it returns the same event (200)",
    )

    @model_validator(mode="after")
    def _shape(self) -> Self:
        """An override or a select names a candidate, and only they do; a rank gives an order;
        only a rank and a reject take ``hated``, and a reject takes no order; an unranked run's
        answer says nothing of what was shown. No page sends anything else."""
        if (
            (self.action in ("override", "select")) != (self.candidate_id is not None)
            or (self.action in ("select", "dismiss") and self.shown)
            or (self.action == "rank" and not self.order)
            or (self.action not in ("rank", "reject") and (self.order or self.hated))
            or (self.action == "reject" and self.order)
        ):
            raise ValueError("Invalid request")
        return self


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_IDEMPOTENCY_KEY,
        description="Default revoke:<event id>, so asking twice returns the same revoke",
    )


class RemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(
        min_length=1,
        max_length=MAX_IDEMPOTENCY_KEY,
        description="Sent again with the same request, it returns the same event (200)",
    )


class RebuildRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = Field(default=False, description="Build even when the profile is up to date")


class SeedPreview(BaseModel):
    """What the first taste profile would be built from (``POST /api/taste/seed``)."""

    posters: int = Field(description="Library posters the seed reads: movie_ids' length")
    movie_ids: list[int] = Field(
        description="The movies whose library poster the seed reads, in the order it reads "
        "them (a job's progress counts through them)"
    )
    staged: int | None = Field(
        description="Exemplars of a staged set already on disk, which the seed builds from "
        "without reading the library; null when there is none"
    )
    exemplars: int = Field(
        description="Exemplar records; the profile is built from them once any exist"
    )
    refusal: str | None = Field(description="Why the seed cannot run; null when it can")
    job: JobItem | None = Field(
        description="The newest job that builds the first profile, whatever its state"
    )


class EventItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    movie_id: int
    run_id: int | None
    action: EventAction
    chosen_source_file: str | None = Field(description="TMDB's file name of the one chosen")
    chosen_sha256: str | None
    pick_source_file: str | None = Field(description="The run's pick, when the event was made")
    profile_sha256: str | None
    scorer_name: str | None
    blind: bool | None = Field(
        description="The run's profile had no positive exemplar of the movie; null: unknown"
    )
    exposed: list[dict[str, Any]] = Field(description="Every candidate shown, as it was")
    context: dict[str, Any] = Field(
        description="order, hated, selected_candidate; a remove: exemplar_id, polarity, sha256"
    )
    revokes_event_id: int | None
    revoked_by: int | None = Field(default=None, description="The revoke that undid this one")
    created_at: datetime

    @classmethod
    def build(cls, event: PreferenceEvent, revoked_by: int | None = None) -> Self:
        item = cls.model_validate(event)
        item.revoked_by = revoked_by
        return item


class ExemplarItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    movie_id: int
    title: str = Field(description="The movie's title")
    year: int | None = Field(description="The movie's year")
    polarity: Polarity
    weight: float
    source: Literal["seed", "feedback"]
    event_id: int | None
    state: ExemplarState
    sha256: str
    staged_name: str | None = Field(description="The name the trainer sees; positives only")
    source_file: str | None = Field(description="TMDB's file name; null for a seed exemplar")
    replaced_exemplar_id: int | None
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None
    ended_by_event_id: int | None = Field(
        description="The act of feedback that ended it; null while it is active, and for one "
        "ended before that was recorded"
    )
    image_url: str

    @classmethod
    def build(cls, row: Exemplar, names: Mapping[int, tuple[str, int | None]]) -> Self:
        """``names``: each movie's title and year by id (``library.queries.movie_names``)."""
        title, year = names[row.movie_id]
        values = {
            name: getattr(row, name)
            for name in cls.model_fields
            if name not in ("image_url", "title", "year")
        }
        return cls(
            **values, title=title, year=year, image_url=f"/api/taste/exemplars/{row.id}/image"
        )


class ExemplarList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[ExemplarItem]


class ExemplarChanges(BaseModel):
    created: list[ExemplarItem]
    ended: list[ExemplarItem]
    reactivated: list[ExemplarItem]


class FeedbackJobs(BaseModel):
    deploy: int | None = Field(description="The poster_deploy job, if one was queued")
    rebuild: int | None = Field(description="The taste_rebuild job, if one was queued")


class FeedbackResult(BaseModel):
    event: EventItem
    exemplars: ExemplarChanges
    jobs: FeedbackJobs
    deploy_note: str | None = Field(description="Why no deploy was queued, when it was refused")


class EventList(BaseModel):
    items: list[EventItem]


class FeedbackListItem(BaseModel):
    """One act of feedback, as a list shows it: what was done, to which movie, and when.
    The candidates it showed are counted, not copied (``GET /api/runs/{id}/feedback`` has
    them)."""

    id: int
    movie_id: int
    title: str
    year: int | None
    run_id: int | None
    action: EventAction
    chosen_source_file: str | None
    pick_source_file: str | None
    blind: bool | None
    shown: int = Field(description="How many candidates the owner was shown")
    context: dict[str, Any] = Field(
        description="order, hated, selected_candidate; a remove: exemplar_id, polarity, sha256"
    )
    revokes_event_id: int | None
    revoked_by: int | None = Field(description="The revoke that undid this one")
    created_at: datetime

    @classmethod
    def build(
        cls, event: PreferenceEvent, title: str, year: int | None, revoked_by: int | None
    ) -> Self:
        return cls(
            id=event.id,
            movie_id=event.movie_id,
            title=title,
            year=year,
            run_id=event.run_id,
            action=event.action,  # type: ignore[arg-type]
            chosen_source_file=event.chosen_source_file,
            pick_source_file=event.pick_source_file,
            blind=event.blind,
            shown=len(event.exposed or []),
            context=dict(event.context or {}),
            revokes_event_id=event.revokes_event_id,
            revoked_by=revoked_by,
            created_at=event.created_at,
        )


class FeedbackList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[FeedbackListItem]


class PendingItem(BaseModel):
    movie_id: int
    title: str
    year: int | None
    run_id: int
    run_type: RunType
    ranked: int | None = Field(description="Posters the run ranked; null for an unranked run")
    posters: int | None = Field(description="Posters an unranked run shows; null for a ranked run")
    designs: int = Field(
        description="How many designs the ranked (or shown) posters make: the cards of the "
        "review page"
    )
    finished_at: datetime | None
    policy_deployed: bool = Field(description="The deploy policy deployed this run's pick")
    blind: bool | None
    poster: Poster | None = Field(description="The movie's poster now, as a movie item has it")
    pick_image_url: str | None = Field(
        description="The run's pick, its 500 px file (null when it was never downloaded)"
    )
    design_image_urls: list[str | None] = Field(
        default_factory=list,
        description="Up to 6 top designs in rank order, or an unranked run's first designs "
        "(500 px file URL, or null when never downloaded)",
    )


class RunsInPipeline(BaseModel):
    """The movies whose run is on its way to the Review list, counted at one moment."""

    running: int = Field(description="Movies with a run in progress")
    queued: int = Field(description="Movies with a run waiting to start")


class PendingList(RunsInPipeline):
    items: list[PendingItem] = Field(
        description="The run that finished first is first. A movie with a run queued or "
        "running is left out until that run finishes"
    )


class ReviewSummary(RunsInPipeline):
    awaiting: int = Field(description="How many runs the Review list holds")


class TallyItem(BaseModel):
    reviewed: int
    agreed: int
    top3: int
    percent: float | None = Field(description="Only from 10 reviews")


class AgreementItem(BaseModel):
    blind: TallyItem = Field(description="The first unrevoked review of each blind run")
    by_profile: dict[str, TallyItem]
    by_month: dict[str, TallyItem]
    not_blind: TallyItem = Field(description="Counted apart, never in the agreement")
    unknown: TallyItem = Field(description="Runs whose profile is not registered")


class ProfileItem(BaseModel):
    id: int
    sha256: str
    source: Literal["seed", "rebuild"]
    revision: str
    positives: int
    negatives: int
    created_at: datetime


class ResidualArtifactItem(BaseModel):
    id: int = Field(description="The residual training that produced it")
    trained_at: datetime
    profile_id: int | None
    subjects: int
    pairs: int
    baseline_accuracy: float | None = Field(description="On held-out movies, before")
    candidate_accuracy: float | None = Field(description="On held-out movies, with it")
    held_out_subjects: int | None
    held_out_pairs: int | None
    weights: dict[str, float] | None = Field(
        description="Each feature it leans on, with its weight; null when its file is gone"
    )


class ResidualTrainingItem(BaseModel):
    id: int
    at: datetime
    outcome: Literal["activate", "no_change", "failed"]
    reason: str | None
    subjects: int
    pairs: int
    profile_id: int | None


class ResidualMissing(BaseModel):
    subjects: int = Field(description="More movies with feedback needed")
    pairs: int = Field(description="More pairs needed")


class ResidualItem(BaseModel):
    subjects: int
    pairs: int
    min_subjects: int
    min_pairs: int
    trained: bool = Field(description="An artifact is active")
    scorer: str = Field(description="The SCORER setting: auto, weighted, or residual")
    in_use: bool = Field(description="Runs rank with the residual")
    why: str
    active: ResidualArtifactItem | None
    last_training: ResidualTrainingItem | None
    missing: ResidualMissing


class TasteStatus(BaseModel):
    exemplars: dict[str, dict[str, int]] = Field(description="state -> polarity -> count")
    profile: ProfileItem | None
    profile_ready: bool = Field(
        description="Whether a run can be queued: the profile's file is in place. Without it "
        "every run is refused (409, code no_taste_profile)"
    )
    revision: str = Field(description="The active exemplars' revision")
    rebuild_due: bool
    agreement: AgreementItem
    residual: ResidualItem
    pending_reviews: int = Field(
        description="Movies the Review list holds: their newest completed run has no standing "
        "answer, and no run of them is queued or running"
    )
    evaluation: EvaluationHeadline
