"""The fanart.tv client against made-up answers (no key exists yet; no network)."""

from __future__ import annotations

import httpx
import pytest

from marquee.integrations.fanart.client import FanartClient, FanartKeyError, parse_posters
from marquee.integrations.sources.base import SourceFailedError

ASSETS = "https://assets.fanart.tv/fanart/movies/562/movieposter"
ANSWER = {
    "name": "Die Hard",
    "tmdb_id": "562",
    "movieposter": [
        {
            "id": "101",
            "url": f"{ASSETS}/die-hard-1.jpg",
            "lang": "en",
            "likes": "3",
            "width": "1000",
            "height": "1426",
        },
        {"id": "102", "url": f"{ASSETS}/die-hard-2.jpg", "lang": "00", "likes": "9"},
        {"id": "103", "url": f"{ASSETS}/die-hard-3.jpg", "lang": "de", "likes": "20"},
        {"id": "104", "url": "die-hard-4.jpg", "lang": "en", "likes": "1"},
        {"id": "105", "url": "https://elsewhere.example/fanart/x.jpg", "lang": "en"},
        {"id": "../6", "url": f"{ASSETS}/die-hard-6.jpg", "lang": "en"},
        "not an entry",
    ],
}


def test_english_and_textless_posters_most_liked_first() -> None:
    posters = parse_posters(ANSWER)
    assert [p.file_name for p in posters] == ["fanart-102.jpg", "fanart-101.jpg"]
    textless, english = posters
    assert (english.language, textless.language) == ("en", None)
    assert english.provider == "fanart"
    assert english.provider_ref == "101"
    assert english.provider_meta["path"] == "/fanart/movies/562/movieposter/die-hard-1.jpg"
    assert (english.vote_average, english.vote_count) == (0.0, 0)
    # A size the entry leaves out is fanart.tv's upload rule.
    assert (textless.width, textless.height) == (1000, 1426)
    assert textless.aspect_ratio == pytest.approx(1000 / 1426)


def test_an_answer_that_is_not_a_movie_fails() -> None:
    with pytest.raises(SourceFailedError):
        parse_posters(["nope"])
    with pytest.raises(SourceFailedError):
        parse_posters({"movieposter": "nope"})


def _client(handler, **kwargs) -> FanartClient:  # noqa: ANN001
    return FanartClient(
        "project-key-1234",
        kwargs.pop("personal", None),
        transport=httpx.MockTransport(handler),
        retries=0,
        **kwargs,
    )


async def test_the_keys_go_as_query_parameters_and_a_known_movie_lists_posters() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ANSWER)

    client = _client(handler, personal="personal-key-5678")
    try:
        posters = await client.list_posters(562)
    finally:
        await client.close()
    assert len(posters) == 2
    assert seen[0].url.path == "/v3.2/movies/562"
    assert seen[0].headers["api-key"] == "project-key-1234"
    assert seen[0].headers["client-key"] == "personal-key-5678"


async def test_no_request_address_holds_either_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.startswith("/v3.2/"):
            return httpx.Response(200, json=ANSWER)
        return httpx.Response(200, content=b"jpeg", headers={"content-type": "image/jpeg"})

    client = _client(handler, personal="personal-key-5678")
    try:
        posters = await client.list_posters(562)
        await client.download(posters[0])
    finally:
        await client.close()
    assert len(seen) == 2
    for request in seen:
        assert "project-key-1234" not in str(request.url)
        assert "personal-key-5678" not in str(request.url)
        assert not request.url.query
    # The image host is not fanart.tv's API: the keys are not sent there at all.
    assert "api-key" not in seen[1].headers
    assert "client-key" not in seen[1].headers


async def test_without_a_personal_key_only_the_project_key_is_sent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ANSWER)

    client = _client(handler)
    try:
        await client.list_posters(562)
    finally:
        await client.close()
    assert seen[0].headers["api-key"] == "project-key-1234"
    assert "client-key" not in seen[0].headers


async def test_an_unknown_movie_is_no_posters() -> None:
    client = _client(lambda _r: httpx.Response(404, json={"status": "error"}))
    try:
        assert await client.list_posters(1) == []
    finally:
        await client.close()


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_is_a_key_error(status: int) -> None:
    client = _client(lambda _r: httpx.Response(status))
    try:
        with pytest.raises(FanartKeyError):
            await client.list_posters(562)
    finally:
        await client.close()


async def test_a_server_error_or_non_json_fails() -> None:
    for answer in (httpx.Response(500), httpx.Response(200, text="<html>")):
        client = _client(lambda _r, a=answer: a)
        try:
            with pytest.raises(SourceFailedError):
                await client.list_posters(562)
        finally:
            await client.close()


async def test_download_fetches_the_original_on_the_asset_host() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"jpeg", headers={"content-type": "image/jpeg"})

    client = _client(handler)
    try:
        poster = parse_posters(ANSWER)[1]
        response = await client.download(poster)
    finally:
        await client.close()
    assert response.content == b"jpeg"
    assert seen == [f"{ASSETS}/die-hard-1.jpg"]
