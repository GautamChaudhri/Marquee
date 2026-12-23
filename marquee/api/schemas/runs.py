"""Run and deployment responses. None of them carries a local path or Radarr's path."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.settings import RunType
from marquee.artwork import evidence
from marquee.artwork.runs import ScorePart, is_shown
from marquee.db.models import Deployment, PosterRun, RunCandidate
from marquee.db.models.run import RUN_UNRANKED

RunState = Literal["running", "completed", "failed", "cancelled"]
Provider = Literal["tmdb", "fanart", "mediux"]


def creator_of(meta: dict[str, Any] | None) -> str | None:
    """The poster's creator, where its source names one (Mediux)."""
    value = (meta or {}).get("creator_username")
    return value if isinstance(value, str) and value else None


class ProviderReport(BaseModel):
    """One poster source's part in a run."""

    state: Literal["asked", "skipped", "failed"] = Field(
        description="asked; skipped (not asked: off, no key); failed (asked, no usable answer)"
    )
    reason: str | None = Field(default=None, description="Why skipped or failed, in words")
    found: int = 0
    downloaded: int = 0
    errors: int = 0


MaskedFilter = Literal["false", "true", "any"]
Scope = Literal["never-run", "no-poster", "needs-poster", "all"]


class RunItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    movie_id: int
    job_id: int | None
    run_type: RunType = Field(
        description="ranked; or unranked: its posters are shown by design, none checked or ranked"
    )
    state: RunState
    run_folder: str = Field(description="The run folder's name inside the runs directory")
    engine_run_id: str | None
    engine_status: str | None = Field(
        description="completed, or flagged_manual when no candidate survived every gate"
    )
    scorer_name: str | None
    ai_model: str | None
    profile_sha256: str | None = Field(description="The taste profile's hash when it started")
    counts: dict[str, Any] | None
    providers: dict[str, ProviderReport] | None = Field(
        default=None,
        description="Each poster source's part in the run, by source (tmdb, fanart, mediux); "
        "null for a run before poster sources",
    )
    stages: list[dict[str, Any]] | None
    candidate_count: int | None
    ranked_count: int | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    masked: bool = Field(
        description="A blind evaluation's run, without the movie's own exemplars: read-only, "
        "never reviewed, never deployed from"
    )
    residual_id: int | None = Field(
        description="The residual training whose artifact ranked the run, when scorer_name "
        "is residual"
    )


class ScorePartItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    feature: str = Field(
        description="The engine's name for the part (knn_sim), or residual for what the "
        "residual changed"
    )
    contribution: float = Field(
        description="What it added to the final score; a candidate's parts sum to its score"
    )
    value: float | None = Field(
        description="How the candidate did on the feature, from 0 to 1; null for residual"
    )


class PosterSize(BaseModel):
    width: int
    height: int


class CandidateItem(BaseModel):
    id: int
    source_file: str = Field(
        description="The run's file name: TMDB's own, fanart-<id>.jpg, or mediux-<uuid>.jpg"
    )
    provider: Provider = Field(description="The poster source")
    creator: str | None = Field(
        description="Who made the poster, where its source names one (Mediux); shown "
        "wherever the poster is"
    )
    sha256: str | None = Field(description="Of the 500 px file; null if never downloaded")
    stage_reached: str | None
    gate_decision: str | None
    rejection_reason: str | None
    rank: int | None
    final_score: float | None
    stack: str | None = Field(
        description="Design stack and variant, e.g. 1A; in an unranked run the design's number "
        "and the poster's place in it, in the order the sources gave them"
    )
    is_pick: bool = Field(description="The run's recommendation: rank 1")
    image_url: str | None = Field(description="The 500 px file, with the API key")
    large_image_url: str | None = Field(
        description="A copy up to 1500 px wide, kept for ranked candidates of newer runs, or "
        "fetched on request in an unranked run; null when the run has none"
    )
    score_parts: list[ScorePartItem] | None = Field(
        description="What a ranked candidate's score is made of, from the run archive; "
        "null when it is not ranked or the archive is gone"
    )
    group: str = Field(
        description="ranked; shown, for a poster an unranked run shows; or the key of the "
        "section a removed candidate belongs to (one of the run's groups)"
    )
    reason: str | None = Field(
        description="A removed candidate's short reason, in plain words; null when ranked or shown"
    )
    size: PosterSize | None = Field(
        default=None,
        description="The poster's size at its source, from an unranked run's record; null for "
        "a ranked run",
    )

    @classmethod
    def build(
        cls,
        run_id: int,
        row: RunCandidate,
        *,
        parts: list[ScorePart] | None = None,
        large: bool = False,
        unranked: bool = False,
        size: tuple[int, int] | None = None,
    ) -> Self:
        stack = (
            f"{row.stack_rank}{row.stack_label or ''}"
            if row.stack_rank is not None
            else row.stack_label
        )
        group, reason = (
            (evidence.SHOWN, None)
            if unranked and is_shown(row)
            else evidence.classify(row.rejection_reason, row.rank)
        )
        return cls(
            id=row.id,
            source_file=row.source_file,
            provider=row.provider,  # type: ignore[arg-type]
            creator=creator_of(row.provider_meta),
            sha256=row.sha256,
            stage_reached=row.stage_reached,
            gate_decision=row.gate_decision,
            rejection_reason=row.rejection_reason,
            rank=row.rank,
            final_score=row.final_score,
            stack=stack,
            is_pick=row.is_pick,
            image_url=(
                f"/api/runs/{run_id}/candidates/{row.id}/image" if row.sha256 is not None else None
            ),
            large_image_url=(
                f"/api/runs/{run_id}/candidates/{row.id}/image/large" if large else None
            ),
            score_parts=([ScorePartItem.model_validate(part) for part in parts] if parts else None),
            group=group,
            reason=reason,
            size=PosterSize(width=size[0], height=size[1]) if size is not None else None,
        )


class GroupItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str = Field(description="The section's key, as a candidate's group names it")
    label: str = Field(description="Its heading")
    count: int


class RunDetail(RunItem):
    blind: bool | None = Field(
        description="The run's profile had no positive exemplar of the movie; null: unknown"
    )
    reviewed: bool = Field(description="The run has feedback that is not revoked")
    candidates: list[CandidateItem]
    groups: list[GroupItem] = Field(
        description="The sections of the removed candidates present, in order, with counts; "
        "ranked and shown candidates are not among them"
    )
    text_profile: str | None = Field(
        description="The text profile the run is sorted with, by name, from its archive; "
        "null when the archive is gone or no candidate reached the reader"
    )
    extra_allowed: list[str] = Field(
        default_factory=list,
        description="The movie's additional allowed text the run is sorted with",
    )
    policy_changed: bool = Field(
        default=False,
        description="The movie's text policy now differs from the one the run is sorted with "
        "(never for a run made before re-sorts, whose policy is not recorded)",
    )

    @classmethod
    def build(
        cls,
        run: PosterRun,
        candidates: list[RunCandidate],
        *,
        blind: bool | None = None,
        reviewed: bool = False,
        parts: dict[str, list[ScorePart]] | None = None,
        large: frozenset[int] = frozenset(),
        text_profile: str | None = None,
        extra_allowed: list[str] | None = None,
        policy_changed: bool = False,
        sizes: dict[str, tuple[int, int]] | None = None,
    ) -> Self:
        """``parts`` and ``sizes`` are by file name; ``large`` holds the ids of the candidates
        whose large copy is in the run's folder."""
        base = RunItem.model_validate(run).model_dump()
        items = [
            CandidateItem.build(
                run.id,
                c,
                parts=(parts or {}).get(c.source_file) if c.rank is not None else None,
                large=c.id in large,
                unranked=run.run_type == RUN_UNRANKED,
                size=(sizes or {}).get(c.source_file),
            )
            for c in candidates
        ]
        return cls(
            **base,
            blind=blind,
            reviewed=reviewed,
            candidates=items,
            text_profile=text_profile,
            extra_allowed=list(extra_allowed or []),
            policy_changed=policy_changed,
            groups=[
                GroupItem.model_validate(group)
                for group in evidence.group_counts(item.group for item in items)
            ],
        )


class EvidenceLine(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    value: str


class EvidenceRegion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    text: str = Field(description="What the reader read")
    confidence: float | None = Field(description="The reader's confidence, from 0 to 1")
    kind: str = Field(description="What the text gate took it for, in plain words")
    counted: bool | None = Field(
        description="It counted against the poster; null when the record does not say"
    )
    note: str | None
    polygon: list[list[float]] | None = Field(
        description="Its outline in the frame of the 500 px file; null when the record has "
        "none, or the run's reader turned posters (see drawable)"
    )


class Frame(BaseModel):
    width: int
    height: int


class CandidateEvidence(BaseModel):
    """Why one candidate stands where it does, from its run's record."""

    candidate_id: int
    group: str = Field(description="ranked, or the key of a removed candidate's section")
    heading: str = Field(description="The group's heading")
    reason: str | None = Field(description="The short reason; null when ranked")
    sentence: str | None = Field(
        description="The specific reason, with the run's own numbers; null when the run's "
        "record could not be read"
    )
    lines: list[EvidenceLine] = Field(description="Evidence, line by line")
    regions: list[EvidenceRegion] = Field(description="What the reader read on the poster")
    text_summary: list[EvidenceLine] = Field(
        description="What the regions add up to, said under them (other text: how many "
        "counted against the poster, and how many the run allows)"
    )
    title_area: list[list[float]] | None = Field(
        description="Where the reader placed the title, in the frame of the 500 px file"
    )
    drawable: bool = Field(description="The polygons can be drawn on the picture")
    drawable_note: str | None = Field(description="Why the reader's boxes are not drawn")
    frame: Frame | None = Field(
        description="The 500 px file's size, the frame polygons are in; null when it is gone"
    )
    same_as: int | None = Field(
        description="For a duplicate: the candidate kept in its place, when it is known"
    )
    missing: list[str] = Field(description="What the run's record did not keep")
    provider: Provider = Field(default="tmdb", description="The poster source")
    creator: str | None = Field(
        default=None, description="Who made the poster, where its source names one (Mediux)"
    )

    @classmethod
    def build(
        cls,
        candidate_id: int,
        found: evidence.Explanation,
        *,
        frame: tuple[int, int] | None,
        same_as: int | None,
        provider: str = "tmdb",
        meta: dict[str, Any] | None = None,
    ) -> Self:
        return cls(
            candidate_id=candidate_id,
            provider=provider,  # type: ignore[arg-type]
            creator=creator_of(meta),
            group=found.group,
            heading=found.heading,
            reason=found.tag,
            sentence=found.sentence,
            lines=[EvidenceLine.model_validate(line) for line in found.lines],
            regions=[EvidenceRegion.model_validate(region) for region in found.regions],
            text_summary=[EvidenceLine.model_validate(line) for line in found.text_summary],
            title_area=found.title_area,
            drawable=found.drawable,
            drawable_note=found.drawable_note,
            frame=Frame(width=frame[0], height=frame[1]) if frame else None,
            same_as=same_as,
            missing=found.missing,
        )


class LargeCopy(BaseModel):
    large_image_url: str = Field(description="Where the copy is served")


class RunList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[RunItem]


class BatchRequest(BaseModel):
    scope: Scope | None = Field(
        default=None,
        description="never-run: eligible movies with no run; no-poster: with no poster; "
        "needs-poster: with no poster, no run awaiting review, and no run queued or running; "
        "all: every eligible movie",
    )
    movie_ids: list[int] | None = Field(default=None, min_length=1, max_length=1000)
    limit: int | None = Field(default=None, ge=1, description="With scope: at most this many")
    rerun: bool | None = Field(
        default=None, description="The movies are the Review list's: names the batch Rerun all"
    )

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        """Either ``scope`` or ``movie_ids``, and ``limit`` only with ``scope``."""
        if (self.scope is None) == (self.movie_ids is None) or (
            self.limit is not None and self.scope is None
        ):
            raise ValueError("Invalid request")
        return self


class BatchPreview(BaseModel):
    scope: Scope
    movies: int = Field(description="Movies a batch of this scope would cover now")


class BatchQueued(BaseModel):
    batch: JobItem = Field(description="The batch's parent job")
    movies: int = Field(description="Movies the request covered")
    queued: int = Field(
        description="Runs queued; a movie with a run already active is left out. "
        "0: nothing new was queued, and the batch has already succeeded"
    )


class DeployRequest(BaseModel):
    candidate_id: int | None = Field(default=None, description="Default: the run's pick")


class DeploymentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    movie_id: int
    action: Literal["deploy", "restore", "recover"]
    initiated_by: Literal["policy", "owner"]
    run_id: int | None
    run_type: RunType | None = Field(
        default=None,
        description="The type of the run the written poster came from, kept after the run is "
        "gone; null for a restore, a recovery, and an older deploy whose run was gone already",
    )
    candidate_id: int | None
    source_file: str | None
    provider: Provider | None = Field(
        default=None, description="Where the written poster came from; null for a restore"
    )
    creator: str | None = Field(
        default=None, description="Who made the written poster, where its source names one"
    )
    job_id: int | None
    file_name: str
    new_sha256: str | None = Field(description="Null when the write removed the poster")
    new_size_bytes: int | None
    previous_sha256: str | None = Field(description="Null when there was no poster")
    previous_origin: Literal["library", "marquee"] | None
    backup_file: str | None = Field(description="Relative to the backups directory")
    backup_image_url: str | None = Field(
        default=None,
        description="The backed-up previous poster (null when none was backed up)",
    )
    restores_deployment_id: int | None
    created_at: datetime

    @classmethod
    def build(cls, row: Deployment) -> Self:
        item = cls.model_validate(row)
        item.creator = creator_of(row.provider_meta)
        if row.backup_file and row.previous_sha256:
            item.backup_image_url = f"/api/deployments/{row.id}/backup"
        return item


class DeploymentList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[DeploymentItem]
