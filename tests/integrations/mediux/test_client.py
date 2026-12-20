"""The Mediux client against answers recorded from the live service on 2026-12-19
(trimmed), and made-up failures. No network."""

from __future__ import annotations

import httpx
import pytest

from marquee.integrations.mediux import client as mediux
from marquee.integrations.mediux.client import MediuxClient, parse_config, parse_posters
from marquee.integrations.sources.base import SourceFailedError
from marquee.integrations.sources.http import USER_AGENT


def _poster(asset: str, language: str | None, width: int, ext: str, user: str) -> dict:
    return {
        "id": asset,
        "extension": ext,
        "language": language,
        "edition": "theatricalCut",
        "width": width,
        "height": width * 3 // 2,
        "fileSize": 1611662,
        "set": {"kind": "collectionSet", "id": 51082},
        "creator": {"id": "b1ac8c4d-088b-4bc8-83e0-9684b35d9f90", "username": user},
        "createdAt": "2026-05-26T02:42:20.000Z",
        "updatedAt": "2026-05-26T02:42:20.000Z",
    }


GERMAN = "9741aab5-1a4a-4639-b5de-daf546869938"
WIDE = "fc8b7510-6738-45b7-97bb-cfddd3612f70"
PNG = "6e0e3d9f-51e1-4e6c-bb1b-ced5a9177e4e"
TEXTLESS = "47ce41fd-8e30-48e0-9a1d-aa20bc3f11b3"
ASSETS = {
    "data": {
        "posters": [
            _poster(GERMAN, "de", 1000, "jpg", "MrMagixx"),
            _poster(WIDE, "en", 2000, "jpg", "sexten"),
            _poster(PNG, "en", 2000, "png", "r3draid3r04"),
            _poster(TEXTLESS, "xx", 1000, "jpg", "Pejamas"),
            _poster("not-a-uuid", "en", 1000, "jpg", "x"),
            {**_poster("db51b6da-2a41-4026-add8-0dcfa4d5cf5f", None, 1000, "gif", "y")},
        ],
        "backdrops": [],
    }
}
CONFIG = {"data": {"images": {"areas": {"assets": {"jpg": True}, "users": {"jpg": False}}}}}


def test_config_says_whether_the_jpg_rendition_is_served() -> None:
    assert parse_config(CONFIG).jpg is True
    off = {"data": {"images": {"areas": {"assets": {"jpg": False}}}}}
    assert parse_config(off).jpg is False
    with pytest.raises(SourceFailedError):
        parse_config({"data": {}})


def test_english_textless_and_unlabelled_posters_with_their_creator() -> None:
    posters = parse_posters(ASSETS, jpg=True)
    assert [p.provider_ref for p in posters] == [WIDE, PNG, TEXTLESS]
    wide, png, textless = posters
    assert wide.file_name == f"mediux-{WIDE}.jpg"
    assert (wide.language, textless.language) == ("en", None)
    assert wide.creator == "sexten"
    assert wide.provider_meta["working"] == "jpg"
    assert png.provider_meta["extension"] == "png"
    assert textless.provider_meta["set_kind"] == "collectionSet"
    assert (wide.vote_average, wide.vote_count) == (0.0, 0)
    assert parse_posters(ASSETS, jpg=False)[0].provider_meta["working"] == "original"


def _handler(routes: dict[str, httpx.Response], seen: list[httpx.Request]):  # noqa: ANN202
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return routes.get(request.url.path, httpx.Response(404))

    return handler


@pytest.fixture(autouse=True)
def _no_cached_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mediux, "_config_cache", None)


async def test_a_run_looks_the_movie_up_then_asks_its_assets_once() -> None:
    seen: list[httpx.Request] = []
    routes = {
        "/movies/tmdb/562": httpx.Response(
            302, headers={"location": "https://api.mediux.io/movies/562"}
        ),
        "/config": httpx.Response(200, json=CONFIG),
        "/movies/562/assets": httpx.Response(200, json=ASSETS),
    }
    client = MediuxClient(transport=httpx.MockTransport(_handler(routes, seen)), retries=0)
    try:
        posters = await client.list_posters(562)
        await client.list_posters(562)
    finally:
        await client.close()
    assert len(posters) == 3
    paths = [r.url.path for r in seen]
    # The configuration is asked once per process, not per title.
    assert paths.count("/config") == 1
    assert paths.count("/movies/562/assets") == 2
    assert all(r.headers["user-agent"] == USER_AGENT for r in seen)


async def test_a_movie_mediux_does_not_know_is_no_posters() -> None:
    seen: list[httpx.Request] = []
    client = MediuxClient(transport=httpx.MockTransport(_handler({}, seen)), retries=0)
    try:
        assert await client.list_posters(1) == []
    finally:
        await client.close()
    assert [r.url.path for r in seen] == ["/movies/tmdb/1"]


async def test_a_redirect_elsewhere_or_an_error_fails() -> None:
    for answer in (
        httpx.Response(302, headers={"location": "https://evil.example/movies/1"}),
        httpx.Response(302, headers={"location": "/shows/1"}),
        httpx.Response(500),
    ):
        seen: list[httpx.Request] = []
        client = MediuxClient(
            transport=httpx.MockTransport(_handler({"/movies/tmdb/1": answer}, seen)), retries=0
        )
        try:
            with pytest.raises(SourceFailedError):
                await client.list_posters(1)
        finally:
            await client.close()


async def test_download_fetches_the_jpg_rendition() -> None:
    seen: list[httpx.Request] = []
    rendition = f"/assets/jpg/{WIDE}.jpg"
    routes = {rendition: httpx.Response(200, content=b"x", headers={"content-type": "image/jpeg"})}
    client = MediuxClient(transport=httpx.MockTransport(_handler(routes, seen)), retries=0)
    try:
        response = await client.download(parse_posters(ASSETS, jpg=True)[0])
    finally:
        await client.close()
    assert response.content == b"x"
    assert str(seen[0].url) == f"https://img.mediux.io{rendition}"
