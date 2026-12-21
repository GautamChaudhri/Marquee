"""The ``poster_large`` job: it names each poster's source to the fetch."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from marquee.artwork import large
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs.handlers import poster_large
from marquee.jobs.registry import JobContext, PermanentJobError
from marquee.library import proxy_settings

MEDIUX_ID = "0b0e5b0e-0000-4000-8000-000000000000"
FOLDER = "00000007-dune"


def _context(payload: dict[str, Any]) -> JobContext:
    return JobContext(1, payload, threading.Event(), lambda *_: None)


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[SourceRef], dict[str, Any]]]:
    calls: list[tuple[str, list[SourceRef], dict[str, Any]]] = []

    async def no_proxy() -> None:
        return None

    # The proxy saved on the Settings page is read from the database; none here.
    monkeypatch.setattr(proxy_settings, "resolve_with_own_engine", no_proxy)

    async def fake_fetch(
        run_folder: str, sources: list[SourceRef], **options: Any
    ) -> large.LargeCopies:
        calls.append((run_folder, sources, options))
        return large.LargeCopies(saved=[source.source_file for source in sources])

    monkeypatch.setattr(large, "fetch_large", fake_fetch)
    return calls


async def test_each_poster_is_fetched_from_its_own_source(fetched) -> None:
    meta = {"extension": "png", "width": 2000, "creator_username": "someone"}
    result = await poster_large.poster_large(
        _context(
            {
                "run_id": 7,
                "run_folder": FOLDER,
                "files": ["a.jpg", f"mediux-{MEDIUX_ID}.jpg", "fanart-12.jpg"],
                "sources": {
                    "a.jpg": {"provider": "tmdb", "provider_ref": "/a.jpg", "provider_meta": {}},
                    f"mediux-{MEDIUX_ID}.jpg": {
                        "provider": "mediux",
                        "provider_ref": MEDIUX_ID,
                        "provider_meta": meta,
                    },
                    "fanart-12.jpg": {
                        "provider": "fanart",
                        "provider_ref": "12",
                        "provider_meta": {"path": "/fanart/movies/1/movieposter/x-12.jpg"},
                    },
                },
            }
        )
    )
    assert result == {"saved": 3, "failed": 0}
    [(folder, sources, options)] = fetched
    assert folder == FOLDER
    # No source cache: what the run fetched is gone, so every copy is a fresh download.
    assert options.get("source_cache") is None
    assert [(s.source_file, s.provider, s.provider_ref) for s in sources] == [
        ("a.jpg", "tmdb", "/a.jpg"),
        (f"mediux-{MEDIUX_ID}.jpg", "mediux", MEDIUX_ID),
        ("fanart-12.jpg", "fanart", "12"),
    ]
    assert sources[1].provider_meta == meta


async def test_a_file_with_no_named_source_is_tmdbs(fetched) -> None:
    await poster_large.poster_large(_context({"run_folder": FOLDER, "files": ["a.jpg"]}))
    [(_, sources, _options)] = fetched
    assert sources == [SourceRef("a.jpg")]
    assert sources[0].provider == "tmdb" and sources[0].ref == "a.jpg"


@pytest.mark.parametrize(
    "payload",
    [
        {"files": ["a.jpg"]},
        {"run_folder": "../etc", "files": ["a.jpg"]},
        {"run_folder": FOLDER, "files": "a.jpg"},
        {"run_folder": FOLDER, "files": ["a.jpg"], "sources": ["a.jpg"]},
        {"run_folder": FOLDER, "files": ["a.jpg"], "sources": {"a.jpg": "tmdb"}},
        {"run_folder": FOLDER, "files": ["a.jpg"], "sources": {"a.jpg": {"provider": "other"}}},
    ],
    ids=["no-folder", "a-path", "files-not-a-list", "sources-a-list", "source-a-word", "provider"],
)
async def test_a_malformed_payload_is_refused_for_good(fetched, payload) -> None:
    with pytest.raises(PermanentJobError):
        await poster_large.poster_large(_context(payload))
    assert fetched == []
