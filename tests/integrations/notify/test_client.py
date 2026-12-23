"""Sending one message: the address's shape, the bodies, and the outcomes, which never
hold the address or anything of an answer's body."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from marquee.integrations.notify import client

HOOK = "http://homeassistant.local:8123/api/webhook/marquee-secret-id"
MESSAGE = client.Message(
    "failed_run",
    "problem",
    "Run failed: @everyone *Heat* (1995)",
    "Reason: <@123>",
    datetime(2026, 12, 17, 10, 53, tzinfo=UTC),
)


@pytest.mark.parametrize(
    ("kind", "address", "words"),
    [
        ("webhook", "ftp://host/x", "http:// or https://"),
        ("webhook", "https://user:pass@host/x", "user name or password"),
        ("webhook", "", "Required"),
        ("webhook", "https://host/a b", "Not a web address"),
        ("webhook", "https://host:99999/x", "Not a web address"),
        ("email", "a@b", "Unknown"),
    ],
)
def test_a_wrong_address_is_refused_without_repeating_it(
    kind: str, address: str, words: str
) -> None:
    with pytest.raises(client.AddressError) as raised:
        client.check_address(kind, address)
    assert words in str(raised.value)
    if address:
        assert address not in str(raised.value)


def test_the_right_shapes_pass() -> None:
    assert client.check_address("webhook", f" {HOOK} ") == HOOK
    assert client.check_address("webhook", "https://home.example/api/webhook/x")
    assert client.check_address("webhook", HOOK) == HOOK  # http on a home network is fine


def test_webhook_body_is_the_documented_interface() -> None:
    assert client.webhook_body(MESSAGE) == {
        "app": "marquee",
        "event": "failed_run",
        "state": "problem",
        "title": "Run failed: @everyone *Heat* (1995)",
        "message": "Reason: <@123>",
        "at": "2026-12-17T10:53:00Z",
    }


async def _send(
    handler, kind: str = "webhook", address: str = HOOK
) -> tuple[client.Delivery, list]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    delivery = await client.send(kind, address, MESSAGE, transport=httpx.MockTransport(record))
    return delivery, seen


async def test_delivered_on_a_success_and_the_right_body_is_posted() -> None:
    delivery, seen = await _send(lambda r: httpx.Response(204))
    assert delivery == client.Delivery(True, "Delivered")
    (request,) = seen
    assert request.method == "POST"
    assert json.loads(request.content) == client.webhook_body(MESSAGE)


async def test_a_redirect_is_not_followed() -> None:
    delivery, seen = await _send(
        lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example/x"})
    )
    assert len(seen) == 1
    assert delivery.outcome == "Redirect not followed (HTTP 302)" and not delivery.delivered


async def test_rate_limited_carries_retry_after() -> None:
    delivery, _ = await _send(lambda r: httpx.Response(429, headers={"retry-after": "2.5"}))
    assert (delivery.delivered, delivery.outcome, delivery.retry_after) == (
        False,
        "Rate limited",
        2.5,
    )


async def test_failures_say_what_kind_and_nothing_of_the_answer() -> None:
    delivery, _ = await _send(lambda r: httpx.Response(404, text=f"no such webhook {HOOK}"))
    assert delivery.outcome == "Refused (HTTP 404)"

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out reaching {request.url}")

    delivery, _ = await _send(boom)
    assert delivery.outcome == "No answer"
    assert HOOK not in repr(delivery)


UNSENDABLE = [
    "http://a\x00b.example/x",
    "http://a.example/\x01",
    "http://a.example/\x7f",
    "http://\u2603.example/x",
    "http://xn--/x",
    "http://[v1.x]/",
]


@pytest.mark.parametrize("address", UNSENDABLE)
def test_an_address_the_client_cannot_send_to_is_refused_without_repeating_it(
    address: str,
) -> None:
    with pytest.raises(client.AddressError) as raised:
        client.check_address("webhook", address)
    assert str(raised.value) == "Address: Not a web address"
    # Nothing chained: the client's own error names the address.
    error = raised.value
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__


@pytest.mark.parametrize("address", UNSENDABLE)
async def test_send_never_raises_for_an_unusable_address(address: str) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(204))
    delivery = await client.send("webhook", address, MESSAGE, transport=transport)
    assert (delivery.delivered, delivery.outcome) == (False, client.ADDRESS_UNUSABLE)


async def test_send_never_raises_for_any_other_error() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"broken while sending to {request.url}")

    delivery = await client.send("webhook", HOOK, MESSAGE, transport=httpx.MockTransport(broken))
    assert (delivery.delivered, delivery.outcome) == (False, client.NOT_SENT)
    assert HOOK not in delivery.outcome


async def test_a_429_without_a_usable_retry_after_header_waits_by_the_backoff() -> None:
    for headers in ({}, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, {"retry-after": "-1"}):
        delivery, _ = await _send(lambda r, h=headers: httpx.Response(429, headers=h))
        assert (delivery.outcome, delivery.retry_after) == ("Rate limited", None)
