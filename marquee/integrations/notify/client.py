"""Sending one message to a general webhook.

**Untested with a real receiver, and deferred.** This sender has been proven only against a
receiver on the development machine, never against a real service; finishing it is
deferred.

The whole address is a secret (it may hold a token): it is registered with
:func:`marquee.config.remember_secret` before any request, and no outcome, log line, or
exception here carries it. Redirects are not followed, the timeout is 10 s, and nothing of
an answer's body is kept: only the kind of failure.

The body is a JSON object, the interface documented in ``docs/architecture.md``::

    {"app": "marquee", "event": "...", "state": "problem" | "recovered" | "info",
     "title": "...", "message": "...", "at": "2026-12-17T10:53:00Z"}
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from marquee.config import remember_secret

KIND_WEBHOOK = "webhook"
KINDS = (KIND_WEBHOOK,)

TIMEOUT_S = 10.0
ADDRESS_MAX = 2000

DELIVERED = "Delivered"
NO_ANSWER = "No answer"
RATE_LIMITED = "Rate limited"
ADDRESS_UNUSABLE = "Address not usable. Enter it again."
NOT_SENT = "Not sent (error in Marquee)"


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
    """In plain words: Delivered, No answer, Refused (HTTP 404), Rate limited, Redirect
    not followed (HTTP 302). Never anything of the answer's body."""
    retry_after: float | None = None


def check_address(kind: str, text: str) -> str:
    """The address, trimmed, if its shape is right for ``kind``; else :class:`AddressError`
    with words that do not repeat it."""
    if kind not in KINDS:
        raise AddressError(f"Unknown destination: {kind}")
    address = (text or "").strip()
    if not address:
        raise AddressError("Address: Required")
    # Printable ASCII only: a control character or a non-ASCII host passes ``urlsplit`` and
    # then fails in the client (a non-ASCII host can be entered in its xn-- form).
    if (
        len(address) > ADDRESS_MAX
        or not address.isascii()
        or not address.isprintable()
        or any(c.isspace() for c in address)
    ):
        raise AddressError("Address: Not a web address")
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 - raises for a bad port
    except ValueError:
        raise AddressError("Address: Not a web address") from None
    if parts.username or parts.password:
        raise AddressError("Address: Must not contain a user name or password")
    if parts.scheme not in ("http", "https"):
        raise AddressError("Address: Must start with http:// or https://")
    if not host:
        raise AddressError("Address: Not a web address")
    _usable(address)
    return address


def _usable(address: str) -> None:
    """Refuse an address the client could not send to (an IP literal it cannot read, a
    host IDNA refuses). The client's own error names the address, so none is chained."""
    try:
        httpx.Request("POST", address)
    except Exception:  # noqa: BLE001 - any refusal is the same answer, without the address
        raise AddressError("Address: Not a web address") from None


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
    """Seconds from a 429's ``Retry-After`` header, when it gives a number."""
    header = response.headers.get("retry-after")
    try:
        value = float(header) if header is not None else None
    except ValueError:
        return None
    return value if value is not None and value >= 0 else None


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
    body = webhook_body(message)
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
        return Delivery(False, f"Redirect not followed (HTTP {code})")
    return Delivery(False, f"Refused (HTTP {code})")
