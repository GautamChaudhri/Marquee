"""Large copies of ranked posters: named after the TMDB file, never enlarged, refused when
they do not decode, fetched best effort, and kept in the run's folder."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageFile

from marquee.artwork import large
from marquee.config import settings
from marquee.integrations.sources.candidate import SourceRef

RUN = "00000007-alpha"


def _image(width: int, height: int, fmt: str = "JPEG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (40, 90, 160)).save(out, format=fmt, quality=95)
    return out.getvalue()


def _size(data: bytes) -> tuple[int, int, str | None]:
    with Image.open(io.BytesIO(data)) as image:
        return image.width, image.height, image.format


@pytest.fixture(autouse=True)
def runs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    (settings.runs_dir / RUN).mkdir(parents=True)
    return settings.runs_dir


def _refs(*names: str) -> list[SourceRef]:
    return [SourceRef(name) for name in names]


def _client(files: dict[str, tuple[int, bytes, str]]) -> httpx.AsyncClient:
    """TMDB's image host: each file name answers with its status, body, and content type."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        seen.append(str(request.url))
        status, content, content_type = files.get(name, (404, b"", "text/plain"))
        return httpx.Response(status, content=content, headers={"content-type": content_type})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client.seen = seen  # type: ignore[attr-defined]
    return client


def test_a_copy_is_named_after_the_tmdb_file() -> None:
    assert large.large_name("abc.jpg") == "abc.jpg"
    assert large.large_name("abc.png") == "abc.jpg"
    path = large.large_path(RUN, "abc.png")
    assert path == settings.runs_dir / RUN / "large" / "abc.jpg"


@pytest.mark.parametrize("name", ["", ".", "..", "a/b.jpg", "../b.jpg", ".jpg", "a\0b.jpg"])
def test_only_a_plain_file_name_names_a_copy(name: str) -> None:
    with pytest.raises(large.LargeCopyError):
        large.large_name(name)


def test_a_wide_poster_is_scaled_down_and_a_narrow_one_is_left_alone() -> None:
    wide = large.make_large(_image(2000, 3000))
    assert _size(wide) == (1500, 2250, "JPEG")

    narrow = _image(1000, 1500)
    assert large.make_large(narrow) is narrow

    assert _size(large.make_large(_image(800, 1200, "PNG"))) == (800, 1200, "JPEG")
    assert _size(large.make_large(_image(2000, 3000), 600)) == (600, 900, "JPEG")


def test_bytes_that_do_not_decode_are_refused_even_cut_off_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The engine makes Pillow accept a cut-off file for the whole process.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    whole = _image(2000, 3000)
    with pytest.raises(large.LargeCopyError):
        large.make_large(whole[: len(whole) // 2])
    with pytest.raises(large.LargeCopyError):
        large.make_large(b"not an image")
    assert ImageFile.LOAD_TRUNCATED_IMAGES is True


async def test_fetching_keeps_one_copy_per_ranked_poster() -> None:
    client = _client(
        {
            "a.jpg": (200, _image(2000, 3000), "image/jpeg"),
            "b.jpg": (200, _image(1000, 1500), "image/jpeg"),
        }
    )

    result = await large.fetch_large(RUN, _refs("a.jpg", "b.png", "a.jpg"), client=client)

    assert result.saved == ["a.jpg", "b.png"] and result.failed == {}
    assert client.seen == [  # type: ignore[attr-defined]
        "https://image.tmdb.org/t/p/original/a.jpg",
        "https://image.tmdb.org/t/p/original/b.jpg",
    ]
    folder = settings.runs_dir / RUN / "large"
    assert sorted(path.name for path in folder.iterdir()) == ["a.jpg", "b.jpg"]
    assert _size((folder / "a.jpg").read_bytes()) == (1500, 2250, "JPEG")
    assert large.available(RUN) == {"a.jpg", "b.jpg"}


async def test_a_copy_already_kept_is_not_fetched_again() -> None:
    kept = settings.runs_dir / RUN / "large" / "a.jpg"
    kept.parent.mkdir()
    kept.write_bytes(b"kept")
    client = _client({"b.jpg": (200, _image(1000, 1500), "image/jpeg")})

    result = await large.fetch_large(RUN, _refs("a.jpg", "b.jpg"), client=client)

    assert sorted(result.saved) == ["a.jpg", "b.jpg"]
    assert client.seen == ["https://image.tmdb.org/t/p/original/b.jpg"]  # type: ignore[attr-defined]
    assert kept.read_bytes() == b"kept"


async def test_one_posters_failure_leaves_the_others() -> None:
    client = _client(
        {
            "good.jpg": (200, _image(1000, 1500), "image/jpeg"),
            "page.jpg": (200, b"<html>", "text/html"),
            "png.jpg": (200, _image(1000, 1500, "PNG"), "image/png"),
            "down.jpg": (503, b"", "text/plain"),
        }
    )

    result = await large.fetch_large(
        RUN,
        _refs("good.jpg", "page.jpg", "png.jpg", "down.jpg", "gone.jpg", "a/b.jpg"),
        client=client,
    )

    # A PNG is made into a JPEG copy (Mediux originals may be PNG); what is not an image,
    # not there, or not a file name is left out.
    assert sorted(result.saved) == ["good.jpg", "png.jpg"]
    assert set(result.failed) == {"page.jpg", "down.jpg", "gone.jpg", "a/b.jpg"}
    assert large.available(RUN) == {"good.jpg", "png.jpg"}
    # Nothing half written is left beside the copies.
    assert sorted(p.name for p in (settings.runs_dir / RUN / "large").iterdir()) == [
        "good.jpg",
        "png.jpg",
    ]


async def test_what_is_not_fetched_in_time_is_left_out() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    result = await large.fetch_large(RUN, _refs("a.jpg"), client=client, time_limit_s=0.5)
    assert result.saved == [] and "a.jpg" in result.failed


def test_a_run_without_copies_has_none_available(runs_dir: Path) -> None:
    assert large.available(RUN) == frozenset()
    assert large.available("00000099-missing") == frozenset()
    assert large.available("../outside") == frozenset()
    folder = runs_dir / RUN / "large"
    folder.mkdir()
    (folder / "real.jpg").write_bytes(b"x")
    (folder / "notes.txt").write_bytes(b"x")
    (folder / "linked.jpg").symlink_to(folder / "real.jpg")
    assert large.available(RUN) == {"real.jpg"}


ASSET = "fc8b7510-6738-45b7-97bb-cfddd3612f70"
NARROW = "47ce41fd-8e30-48e0-9a1d-aa20bc3f11b3"


async def test_fanart_and_narrow_mediux_copies_come_from_what_the_run_fetched(
    tmp_path: Path,
) -> None:
    cache = tmp_path / "sources" / "00000001"
    cache.mkdir(parents=True)
    (cache / "fanart-7.jpg").write_bytes(_image(1000, 1426))
    (cache / f"mediux-{NARROW}.jpg").write_bytes(_image(1000, 1500))
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200, content=_image(2000, 3000, "PNG"), headers={"content-type": "image/png"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sources = [
        SourceRef("fanart-7.jpg", "fanart", "7", {"path": "/fanart/movies/1/movieposter/x.jpg"}),
        SourceRef(
            f"mediux-{NARROW}.jpg",
            "mediux",
            NARROW,
            {"extension": "jpg", "width": 1000, "working": "jpg"},
        ),
        SourceRef(
            f"mediux-{ASSET}.jpg",
            "mediux",
            ASSET,
            {"extension": "png", "width": 2000, "working": "jpg"},
        ),
    ]
    result = await large.fetch_large(RUN, sources, client=client, source_cache=cache)

    assert sorted(result.saved) == sorted(s.source_file for s in sources)
    # Only the wide Mediux poster is downloaded, at its original.
    assert seen == [f"https://img.mediux.io/assets/original/{ASSET}.png"]
    folder = settings.runs_dir / RUN / "large"
    assert _size((folder / "fanart-7.jpg").read_bytes()) == (1000, 1426, "JPEG")
    assert _size((folder / f"mediux-{ASSET}.jpg").read_bytes()) == (1500, 2250, "JPEG")


async def test_large_copies_go_through_the_proxy_and_check_the_certificate(
    fake_proxy, tls_site
) -> None:
    from marquee.integrations.http_proxy import ProxySettings

    fake_proxy.routes["image.tmdb.org"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/t/p/original/a.jpg"] = (200, {"Content-Type": "image/jpeg"}, b"x")
    proxy = ProxySettings(kind="http", host="127.0.0.1", port=fake_proxy.port)
    result = await large.fetch_large(RUN, _refs("a.jpg"), proxy=proxy)
    # The proxy was asked for TMDB's host, and the site's certificate, which TMDB's name
    # does not trust, stopped the copy before a byte was asked for.
    assert fake_proxy.targets == ["image.tmdb.org:443"]
    assert tls_site.requests == []
    assert list(result.failed) == ["a.jpg"] and result.saved == []
