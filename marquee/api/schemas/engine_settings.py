"""The Settings page's Engine tab: the engine values, what the newest blind evaluation
measured, and the estimate for other ranking weights. The bounds come from the engine
settings store (``library/engine_settings.py``), the one place they live."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from marquee.library.engine_settings import SPECS, WEIGHT_HIGH, WEIGHT_LOW

TextMode = Literal["title_only", "custom"]
"""The offered text modes (``engine_settings.OFFERED_TEXT_MODES``)."""
TextCategory = Literal["studio"]
"""The offered categories (``engine_settings.OFFERED_TEXT_CATEGORIES``)."""
LearnedCorrection = Literal["auto", "off"]

Weight = Annotated[StrictFloat | StrictInt, Field(ge=WEIGHT_LOW, le=WEIGHT_HIGH)]


def _bounds(key: str) -> dict[str, float]:
    return {"ge": SPECS[key].low, "le": SPECS[key].high}


class EngineWeights(BaseModel):
    """The eleven ranking weights, by the feature names the Review page uses."""

    knn_sim: float = Field(description="Taste match")
    taste_typicality: float = Field(description="Typicality")
    dino_knn: float = Field(description="Style match")
    aesthetic: float = Field(description="Aesthetic")
    quality_artifacts: float = Field(description="File quality")
    sharpness: float = Field(description="Sharpness")
    title_colorfulness: float = Field(description="Title colour")
    face_area: float = Field(description="Faces")
    text_residual: float = Field(description="Minimal extra text")
    official_family: float = Field(description="Official artwork")
    provenance: float = Field(description="TMDB rating")


class EngineWeightsInput(BaseModel):
    """All eleven ranking weights, each from 0 to 0.4; at least one above 0."""

    model_config = ConfigDict(extra="forbid")

    knn_sim: Weight
    taste_typicality: Weight
    dino_knn: Weight
    aesthetic: Weight
    quality_artifacts: Weight
    sharpness: Weight
    title_colorfulness: Weight
    face_area: Weight
    text_residual: Weight
    official_family: Weight
    provenance: Weight


class EngineValues(BaseModel):
    """The engine values: in effect (saved, else the environment's or the code's default),
    or the code's defaults."""

    text_mode: TextMode = Field(description="Text a poster may carry")
    text_allowed: list[TextCategory] = Field(description="Allowed besides the title (custom)")
    learned_correction: LearnedCorrection = Field(description="auto: SCORER auto; off: weighted")
    weights: EngineWeights
    min_width: int = Field(description="GATE_MIN_WIDTH, in pixels")
    min_aesthetic: float = Field(description="GATE_MIN_AESTHETIC")
    min_aesthetic_rescued: float = Field(description="GATE_MIN_AESTHETIC_RESCUED")
    group_similarity: float = Field(description="STACK_SIM_THRESHOLD")
    small_copy_retry: bool = Field(description="OCR_SMALL_COPY_RETRY")
    second_read_rule: bool = Field(description="OCR_SECOND_READ_RULE")
    title_piece_rule: bool = Field(description="OCR_TITLE_PIECE_RULE")


class EngineSettingsUpdate(BaseModel):
    """Any subset of the engine values. All or nothing: one bad value refuses the save, and
    so does a result whose minimum with a strong taste match is above the plain minimum."""

    model_config = ConfigDict(extra="forbid")

    text_mode: TextMode | None = None
    text_allowed: list[TextCategory] | None = None
    learned_correction: LearnedCorrection | None = None
    weights: EngineWeightsInput | None = None
    min_width: Annotated[StrictInt, Field(**_bounds("engine_min_width"))] | None = None
    min_aesthetic: (
        Annotated[StrictFloat | StrictInt, Field(**_bounds("engine_min_aesthetic"))] | None
    ) = None
    min_aesthetic_rescued: (
        Annotated[StrictFloat | StrictInt, Field(**_bounds("engine_min_aesthetic_rescued"))] | None
    ) = None
    group_similarity: (
        Annotated[StrictFloat | StrictInt, Field(**_bounds("engine_group_similarity"))] | None
    ) = None
    small_copy_retry: StrictBool | None = None
    second_read_rule: StrictBool | None = None
    title_piece_rule: StrictBool | None = None


class EngineFigures(BaseModel):
    """The blind evaluation's headline, over the hand picks evaluated."""

    top_pick: int = Field(description="The top pick is the owner's design")
    first_three: int = Field(description="The owner's design is among the first 3 designs")
    first_five: int = Field(description="The owner's design is among the first 5 designs")
    total: int = Field(description="Hand picks evaluated")


class EngineEvaluation(BaseModel):
    id: int
    figures: EngineFigures


class LearnedCorrectionProgress(BaseModel):
    answered: int = Field(description="Movies answered on the Review page that it learns from")
    needed: int = Field(description="Movies it needs before it can be trained")
    in_use: bool


class EngineSettingsInfo(BaseModel):
    values: EngineValues
    defaults: EngineValues = Field(description="The code's defaults: what Reset puts back")
    text_modes: list[TextMode] = Field(description="The text modes offered")
    measured: bool = Field(
        description="The newest succeeded blind evaluation ran with the values in effect"
    )
    evaluation: EngineEvaluation | None = Field(
        description="The newest succeeded blind evaluation and its headline"
    )
    learned_correction: LearnedCorrectionProgress


class EngineEstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: EngineWeightsInput


class EngineEstimate(BaseModel):
    """The newest blind evaluation's runs scored again: no GPU, nothing written."""

    evaluation_id: int
    weights: EngineFigures = Field(description="With the weights asked about")
    defaults: EngineFigures = Field(description="With the code's default weights")
    missing: int = Field(
        description="Ranked hand picks whose run is no longer kept: counted as misses"
    )
