"""Sending one message to a Discord webhook or a general webhook.

The whole address is a secret (a Discord address holds its token): it is registered with
:func:`marquee.config.remember_secret` before any request, and no outcome, log line, or
exception here carries it. Redirects are not followed, the timeout is 10 s, and nothing of
an answer's body is kept: only the kind of failure.

**Discord** (its webhook documentation, read 2026-12-17: ``POST /webhooks/{id}/{token}``,
204 without ``wait``; one embed with ``title``, ``description``, and an integer ``color``;
``allowed_mentions: {"parse": []}`` turns every mention off; a 429 carries ``retry_after``
in seconds). Titles and bodies are escaped, so a movie title can neither ping anyone nor
change the formatting.

**Webhook**: a JSON object, the interface documented in ``docs/architecture.md``::

    {"app": "marquee", "event": "...", "state": "problem" | "recovered" | "info",
     "title": "...", "message": "...", "at": "2026-12-17T10:53:00Z"}
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from marquee.config import remember_secret

KIND_DISCORD = "discord"
KIND_WEBHOOK = "webhook"
KINDS = (KIND_DISCORD, KIND_WEBHOOK)

TIMEOUT_S = 10.0
ADDRESS_MAX = 2000
DISCORD_HOSTS = frozenset(
    {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
)
_DISCORD_PATH = re.compile(r"^/api(/v\d+)?/webhooks/\d+/[A-Za-z0-9_.\-]+/?$")

TITLE_MAX = 256
BODY_MAX = 4000
COLOURS = {"problem": 0xF87171, "recovered": 0x46D18A, "info": 0xFFC24B}

DELIVERED = "Delivered"
NO_ANSWER = "No answer"
RATE_LIMITED = "Rate limited"
ADDRESS_UNUSABLE = "Address not usable: enter it again"
NOT_SENT = "Not sent: an error in Marquee"


class AddressError(ValueError):
    """An address of the wrong shape. The message never repeats the address."""


@dataclass(frozen=True)
class Message:
    event: str
    tone: str
    """``problem``, ``recovered``, or ``info``."""
    title: str
    body: str
    at: datetime


@dataclass(frozen=True)
class Delivery:
    delivered: bool
    outcome: str
    """In plain words: Delivered, No answer, Refused: HTTP 404, Rate limited, Redirect not
    followed: HTTP 302. Never anything of the answer's body."""
    retry_after: float | None = None


def check_address(kind: str, text: str) -> str:
    """The address, trimmed, if its shape is right for ``kind``; else :class:`AddressError`
    with words that do not repeat it."""
    if kind not in KINDS:
        raise AddressError(f"Unknown destination: {kind}")
    address = (text or "").strip()
    if not address:
        raise AddressError("Address: required")
    # Printable ASCII only: a control character or a non-ASCII host passes ``urlsplit`` and
    # then fails in the client (a non-ASCII host can be entered in its xn-- form).
    if (
        len(address) > ADDRESS_MAX
        or not address.isascii()
        or not address.isprintable()
        or any(c.isspace() for c in address)
    ):
        raise AddressError("Address: not a web address")
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 - raises for a bad port
    except ValueError:
        raise AddressError("Address: not a web address") from None
    if parts.username or parts.password:
        raise AddressError("Address: no user name or password in it")
    if kind == KIND_DISCORD:
        if parts.scheme != "https":
            raise AddressError("Address: must start with https://")
        if host not in DISCORD_HOSTS or not _DISCORD_PATH.match(parts.path):
            raise AddressError("Address: not a Discord webhook address")
        _usable(address)
        return address
    if parts.scheme not in ("http", "https"):
        raise AddressError("Address: must start with http:// or https://")
    if not host:
        raise AddressError("Address: not a web address")
    _usable(address)
    return address


def _usable(address: str) -> None:
    """Refuse an address the client could not send to (an IP literal it cannot read, a
    host IDNA refuses). The client's own error names the address, so none is chained."""
    try:
        httpx.Request("POST", address)
    except Exception:  # noqa: BLE001 - any refusal is the same answer, without the address
        raise AddressError("Address: not a web address") from None


_MARKDOWN = re.compile(r"([\\*_~`|>#\[\]()<@:-])")


def escape_discord(text: str) -> str:
    """Text as Discord shows it literally: its formatting characters escaped, and ``@``
    followed by a zero-width space so nothing reads as a mention."""
    return _MARKDOWN.sub(r"\\\1", text).replace("\\@", "@​")


def discord_body(message: Message) -> dict[str, Any]:
    return {
        "embeds": [
            {
                "title": escape_discord(message.title)[:TITLE_MAX],
                "description": escape_discord(message.body)[:BODY_MAX],
                "color": COLOURS.get(message.tone, COLOURS["info"]),
                "timestamp": message.at.astimezone(UTC).isoformat(),
            }
        ],
        "allowed_mentions": {"parse": []},
    }


def webhook_body(message: Message) -> dict[str, Any]:
    return {
        "app": "marquee",
        "event": message.event,
        "state": message.tone,
        "title": message.title,
        "message": message.body,
        "at": message.at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _retry_after(response: httpx.Response) -> float | None:
    try:
        value = response.json().get("retry_after")
        if isinstance(value, int | float) and value >= 0:
            return float(value)
    except (ValueError, AttributeError):
        pass
    header = response.headers.get("retry-after")
    try:
        return float(header) if header is not None else None
    except ValueError:
        return None


async def send(
    kind: str,
    address: str,
    message: Message,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Delivery:
    """Send ``message`` to ``address``. Never raises: the outcome says what happened, in
    words that carry no address and nothing of the answer. An error's own text is dropped,
    since the client's errors name the address."""
    remember_secret(address)
    body = discord_body(message) if kind == KIND_DISCORD else webhook_body(message)
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_S, follow_redirects=False, transport=transport
        ) as client:
            response = await client.post(address, json=body)
    except (httpx.InvalidURL, httpx.UnsupportedProtocol, UnicodeError, ValueError):
        return Delivery(False, ADDRESS_UNUSABLE)
    except httpx.HTTPError:
        return Delivery(False, NO_ANSWER)
    except Exception:  # noqa: BLE001 - never raise from a send, and never log its text
        return Delivery(False, NOT_SENT)
    code = response.status_code
    if 200 <= code < 300:
        return Delivery(True, DELIVERED)
    if code == 429:
        return Delivery(False, RATE_LIMITED, _retry_after(response))
    if 300 <= code < 400:
        return Delivery(False, f"Redirect not followed: HTTP {code}")
    return Delivery(False, f"Refused: HTTP {code}")
