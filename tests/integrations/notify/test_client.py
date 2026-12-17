"""Sending one message: the address's shape, the bodies, and the outcomes, which never
hold the address or anything of an answer's body."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from marquee.integrations.notify import client

DISCORD = "https://discord.com/api/webhooks/123456789/Secret-Token_abc.def"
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
        ("discord", "http://discord.com/api/webhooks/1/abc", "https://"),
        ("discord", "https://example.com/api/webhooks/1/abc", "not a Discord"),
        ("discord", "https://discord.com/api/other/1/abc", "not a Discord"),
        ("webhook", "ftp://host/x", "http:// or https://"),
        ("webhook", "https://user:pass@host/x", "user name or password"),
        ("webhook", "", "required"),
        ("webhook", "https://host/a b", "not a web address"),
        ("webhook", "https://host:99999/x", "not a web address"),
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
    assert client.check_address("discord", f" {DISCORD} ") == DISCORD
    assert client.check_address("discord", "https://discordapp.com/api/v10/webhooks/1/x")
    assert client.check_address("webhook", HOOK) == HOOK  # http on a home network is fine


def test_discord_body_mentions_nothing_and_escapes_the_title() -> None:
    body = client.discord_body(MESSAGE)
    assert body["allowed_mentions"] == {"parse": []}
    embed = body["embeds"][0]
    assert "@everyone" not in embed["title"]  # a zero-width space follows the @
    assert "@​everyone" in embed["title"]
    assert "\\*Heat\\*" in embed["title"]
    assert "<@123>" not in embed["description"]
    assert isinstance(embed["color"], int)
    assert "content" not in body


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
    handler, kind: str = "discord", address: str = DISCORD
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
    assert json.loads(request.content)["allowed_mentions"] == {"parse": []}


async def test_a_redirect_is_not_followed() -> None:
    delivery, seen = await _send(
        lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example/x"}),
        "webhook",
        HOOK,
    )
    assert len(seen) == 1
    assert delivery.outcome == "Redirect not followed: HTTP 302" and not delivery.delivered


async def test_rate_limited_carries_retry_after() -> None:
    delivery, _ = await _send(
        lambda r: httpx.Response(429, json={"message": "slow", "retry_after": 2.5, "global": False})
    )
    assert (delivery.delivered, delivery.outcome, delivery.retry_after) == (
        False,
        "Rate limited",
        2.5,
    )


async def test_failures_say_what_kind_and_nothing_of_the_answer() -> None:
    delivery, _ = await _send(lambda r: httpx.Response(404, text=f"no such webhook {DISCORD}"))
    assert delivery.outcome == "Refused: HTTP 404"

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out reaching {request.url}")

    delivery, _ = await _send(boom)
    assert delivery.outcome == "No answer"
    assert DISCORD not in repr(delivery)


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
    assert str(raised.value) == "Address: not a web address"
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
