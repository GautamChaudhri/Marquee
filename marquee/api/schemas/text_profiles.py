"""Text profiles: which text a poster may carry, by name. The elements and the rules they
take come from the engine (``marquee/pipeline/text_profiles.py``), the one place they live."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Rule = Literal["required", "optional", "not_allowed"]
OtherRule = Literal["optional", "not_allowed"]
Element = Literal["title", "tagline", "billing", "director", "studio", "rating", "format", "other"]


class Reliability(BaseModel):
    """Posters accepted under the rule that held only the allowed text, of those sampled."""

    fit: int
    sample: int


class TextRules(BaseModel):
    """One rule per element: every element, in element order."""

    title: Rule
    tagline: Rule
    billing: Rule
    director: Rule
    studio: Rule
    rating: Rule
    format: Rule
    other: OtherRule


class TextRulesInput(BaseModel):
    """Rules for any of the elements; an element left out is not allowed. Other text takes
    ``optional`` or ``not_allowed`` only."""

    model_config = ConfigDict(extra="forbid")

    title: Rule | None = None
    tagline: Rule | None = None
    billing: Rule | None = None
    director: Rule | None = None
    studio: Rule | None = None
    rating: Rule | None = None
    format: Rule | None = None
    other: OtherRule | None = None


class TextProfileEntry(BaseModel):
    id: int
    key: str = Field(description="title_only, textless, or custom-<id>")
    name: str
    builtin: bool
    active: bool
    rules: TextRules
    reliability: Reliability | None = Field(description="The profile's own measured figure")
    movies: int = Field(default=0, description="Movies that override with this profile")


class TextElement(BaseModel):
    key: Element
    rules: list[Rule] = Field(description="The rules this element takes")
    reliability: Reliability | None = Field(description="Measured for this element alone")


class TextProfileList(BaseModel):
    profiles: list[TextProfileEntry] = Field(
        description="The built-ins first (Title only, Textless), then the custom ones by name"
    )
    elements: list[TextElement] = Field(description="Every element, in element order")


class TextProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="1 to 64 characters after trimming; unique, case ignored")
    rules: TextRulesInput


class TextProfileUpdate(BaseModel):
    """A new name, new rules, or both."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    rules: TextRulesInput | None = None


class ProfileRef(BaseModel):
    id: int
    name: str


class TextSettingsRun(BaseModel):
    """The movie's run awaiting review against its text policy now."""

    state: Literal["none", "current", "stale", "rerun_required"] = Field(
        description="none: no run awaiting review; current: sorted with this policy; stale: "
        "sorted with another and can be re-sorted; rerun_required: sorted with another and "
        "cannot be (reason says why)"
    )
    run_id: int | None = None
    sorted_with: str | None = Field(
        default=None, description="The name of the profile the run is sorted with"
    )
    reason: str | None = Field(
        default=None,
        description='Why it cannot be re-sorted, as a phrase without "Rerun required"',
    )


class MovieTextSettingsInfo(BaseModel):
    movie_id: int
    profile_id: int | None = Field(
        description="The profile that overrides the active one for this movie; null: none"
    )
    extra_allowed: list[str] = Field(description="Additional allowed text, always optional")
    effective: TextProfileEntry = Field(description="The profile the movie's runs use")
    active: TextProfileEntry = Field(description="The active profile")
    run: TextSettingsRun


class MovieTextSettingsUpdate(BaseModel):
    """Both settings at once. Each phrase is 1 to 80 characters after trimming, at most 10,
    none twice (case ignored)."""

    model_config = ConfigDict(extra="forbid")

    profile_id: int | None
    extra_allowed: list[str]


class MovieTextSettingsSaved(MovieTextSettingsInfo):
    result: Literal["resorted", "rerun_required", "nothing"] = Field(
        description="What the save did to the movie's run awaiting review"
    )
    ranked_before: int | None = None
    ranked_after: int | None = None
    large_job_id: int | None = Field(
        default=None, description="The job fetching large copies of newly ranked posters"
    )


class Resorted(BaseModel):
    run_id: int
    ranked_before: int
    ranked_after: int
    large_job_id: int | None = None


class ReviewTextProfile(BaseModel):
    """What changing the active profile could apply to."""

    active: ProfileRef
    count: int = Field(
        description="Movies awaiting review with no override whose run is not sorted with "
        "their policy now"
    )


class ReviewApplied(BaseModel):
    resorted: int
    queued: int = Field(description="Movies whose runs could not be re-sorted, queued to run")
    batch_job_id: int | None = None
