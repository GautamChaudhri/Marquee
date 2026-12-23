"""The outbound proxy: which hosts go direct, the checks on what the page saves, and real
requests through a proxy on this machine, one for each promise the downloads make."""

from __future__ import annotations

import asyncio
import base64

import httpx
import pytest

from marquee.fs.download_guard import DownloadRejectedError, ensure_image_response
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.sources.http import get_image

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _proxy(port: int, **kwargs: object) -> ProxySettings:
    return ProxySettings(kind="http", host="127.0.0.1", port=port, **kwargs)  # type: ignore[arg-type]


# ── Which hosts go direct ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "::1",
        "[::1]",
        "10.0.0.5",
        "172.16.4.2",
        "192.168.1.10",
        "169.254.1.1",
        "fe80::1",
        "100.100.1.1",
        "::ffff:10.0.0.1",
        "localhost",
        "LOCALHOST.",
        "radarr",
        "nas.local",
        "box.lan",
        "svc.internal",
        "router.home.arpa",
        "app.localhost",
    ],
)
def test_a_local_host_is_local(host: str) -> None:
    assert http_proxy.is_local(host)


@pytest.mark.parametrize(
    "host",
    [
        "api.themoviedb.org",
        "image.tmdb.org",
        "8.8.8.8",
        "2001:4860:4860::8888",
        "::ffff:8.8.8.8",
        "radarr.example.com",
        "posters.test",
        "",
    ],
)
def test_a_public_host_is_not_local(host: str) -> None:
    assert not http_proxy.is_local(host)


def test_an_ignored_wildcard_needs_a_name() -> None:
    with pytest.raises(ValueError, match=r"^\*\.: Host name required after \*$"):
        http_proxy.check_ignored("radarr.example.com, *.")


def test_an_ignored_entry_names_a_host_or_the_names_under_one() -> None:
    ignored = ("radarr.example.com", "*.corp.example")
    assert http_proxy.is_ignored(ignored, "RADARR.example.com.")
    assert http_proxy.is_ignored(ignored, "a.corp.example")
    assert http_proxy.is_ignored(ignored, "a.b.corp.example")
    assert not http_proxy.is_ignored(ignored, "corp.example")
    assert not http_proxy.is_ignored(ignored, "badcorp.example")
    assert not http_proxy.is_ignored(ignored, "sub.radarr.example.com")


def test_local_hosts_go_through_the_proxy_when_the_bypass_is_off() -> None:
    on = _proxy(8080)
    off = _proxy(8080, bypass_local=False, ignored=("radarr",))
    assert http_proxy.goes_direct(on, "192.168.1.10")
    assert not http_proxy.goes_direct(off, "192.168.1.10")
    assert http_proxy.goes_direct(off, "radarr")
    assert not http_proxy.goes_direct(on, "api.themoviedb.org")


def test_routing_sends_each_host_its_way() -> None:
    routed = http_proxy.RoutingTransport(_proxy(8080, ignored=("*.example.org",)))
    assert routed.route("image.tmdb.org") == "proxy"
    assert routed.route("10.1.1.1") == "direct"
    assert routed.route("cdn.example.org") == "direct"


# ── What the page may save ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("  Proxy.Example.com ", "proxy.example.com"),
        ("10.0.0.1", "10.0.0.1"),
        ("[2001:db8::1]", "2001:db8::1"),
        ("2001:db8::1", "2001:db8::1"),
        ("", ""),
    ],
)
def test_a_host_is_stored_bare(typed: str, stored: str) -> None:
    assert http_proxy.check_host(typed) == stored


@pytest.mark.parametrize(
    "typed",
    [
        "http://proxy.example.com",
        "proxy.example.com:8080",
        "proxy.example.com/path",
        "user@proxy.example.com",
        "two words",
        "under_score.example",
        "-dash.example",
        "a" * 64 + ".example",
    ],
)
def test_anything_but_a_host_is_refused(typed: str) -> None:
    with pytest.raises(ValueError, match="[Hh]ost"):
        http_proxy.check_host(typed)


def test_ignored_addresses_are_tidied_and_checked() -> None:
    assert (
        http_proxy.check_ignored(" A.example.com, *.Corp.Example ,, a.example.com,10.0.0.1 ")
        == "a.example.com, *.corp.example, 10.0.0.1"
    )
    assert http_proxy.ignored_list("a.example.com, *.corp.example") == (
        "a.example.com",
        "*.corp.example",
    )
    for bad in ("*.", "http://x.example", "x.example:80", "a b"):
        with pytest.raises(ValueError):
            http_proxy.check_ignored(bad)


def test_a_username_has_no_colon_and_no_control_character() -> None:
    assert http_proxy.check_username("  marquee ") == "marquee"
    for bad in ("a:b", "a\nb", "x" * 256):
        with pytest.raises(ValueError):
            http_proxy.check_username(bad)


def test_the_settings_cross_the_pipe_and_back() -> None:
    proxy = ProxySettings(
        kind="https",
        host="2001:db8::1",
        port=3128,
        username="m",
        password="secret-pass",
        ignored=("a.example",),
        bypass_local=False,
    )
    assert proxy.url == "https://[2001:db8::1]:3128"
    assert ProxySettings.from_payload(proxy.to_payload()) == proxy
    assert ProxySettings.from_payload(None) is None
    assert "secret-pass" not in repr(proxy)
    for bad in ({"kind": "socks5", "host": "h", "port": 1}, {"kind": "http", "host": "h"}, []):
        with pytest.raises(ValueError):
            ProxySettings.from_payload(bad)


def test_no_proxy_and_validation_on_leave_a_client_as_it_was() -> None:
    assert http_proxy.transport(None) is None
    assert http_proxy.sync_transport(None) is None
    assert isinstance(http_proxy.transport(None, verify=False), httpx.AsyncHTTPTransport)
    assert isinstance(http_proxy.transport(_proxy(1)), http_proxy.RoutingTransport)
    assert isinstance(http_proxy.sync_transport(_proxy(1)), http_proxy.SyncRoutingTransport)


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (httpx.ProxyError("407 Proxy Authentication Required"), "HTTP 407"),
        (httpx.ProxyError("403 Forbidden"), "refused to reach TMDB (HTTP 403)"),
        (httpx.ProxyError("no tunnel"), "The proxy refused the request"),
        (httpx.ConnectTimeout("timed out"), "No answer within 10 s"),
        (httpx.ConnectError("[Errno -2] Name or service not known"), "does not resolve"),
        (httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] failed"), "Certificate not accepted"),
        (httpx.ConnectError("[Errno 111] Connection refused"), "could not be reached"),
        (httpx.RemoteProtocolError("bad"), "not HTTP"),
        (OSError("x"), "Unexpected error"),
    ],
)
def test_a_failure_is_named_by_its_kind_only(error: Exception, says: str) -> None:
    assert says in http_proxy.failure_text(error)


def test_the_log_names_a_failure_the_page_does_not(caplog: pytest.LogCaptureFixture) -> None:
    assert http_proxy.failure_text(OSError("with a password")) == "Unexpected error"
    assert "PROXY | the proxy test failed: OSError" in caplog.text
    assert "password" not in caplog.text


# ── Through a real proxy: each promise the downloads make ─────────────────


async def _get(proxy: ProxySettings, url: str, *, verify: bool = True) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=http_proxy.transport(proxy, verify=verify), follow_redirects=False
    ) as client:
        return await client.get(url)


async def test_https_goes_through_a_tunnel_to_the_host_asked_for(fake_proxy, tls_site) -> None:
    fake_proxy.routes["posters.test"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/p.jpg"] = (200, {"Content-Type": "image/jpeg"}, JPEG)
    response = await _get(_proxy(fake_proxy.port), "https://posters.test/p.jpg", verify=False)
    assert response.status_code == 200
    assert response.content == JPEG
    # The proxy was asked for the same fixed host, and only for a tunnel to it.
    assert fake_proxy.seen == [("CONNECT", "posters.test:443", None)]
    ensure_image_response(response)


async def test_the_certificate_is_checked_against_the_real_host_through_the_tunnel(
    fake_proxy, tls_site
) -> None:
    fake_proxy.routes["image.tmdb.org"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/t/p/original/a.jpg"] = (200, {"Content-Type": "image/jpeg"}, JPEG)
    with pytest.raises(httpx.ConnectError) as caught:
        await _get(_proxy(fake_proxy.port), "https://image.tmdb.org/t/p/original/a.jpg")
    assert http_proxy.failure_text(caught.value) == "Certificate not accepted"
    assert fake_proxy.targets == ["image.tmdb.org:443"]
    # The site never answered: the client refused it before asking.
    assert tls_site.requests == []


async def test_a_redirect_through_the_proxy_is_not_followed(fake_proxy, tls_site) -> None:
    fake_proxy.routes["posters.test"] = ("127.0.0.1", tls_site.port)
    fake_proxy.routes["elsewhere.test"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/p.jpg"] = (302, {"Location": "https://elsewhere.test/x.jpg"}, b"")
    async with httpx.AsyncClient(
        transport=http_proxy.transport(_proxy(fake_proxy.port), verify=False),
        follow_redirects=False,
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await get_image(client, "https://posters.test/p.jpg", retries=0)
    assert fake_proxy.targets == ["posters.test:443"]
    assert tls_site.requests == ["/p.jpg"]


async def test_an_answer_that_is_not_an_image_is_refused_through_the_proxy(
    fake_proxy, tls_site
) -> None:
    fake_proxy.routes["posters.test"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/p.jpg"] = (200, {"Content-Type": "text/html"}, b"<html></html>")
    tls_site.answers["/big.jpg"] = (
        200,
        {"Content-Type": "image/jpeg"},
        b"\xff" * (20 * 1024 * 1024 + 1),
    )
    proxy = _proxy(fake_proxy.port)
    with pytest.raises(DownloadRejectedError, match="image"):
        ensure_image_response(await _get(proxy, "https://posters.test/p.jpg", verify=False))
    with pytest.raises(DownloadRejectedError, match="too large"):
        ensure_image_response(await _get(proxy, "https://posters.test/big.jpg", verify=False))


async def test_the_username_and_password_go_to_the_proxy_only(fake_proxy, tls_site) -> None:
    fake_proxy.routes["posters.test"] = ("127.0.0.1", tls_site.port)
    fake_proxy.auth = "Basic " + base64.b64encode(b"marquee:pass-word").decode()
    tls_site.answers["/p.jpg"] = (200, {"Content-Type": "image/jpeg"}, JPEG)
    with pytest.raises(httpx.ProxyError) as caught:
        await _get(_proxy(fake_proxy.port), "https://posters.test/p.jpg", verify=False)
    assert "HTTP 407" in http_proxy.failure_text(caught.value)
    signed = _proxy(fake_proxy.port, username="marquee", password="pass-word")
    response = await _get(signed, "https://posters.test/p.jpg", verify=False)
    assert response.status_code == 200
    assert fake_proxy.seen[-1] == ("CONNECT", "posters.test:443", fake_proxy.auth)


async def test_ignored_and_local_hosts_skip_the_proxy(fake_proxy, plain_site) -> None:
    plain_site.answers["/api"] = (200, {"Content-Type": "application/json"}, b"{}")
    url = f"http://127.0.0.1:{plain_site.port}/api"
    assert (await _get(_proxy(fake_proxy.port), url)).status_code == 200
    by_name = f"http://localhost:{plain_site.port}/api"
    ignored = _proxy(fake_proxy.port, bypass_local=False, ignored=("localhost",))
    assert (await _get(ignored, by_name)).status_code == 200
    assert fake_proxy.seen == []
    # With the bypass off and nothing ignored, plain HTTP goes to the proxy in full.
    fake_proxy.routes["plain.test"] = ("127.0.0.1", plain_site.port)
    through = _proxy(fake_proxy.port, bypass_local=False)
    assert (await _get(through, "http://plain.test/api")).status_code == 200
    assert fake_proxy.targets == ["http://plain.test/api"]


async def test_a_synchronous_client_goes_the_same_way(fake_proxy, tls_site) -> None:
    fake_proxy.routes["posters.test"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/p.jpg"] = (200, {"Content-Type": "image/jpeg"}, JPEG)

    def fetch() -> int:
        transport = http_proxy.sync_transport(_proxy(fake_proxy.port), verify=False)
        with httpx.Client(transport=transport) as client:
            return client.get("https://posters.test/p.jpg").status_code

    assert await asyncio.to_thread(fetch) == 200
    assert fake_proxy.targets == ["posters.test:443"]


async def test_the_test_asks_tmdb_through_the_proxy(fake_proxy, tls_site) -> None:
    fake_proxy.routes["api.themoviedb.org"] = ("127.0.0.1", tls_site.port)
    tls_site.answers["/3/configuration"] = (401, {"Content-Type": "application/json"}, b"{}")
    proxy = _proxy(fake_proxy.port, ignored=("api.themoviedb.org",))
    sender = httpx.AsyncHTTPTransport(proxy=proxy.proxy(), verify=False)
    # Any answer is TMDB's (none is a failure), and the ignored list does not apply.
    assert await http_proxy.try_proxy(proxy, sender=sender) is None
    assert fake_proxy.targets == ["api.themoviedb.org:443"]
    # The real test checks TMDB's certificate, which this site cannot show.
    detail = await http_proxy.try_proxy(proxy)
    assert detail is not None
    assert detail == "Certificate not accepted"


async def test_the_test_names_a_proxy_that_does_not_answer(fake_proxy) -> None:
    port = fake_proxy.port
    await fake_proxy.stop()
    detail = await http_proxy.try_proxy(_proxy(port))
    assert detail == "The proxy could not be reached"
    await fake_proxy.start()
