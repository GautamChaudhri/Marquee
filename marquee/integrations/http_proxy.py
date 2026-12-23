"""The outbound proxy: which requests go through it, and the transports that send them.

Every client Marquee uses to reach the outside world (TMDB, fanart.tv, Mediux, poster
downloads, Radarr, the notification webhook) takes an ``httpx`` transport. :func:`transport`
gives the one for the Settings page's proxy: a request goes through the proxy unless its host
is in the ignored addresses, or is local and local addresses bypass it. With no proxy it
gives ``None``, so a client builds its own as before (and ``HTTP_PROXY``/``HTTPS_PROXY`` in
the environment still apply then; with a proxy set here they do not, because ``httpx``
reads them only for a client given no transport).

This module reads no database: the caller resolves the settings
(:mod:`marquee.library.proxy_settings`) and passes them in, as it does connection details.

What a proxy changes about the promises the downloads make, and what it does not:

- No redirect is followed: each client sets that itself, and a forward proxy passes a
  redirect back rather than following it.
- Every poster address is built from a fixed host (:mod:`marquee.integrations.sources.urls`);
  the proxy is asked for that same host.
- HTTPS goes through the proxy as a tunnel (``CONNECT``): the certificate is checked against
  the real host, end to end, so the proxy can neither read nor change what comes back.
- Every downloaded image is still checked for its type and size
  (:mod:`marquee.fs.download_guard`) before a byte of it is kept.
- What a proxy does take over is name resolution: it, not Marquee, turns the host into an
  address. Marquee never checked that address, so nothing it promised depends on it.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import ssl
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

logger = logging.getLogger(__name__)

PROXY_KINDS = ("http", "https")
TEST_URL = "https://api.themoviedb.org/3/configuration"
"""What the Settings page's Test asks for, through the proxy."""
TEST_TIMEOUT_S = 10.0
LOCAL_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home.arpa")
"""Names that only a local network resolves: they go direct when local addresses bypass."""
_SHARED_SPACE = ipaddress.ip_network("100.64.0.0/10")
"""Carrier-grade NAT's range, which overlay networks (Tailscale) use for their machines."""


HOST_MAX = 253
USERNAME_MAX = 255
IGNORED_MAX = 2000
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)


def _host_problem(host: str) -> str | None:
    """Why ``host`` is not a host name or an IP address; None when it is one."""
    if "://" in host:
        return "Host only, without http:// or https://"
    if any(char in host for char in "/@?#") or any(char.isspace() for char in host):
        return "Host only, without a path, user, or spaces"
    bare = host.removeprefix("[").removesuffix("]")
    try:
        ipaddress.ip_address(bare)
    except ValueError:
        pass
    else:
        return None
    if ":" in host:
        return "Host only · Port: Separate field"
    if len(host) > HOST_MAX or not all(_LABEL.match(label) for label in host.split(".")):
        return "Allowed: Host name (letters, digits, hyphens, dots) or IP address"
    return None


def check_host(value: str) -> str:
    """The proxy's host as stored (lower case, no brackets); empty while no proxy is set.
    ``ValueError`` saying why for anything else."""
    host = value.strip().lower()
    if not host:
        return ""
    problem = _host_problem(host)
    if problem is not None:
        raise ValueError(problem)
    return host.removeprefix("[").removesuffix("]")


def check_username(value: str) -> str:
    """The proxy's username: at most 255 characters, no colon (Basic authentication splits
    there), and no control character."""
    name = value.strip()
    if len(name) > USERNAME_MAX:
        raise ValueError(f"{USERNAME_MAX} characters maximum")
    if ":" in name or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("Not allowed: Colon, control characters")
    return name


def check_ignored(value: str) -> str:
    """The ignored addresses, as stored: hosts or IP addresses separated by commas, each
    maybe starting ``*.`` (a name under it), lower case, ``", "`` between them."""
    if len(value) > IGNORED_MAX:
        raise ValueError(f"{IGNORED_MAX} characters maximum")
    kept: list[str] = []
    for item in value.split(","):
        entry = item.strip().lower()
        if not entry:
            continue
        host = entry[2:] if entry.startswith("*.") else entry
        problem = _host_problem(host) if host else "Host name required after *."
        if problem is not None:
            raise ValueError(f"{entry}: {problem}")
        if entry not in kept:
            kept.append(entry)
    return ", ".join(kept)


def ignored_list(value: str) -> tuple[str, ...]:
    """:func:`check_ignored`'s text as a tuple of entries."""
    return tuple(entry for entry in (item.strip() for item in value.split(",")) if entry)


@dataclass(frozen=True)
class ProxySettings:
    """The proxy as the Settings page saved it. ``password`` only travels between Marquee's
    own processes (never into a job's stored payload, a log, or an answer)."""

    kind: Literal["http", "https"]
    host: str
    port: int
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    ignored: tuple[str, ...] = ()
    bypass_local: bool = True

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.kind}://{host}:{self.port}"

    def proxy(self) -> httpx.Proxy:
        auth = (self.username, self.password or "") if self.username else None
        return httpx.Proxy(self.url, auth=auth)

    def to_payload(self) -> dict[str, Any]:
        """For the pipe to the GPU process; :meth:`from_payload` reads it back."""
        return {
            "kind": self.kind,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": self.password,
            "ignored": list(self.ignored),
            "bypass_local": self.bypass_local,
        }

    @classmethod
    def from_payload(cls, data: object) -> ProxySettings | None:
        """The settings :meth:`to_payload` wrote; None for no proxy. Raises ``ValueError``
        for anything malformed."""
        if data is None:
            return None
        if not isinstance(data, dict):
            raise ValueError("the proxy settings are malformed")
        kind, host, port = data.get("kind"), data.get("host"), data.get("port")
        ignored = data.get("ignored") or []
        if (
            kind not in PROXY_KINDS
            or not isinstance(host, str)
            or not host
            or isinstance(port, bool)
            or not isinstance(port, int)
            or not 1 <= port <= 65535
            or not isinstance(ignored, list)
            or not all(isinstance(item, str) for item in ignored)
        ):
            raise ValueError("the proxy settings are malformed")
        username, password = data.get("username"), data.get("password")
        return cls(
            kind=kind,
            host=host,
            port=port,
            username=username if isinstance(username, str) and username else None,
            password=password if isinstance(password, str) and password else None,
            ignored=tuple(ignored),
            bypass_local=data.get("bypass_local") is not False,
        )


def _bare(host: str) -> str:
    return host.strip().lower().rstrip(".").removeprefix("[").removesuffix("]")


def is_local(host: str) -> bool:
    """Whether ``host`` is this machine or the local network: a loopback, private, or
    link-local address, ``localhost``, a name with no dot (a container's or a machine's on
    the network), or a name under a suffix only a local network resolves. Any other name is
    not local, even one that resolves to a private address: put it in the ignored
    addresses."""
    bare = _bare(host)
    if not bare:
        return False
    try:
        address = ipaddress.ip_address(bare)
    except ValueError:
        return bare == "localhost" or "." not in bare or bare.endswith(LOCAL_SUFFIXES)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address in _SHARED_SPACE
    )


def is_ignored(ignored: tuple[str, ...], host: str) -> bool:
    """Whether ``host`` is one of the ignored addresses: the same host, or, for an entry
    ``*.example.com``, a name under ``example.com`` (not ``example.com`` itself)."""
    bare = _bare(host)
    for entry in ignored:
        pattern = _bare(entry)
        if pattern.startswith("*."):
            if bare.endswith(pattern[1:]):
                return True
        elif bare == pattern:
            return True
    return False


def goes_direct(proxy: ProxySettings, host: str) -> bool:
    """Whether a request to ``host`` skips the proxy."""
    return is_ignored(proxy.ignored, host) or (proxy.bypass_local and is_local(host))


class RoutingTransport(httpx.AsyncBaseTransport):
    """Sends each request through the proxy or directly, by its host."""

    def __init__(self, proxy: ProxySettings, *, verify: bool = True) -> None:
        self._settings = proxy
        self._direct = httpx.AsyncHTTPTransport(verify=verify)
        self._proxied = httpx.AsyncHTTPTransport(verify=verify, proxy=proxy.proxy())

    def route(self, host: str) -> Literal["direct", "proxy"]:
        return "direct" if goes_direct(self._settings, host) else "proxy"

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        chosen = self._direct if self.route(request.url.host) == "direct" else self._proxied
        return await chosen.handle_async_request(request)

    async def aclose(self) -> None:
        await self._direct.aclose()
        await self._proxied.aclose()


class SyncRoutingTransport(httpx.BaseTransport):
    """:class:`RoutingTransport` for a synchronous client (the doctor's)."""

    def __init__(self, proxy: ProxySettings, *, verify: bool = True) -> None:
        self._settings = proxy
        self._direct = httpx.HTTPTransport(verify=verify)
        self._proxied = httpx.HTTPTransport(verify=verify, proxy=proxy.proxy())

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        direct = goes_direct(self._settings, request.url.host)
        return (self._direct if direct else self._proxied).handle_request(request)

    def close(self) -> None:
        self._direct.close()
        self._proxied.close()


def transport(
    proxy: ProxySettings | None, *, verify: bool = True
) -> httpx.AsyncBaseTransport | None:
    """A new transport for one client: through ``proxy`` when one is set, and accepting any
    certificate when ``verify`` is false (Radarr's switch). ``None`` when neither applies,
    so the client is built exactly as without this module. Never share one between clients:
    closing a client closes its transport."""
    if proxy is not None:
        return RoutingTransport(proxy, verify=verify)
    return None if verify else httpx.AsyncHTTPTransport(verify=False)


def sync_transport(
    proxy: ProxySettings | None, *, verify: bool = True
) -> httpx.BaseTransport | None:
    """:func:`transport` for a synchronous client."""
    if proxy is not None:
        return SyncRoutingTransport(proxy, verify=verify)
    return None if verify else httpx.HTTPTransport(verify=False)


def _status_of(exc: httpx.ProxyError) -> int | None:
    """The status a proxy refused a tunnel with, from its message (``407 Proxy …``)."""
    first = str(exc).strip().split(" ", 1)[0]
    return int(first) if first.isdigit() else None


def failure_text(exc: Exception) -> str:
    """What went wrong with a request through the proxy, in words: the kind of failure
    only, never an answer's body or a credential."""
    if isinstance(exc, httpx.ProxyError):
        status = _status_of(exc)
        if status == 407:
            return "The proxy asked for a username and password, or refused them (HTTP 407)"
        if status is not None:
            return f"The proxy refused to reach TMDB (HTTP {status})"
        return "The proxy refused the request"
    if isinstance(exc, httpx.TimeoutException):
        return f"No answer within {TEST_TIMEOUT_S:.0f} s"
    if isinstance(exc, httpx.ConnectError):
        cause = exc.__cause__ or exc.__context__
        text = str(exc).lower()
        if isinstance(cause, ssl.SSLError) or "ssl" in text or "certificate" in text:
            return "Certificate not accepted"
        if "name or service not known" in text or "nodename" in text or "resolution" in text:
            return "The proxy's address does not resolve"
        return "The proxy could not be reached"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "The proxy answered in a way that is not HTTP"
    logger.warning("PROXY | the proxy test failed: %s", type(exc).__name__)
    return "Unexpected error"


async def try_proxy(
    proxy: ProxySettings, *, sender: httpx.AsyncBaseTransport | None = None
) -> str | None:
    """Ask TMDB's configuration through ``proxy`` (its ignored addresses and local bypass
    do not apply). None when TMDB answered, at any status (no token is sent, so it says 401;
    through a tunnel that answer can only be TMDB's); otherwise what failed."""
    sent = sender or httpx.AsyncHTTPTransport(proxy=proxy.proxy())
    try:
        async with httpx.AsyncClient(
            transport=sent, timeout=TEST_TIMEOUT_S, follow_redirects=False
        ) as client:
            await client.get(TEST_URL, headers={"Accept": "application/json"})
    except Exception as exc:  # noqa: BLE001 - every failure is a sentence for the page
        return failure_text(exc)
    return None
