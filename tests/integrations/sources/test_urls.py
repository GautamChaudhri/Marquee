from __future__ import annotations

import pytest

from marquee.integrations.sources.urls import (
    SourceAddressError,
    fanart_path,
    large_from_working,
    source_url,
)

ASSET = "9741aab5-1a4a-4639-b5de-daf546869938"
FANART_PATH = "/fanart/movies/562/movieposter/die-hard-5a7d1c2e3f.jpg"


def test_tmdb_addresses_are_the_cdn_sizes() -> None:
    assert (
        source_url("tmdb", "/abc.jpg", {}, "working") == "https://image.tmdb.org/t/p/w500/abc.jpg"
    )
    assert source_url("tmdb", "abc.png", {}, "original") == (
        "https://image.tmdb.org/t/p/original/abc.jpg"
    )
    assert source_url("tmdb", "abc.jpg", {}, "large").endswith("/original/abc.jpg")


@pytest.mark.parametrize("bad", ["", "a/b.jpg", "../x.jpg", ".hidden.jpg"])
def test_a_tmdb_reference_that_is_not_a_file_name_is_refused(bad: str) -> None:
    with pytest.raises(SourceAddressError):
        source_url("tmdb", bad, {}, "original")


def test_fanart_uses_its_original_for_every_file() -> None:
    meta = {"path": FANART_PATH}
    expected = "https://assets.fanart.tv" + FANART_PATH
    assert {source_url("fanart", "123", meta, k) for k in ("working", "large", "original")} == {
        expected
    }


@pytest.mark.parametrize(
    "url",
    [
        "/fanart/movies/1/movieposter/x.jpg",
        "https://evil.example/fanart/movies/1/movieposter/x.jpg",
        "https://assets.fanart.tv:8443/fanart/movies/1/movieposter/x.jpg",
        "https://assets.fanart.tv/fanart/../etc/passwd.jpg",
        "https://assets.fanart.tv/elsewhere/x.jpg",
        "https://assets.fanart.tv/fanart/movies/1/movieposter/x.jpg?a=1",
        "ftp://assets.fanart.tv/fanart/movies/1/movieposter/x.jpg",
        "https://user:pw@assets.fanart.tv/fanart/movies/1/movieposter/x.jpg",
    ],
)
def test_a_fanart_address_off_its_asset_host_is_refused(url: str) -> None:
    with pytest.raises(SourceAddressError):
        fanart_path(url)


def test_a_plain_http_fanart_address_keeps_only_its_path() -> None:
    assert fanart_path("http://assets.fanart.tv" + FANART_PATH) == FANART_PATH


def test_mediux_working_file_is_the_jpg_rendition_unless_the_area_is_off() -> None:
    meta = {"extension": "png", "width": 2000, "working": "jpg"}
    assert source_url("mediux", ASSET, meta, "working") == (
        f"https://img.mediux.io/assets/jpg/{ASSET}.jpg"
    )
    assert source_url("mediux", ASSET, {**meta, "working": "original"}, "working") == (
        f"https://img.mediux.io/assets/original/{ASSET}.png"
    )
    assert source_url("mediux", ASSET, meta, "original").endswith(f"/original/{ASSET}.png")


def test_mediux_large_copy_comes_from_the_rendition_up_to_1000_px() -> None:
    narrow = {"extension": "jpg", "width": 1000, "working": "jpg"}
    wide = {"extension": "jpg", "width": 2000, "working": "jpg"}
    assert "/assets/jpg/" in source_url("mediux", ASSET, narrow, "large")
    assert "/assets/original/" in source_url("mediux", ASSET, wide, "large")
    assert large_from_working("mediux", narrow)
    assert not large_from_working("mediux", wide)
    assert large_from_working("fanart", {})
    assert not large_from_working("tmdb", {})


@pytest.mark.parametrize(
    ("ref", "meta"),
    [("not-a-uuid", {"extension": "jpg"}), (ASSET, {"extension": "exe"}), (ASSET, {})],
)
def test_a_bad_mediux_reference_is_refused(ref: str, meta: dict) -> None:
    with pytest.raises(SourceAddressError):
        source_url("mediux", ref, meta, "original")


def test_an_unknown_source_is_refused() -> None:
    with pytest.raises(SourceAddressError):
        source_url("elsewhere", "x", {}, "original")
