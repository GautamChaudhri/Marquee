"""Text profiles as the text gate sees them: the elements, the rules, and the profile.

A text profile is a name and one rule per element of a poster's text: ``required``,
``optional``, or ``not_allowed``. The two built-ins (``title_only`` and ``textless``) hand
the gate only their mode, exactly as they always have, so every decision and every trace
under them is what it was before custom profiles. A custom profile hands the gate its rules
(:meth:`TextProfile.gate_payload`), and only that payload reaches the gate's rules for them
(``ocr_filter.effective_gate_knobs``).

Profiles are kept in the database and chosen by ``marquee/library/text_profiles.py``; this
module knows nothing of either.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from marquee.logging import PlainMessageError

REQUIRED = "required"
OPTIONAL = "optional"
NOT_ALLOWED = "not_allowed"
RULES: tuple[str, ...] = (REQUIRED, OPTIONAL, NOT_ALLOWED)
ALLOWING: frozenset[str] = frozenset({REQUIRED, OPTIONAL})
"""The rules under which an element may be on a poster."""

ELEMENTS: tuple[str, ...] = (
    "title",
    "tagline",
    "billing",
    "director",
    "studio",
    "rating",
    "format",
    "other",
)
"""Every element of a poster's text, in the order they are shown everywhere."""

ELEMENT_RULES: dict[str, tuple[str, ...]] = {
    element: (OPTIONAL, NOT_ALLOWED) if element == "other" else RULES for element in ELEMENTS
}
"""The rules each element takes. Other text cannot be required: it is whatever no other
element claims, so requiring it would require nothing in particular."""

TITLE_ONLY = "title_only"
TEXTLESS = "textless"
BUILTIN_KEYS: tuple[str, ...] = (TITLE_ONLY, TEXTLESS)


INVALID_REQUEST = "Invalid request"
"""For rules no page sends; the detail says what is wrong with them."""


class TextProfileError(PlainMessageError, ValueError):
    """Rules that are not a profile: an unknown element or rule, or a rule an element does
    not take."""


def checked_rules(rules: Mapping[str, Any]) -> dict[str, str]:
    """``rules`` as a profile keeps them: only the elements that are not ``not_allowed``, in
    element order. Raises :class:`TextProfileError` for anything else."""
    if not isinstance(rules, Mapping):
        raise TextProfileError(INVALID_REQUEST, "rules: a map of element to rule")
    unknown = [element for element in rules if element not in ELEMENT_RULES]
    if unknown:
        raise TextProfileError(INVALID_REQUEST, f"rules: unknown element {unknown[0]!r}")
    kept: dict[str, str] = {}
    for element in ELEMENTS:
        if element not in rules:
            continue
        rule = rules[element]
        if rule not in ELEMENT_RULES[element]:
            raise TextProfileError(
                INVALID_REQUEST,
                f"rules: {element} takes one of {', '.join(ELEMENT_RULES[element])}",
            )
        if rule != NOT_ALLOWED:
            kept[element] = rule
    return kept


@dataclass(frozen=True)
class TextProfile:
    """One text profile: its key (``title_only``, ``textless``, or ``custom-<id>``), its name,
    whether it is a built-in, and its rules (only the elements it allows)."""

    key: str
    name: str
    builtin: bool = False
    rules: Mapping[str, str] = field(default_factory=dict)

    @property
    def id(self) -> str:
        """The profile's key, by the name the gate's trace records it under."""
        return self.key

    def rule(self, element: str) -> str:
        return self.rules.get(element, NOT_ALLOWED)

    def full_rules(self) -> dict[str, str]:
        """Every element's rule, in element order."""
        return {element: self.rule(element) for element in ELEMENTS}

    def gate_payload(self) -> dict[str, Any]:
        """What the text gate is handed (pickled into its worker processes). A built-in
        pins only its mode, as before; a custom profile hands its rules."""
        if self.builtin:
            return {"mode": self.key}
        return {"mode": "custom", "rules": dict(checked_rules(self.rules))}


TITLE_ONLY_PROFILE = TextProfile(TITLE_ONLY, "Title only", True, {"title": REQUIRED})
TEXTLESS_PROFILE = TextProfile(TEXTLESS, "Textless", True, {})
BUILTINS: dict[str, TextProfile] = {
    TITLE_ONLY: TITLE_ONLY_PROFILE,
    TEXTLESS: TEXTLESS_PROFILE,
}


@dataclass
class OcrGateContext:
    """One movie's inputs for the text gate, resolved once per run.

    Carries TMDB's metadata (director, studios, tagline, titles), the run's text profile, and the
    movie's additional allowed text (``extra_allowed``: phrases always optional, under any
    profile), so every pipeline path builds the ``PosterTextFilter`` the same way.
    """

    director: str | None = None
    studios: list[str] | None = None
    tagline: str | None = None
    tmdb_titles: dict[str, Any] | None = None
    profile: TextProfile | None = None
    extra_allowed: list[str] = field(default_factory=list)
    scope: str = "movie"
    season_number: int | None = None
    season_title: str | None = None

    @classmethod
    def from_movie(cls, movie: Any, profile: TextProfile | None = None) -> OcrGateContext:
        """The gate inputs from a movie's metadata (detached-safe scalars), with the run's
        profile (Title only when none is given)."""
        return cls(
            director=getattr(movie, "director", None),
            studios=getattr(movie, "production_companies_json", None),
            tagline=getattr(movie, "tagline", None),
            tmdb_titles=getattr(movie, "tmdb_titles", None),
            profile=profile or TITLE_ONLY_PROFILE,
            scope="movie",
        )

    @classmethod
    def default(cls) -> OcrGateContext:
        """Title only, no movie metadata (direct and test paths)."""
        return cls(profile=TITLE_ONLY_PROFILE, scope="movie")
