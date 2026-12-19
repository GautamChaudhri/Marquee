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
