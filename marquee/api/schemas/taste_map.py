"""The taste map's responses. None of them carries a path."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from marquee.api.schemas.evaluation import ExemplarSource, Outcome
from marquee.api.schemas.jobs import JobItem


class MapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fresh: bool = Field(
        default=False,
        description="Draw the map again from scratch, not starting from the previous map",
    )


class MapMeasures(BaseModel):
    """Measured values of the poster (null where it has none: disliked posters have none)."""

    darkness: float | None
    global_colorfulness: float | None
    aesthetic: float | None
    face_count: float | None


class MapNeighbour(BaseModel):
    exemplar_id: int
    similarity: float = Field(description="Cosine similarity, three decimals")


class MapLanding(BaseModel):
    """Where the movie's hand pick landed in the newest succeeded blind evaluation."""

    outcome: Outcome
    card: int | None
    same_design: bool | None


class MapPoint(BaseModel):
    exemplar_id: int
    movie_id: int
    title: str
    year: int | None
    genres: list[str]
    liked: bool
    source: ExemplarSource
    event_id: int | None = Field(description="The answer it came from (feedback only)")
    state: Literal["active", "superseded", "revoked", "removed"]
    ended_by_event_id: int | None
    image_url: str
    pos2: list[float] = Field(min_length=2, max_length=2, description="x, y; four decimals")
    pos3: list[float] = Field(min_length=3, max_length=3, description="x, y, z; four decimals")
    group: int | None = Field(description="Null when the map has no groups (under 12 posters)")
    measures: MapMeasures
    nearest: list[MapNeighbour] = Field(description="Nearest first, by cosine similarity")
    landing: MapLanding | None = Field(description="Null when the movie has no result")


class MapGroup(BaseModel):
    id: int
    name: str
    size: int


class MapEvaluation(BaseModel):
    id: int
    finished_at: datetime | None


class TasteMap(BaseModel):
    state: Literal["ready", "none", "too_few", "no_profile"] = Field(
        description="ready: a map exists; none: no map yet; too_few: under 5 posters; "
        "no_profile: no active taste profile"
    )
    current: bool = Field(
        description="Whether the map shown is the active profile's (an older map is shown "
        "while the new one is built)"
    )
    job: JobItem | None = Field(
        description="The newest map job while it is queued or running, or when it failed "
        "after the map shown was built"
    )
    method: Literal["umap", "pca"] | None
    fallback: str | None = Field(description="Why the map is PCA when UMAP was asked for")
    built_at: datetime | None
    profile_id: int | None = Field(description="The profile the map shown was built for")
    left_out: int = Field(description="Rows of the map tied to no exemplar, left out")
    points: list[MapPoint]
    groups: list[MapGroup]
    evaluation: MapEvaluation | None = Field(
        description="The evaluation the landings come from, or null"
    )
