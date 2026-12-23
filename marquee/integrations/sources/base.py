"""What the engine's fetch stage asks of an optional poster source, and what it reports.

An optional source (fanart.tv, Mediux) is given to the run as an object with a ``name``,
``list_posters`` (the movie's posters, no downloads), and ``download`` (the answer for one
poster's working file, which the engine passes through the download guard). Either may raise :class:`SourceSkippedError` (the source cannot be asked
now: off, no key) or any other exception (it failed); the run goes on without it and its
report says why. A movie the source does not know is an empty list, not a failure.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

import httpx

from marquee.integrations.sources.candidate import PosterCandidate

STATE_ASKED = "asked"
STATE_SKIPPED = "skipped"
STATE_FAILED = "failed"


UNEXPECTED_ANSWER = "Unexpected answer"
"""A source's answer Marquee could not read; the page names the source itself."""


class SourceSkippedError(Exception):
    """The source is not asked this run; the message says why (plain words)."""


class SourceFailedError(Exception):
    """The source was asked and did not give a usable answer; the message says why."""


class PosterSource(Protocol):
    name: str

    async def list_posters(self, tmdb_id: int) -> list[PosterCandidate]: ...

    async def download(self, candidate: PosterCandidate) -> httpx.Response: ...

    async def close(self) -> None: ...


@dataclass
class ProviderReport:
    """One source's part in one run."""

    state: str = STATE_ASKED
    reason: str | None = None
    found: int = 0
    downloaded: int = 0
    errors: int = 0
    error_samples: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def note_error(self, message: str) -> None:
        self.errors += 1
        if len(self.error_samples) < 3:
            self.error_samples.append(message[:200])


def skipped(reason: str) -> ProviderReport:
    return ProviderReport(state=STATE_SKIPPED, reason=reason)


class SkippedSource:
    """A source this run does not ask; its report says why (off, no key)."""

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason

    async def list_posters(self, tmdb_id: int) -> list[PosterCandidate]:
        raise SourceSkippedError(self.reason)

    async def download(self, candidate: PosterCandidate) -> httpx.Response:
        raise SourceSkippedError(self.reason)

    async def close(self) -> None:
        return None
