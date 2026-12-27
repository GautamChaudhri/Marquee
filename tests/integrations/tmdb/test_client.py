"""What the sync reads of TMDB's answer for one movie. No network."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from marquee.integrations.tmdb.client import MovieDetails, TMDBClient

ANSWER = {
    "original_title": "2010",
    "origin_country": ["US"],
    "tagline": "We are not alone.",
    "production_companies": [{"name": "Metro-Goldwyn-Mayer"}],
    "credits": {"crew": [{"job": "Director", "name": "Peter Hyams"}]},
    "alternative_titles": {
        "titles": [
            {"iso_3166_1": "US", "title": "2010: The Year We Make Contact", "type": ""},
            {"iso_3166_1": "CN", "title": "2010太空漫游", "type": "translated"},
            {"iso_3166_1": "US", "title": None},
            "not an entry",
        ]
    },
}


async def _details(answer: Any) -> tuple[MovieDetails, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, content=json.dumps(answer))

    client = TMDBClient(read_access_token="token", transport=httpx.MockTransport(respond))
    await client.connect()
    asked.clear()
    try:
        return await client.get_movie_details(284), asked
    finally:
        await client.disconnect()


async def test_one_request_gives_the_details_and_every_title_as_tmdb_has_it() -> None:
    details, asked = await _details(ANSWER)
    (request,) = asked
    assert request.url.path.endswith("/movie/284")
    assert request.url.params["append_to_response"] == "credits,alternative_titles"
    assert (details.director, details.tagline) == ("Peter Hyams", "We are not alone.")
    assert details.titles == {
        "original_title": "2010",
        "origin_country": ["US"],
        "alternative_titles": [
            {"iso_3166_1": "US", "title": "2010: The Year We Make Contact", "type": ""},
            {"iso_3166_1": "CN", "title": "2010太空漫游", "type": "translated"},
        ],
    }


@pytest.mark.parametrize(
    "answer",
    [{}, {"alternative_titles": None, "origin_country": "US"}, {"alternative_titles": {}}],
)
async def test_an_answer_without_titles_is_an_empty_record(answer: dict) -> None:
    details, _ = await _details(answer)
    assert details.titles == {
        "original_title": None,
        "origin_country": [],
        "alternative_titles": [],
    }
