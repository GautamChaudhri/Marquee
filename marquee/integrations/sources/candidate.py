"""One poster candidate, whichever source it came from.

The engine reads the same fields of every candidate (``width``, ``height``,
``aspect_ratio``, ``language``, ``vote_average``, ``vote_count``) and names it by its file
name. A TMDB candidate is what TMDB's images route returns, as before. A candidate from
fanart.tv or Mediux carries the same fields, filled the way the engine expects of a TMDB
poster with no votes, plus where it came from: ``provider``, the provider's own reference
for the image, and what the provider said about it (``provider_meta``).

File names never collide between sources: TMDB's are its own (no hyphen in them),
fanart.tv's are ``fanart-<image id>.jpg``, Mediux's ``mediux-<asset uuid>.jpg``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

PROVIDER_TMDB = "tmdb"
PROVIDER_FANART = "fanart"
PROVIDER_MEDIUX = "mediux"
PROVIDERS = (PROVIDER_TMDB, PROVIDER_FANART, PROVIDER_MEDIUX)
OPTIONAL_PROVIDERS = (PROVIDER_FANART, PROVIDER_MEDIUX)

PROVIDER_LABELS = {PROVIDER_TMDB: "TMDB", PROVIDER_FANART: "fanart.tv", PROVIDER_MEDIUX: "Mediux"}
"""How each source is named in Marquee's text."""

ENGLISH = "en"


@dataclass
class PosterCandidate:
    """A single poster option, from any source."""

    file_path: str
    """TMDB's path (``/gnb54uIjX2M81c6RWPM4uQwulMt.jpg``), or ``/<file name>`` for the
    other sources; its last part is the file name the run uses."""
    width: int
    height: int
    aspect_ratio: float
    language: str | None
    """``en``, another ISO 639-1 code, or ``None`` for a poster without text."""
    vote_average: float
    vote_count: int
    provider: str = PROVIDER_TMDB
    provider_ref: str | None = None
    """The provider's id for the image: TMDB's file path, fanart.tv's image id, Mediux's
    asset uuid. ``None`` for TMDB means the file path."""
    provider_meta: dict[str, Any] = field(default_factory=dict)

    @property
    def file_name(self) -> str:
        return self.file_path.lstrip("/").split("/")[-1]

    @property
    def ref(self) -> str:
        return self.provider_ref if self.provider_ref is not None else self.file_path

    @property
    def creator(self) -> str | None:
        """The name of whoever made the poster, where the source says (Mediux)."""
        value = self.provider_meta.get("creator_username")
        return value if isinstance(value, str) and value else None

    def url(self, size: str = "original") -> str:
        """TMDB's CDN address for this poster at ``size``; only a TMDB candidate has sizes."""
        from marquee.integrations.sources.urls import tmdb_url  # noqa: PLC0415

        if self.provider != PROVIDER_TMDB:
            raise ValueError(f"a {self.provider} poster has no TMDB size")
        return tmdb_url(self.file_path, size)


def provider_of_file(file_name: str) -> str:
    """The source a run's file name belongs to, by its prefix."""
    stem = PurePosixPath(file_name).stem
    for provider in OPTIONAL_PROVIDERS:
        if stem.startswith(f"{provider}-"):
            return provider
    return PROVIDER_TMDB


def ledger_fields(candidate: PosterCandidate | None) -> dict[str, Any]:
    """What a run's archive row records about where a candidate came from."""
    if candidate is None:
        return {"provider": PROVIDER_TMDB, "provider_ref": None, "provider_meta": {}}
    return {
        "provider": candidate.provider,
        "provider_ref": candidate.ref,
        "provider_meta": dict(candidate.provider_meta),
    }


@dataclass(frozen=True)
class SourceRef:
    """A stored candidate's source, enough to name any of its files (no address is stored)."""

    source_file: str
    provider: str = PROVIDER_TMDB
    provider_ref: str | None = None
    provider_meta: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    @property
    def ref(self) -> str:
        return self.provider_ref if self.provider_ref is not None else self.source_file

    @property
    def creator(self) -> str | None:
        value = self.provider_meta.get("creator_username")
        return value if isinstance(value, str) and value else None
