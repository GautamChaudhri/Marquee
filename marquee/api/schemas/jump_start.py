"""What the jump start routes take and answer."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class JumpStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hand_picked: StrictBool | None = Field(
        default=None,
        description="Whether the library's posters are the owner's own choices. Required the "
        "first time when the library holds posters that could be read; without it, the answer "
        "given before stands",
    )


class JumpStartFinish(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_type: Literal["ranked", "unranked"]


class JumpStartProblem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["runs", "library", "profile"] = Field(
        description="What is held up: the queue of runs, the read of the library's posters, or "
        "the build of the taste profile"
    )
    text: str


class JumpStartStatus(BaseModel):
    """Where jump start stands. All but ``state`` and ``hand_picked`` is worked out now."""

    model_config = ConfigDict(from_attributes=True)

    state: Literal["off", "active", "stopped", "complete"]
    phase: Literal["collecting", "building", "ready"] | None = Field(
        description="While active: posters are being chosen, the profile is being built, or it "
        "is built; null otherwise"
    )
    target: int = Field(description="Liked posters a first taste profile needs")
    liked: int = Field(description="Liked training posters now")
    movies: int = Field(description="Movies that can be run")
    available: int = Field(description="Movies jump start may still queue a run of")
    hand_picked: bool | None = Field(
        description="The owner's answer about the library's posters; null when never asked"
    )
    library_posters: int = Field(description="Library posters a first profile could learn from")
    reading: bool = Field(
        description="Whether the library's posters are being read, or the read is queued; runs "
        "are queued once it ends"
    )
    locked: bool = Field(description="Whether Run type is held at unranked")
    problem: JumpStartProblem | None = Field(
        description="What keeps jump start from going on by itself, if anything does"
    )
