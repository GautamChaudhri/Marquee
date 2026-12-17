"""The Notifications tab's routes: switches, destinations, tests, and the samples. No
answer holds an address."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api.routes import notifications as routes
from marquee.db.engine import create_session_factory
from marquee.db.models import Notification, NotificationTarget
from marquee.integrations.notify import client as notify_client
from marquee.library import notifications

pytestmark = pytest.mark.db

DISCORD = "https://discord.com/api/webhooks/1234/Token-SECRET-4f2a"
HOOK = "http://receiver.local:9999/hook/secret-path-77ab"


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture(autouse=True)
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """No test reaches the network: tests are recorded and answered as delivered."""
    routes._last_test.clear()
    calls: list[tuple[str, str]] = []

    async def fake(kind: str, address: str, **_: Any) -> notify_client.Delivery:
        calls.append((kind, address))
        return notify_client.Delivery(True, "Delivered")

    monkeypatch.setattr(notifications, "send_test", fake)
    return calls


def _no_address(response: Any) -> None:
    assert DISCORD not in response.text and HOOK not in response.text


async def test_get_answers_the_defaults_targets_and_samples(client: AsyncClient) -> None:
    response = await client.get("/api/notifications")
    assert response.status_code == 200
    body = response.json()
    assert body["events"] == body["defaults"]
    assert body["defaults"] == {
        "failed_run": True,
        "failed_write": True,
        "failed_backup": True,
        "lost_connection": True,
        "worker_stopped": True,
        "ready_for_review": False,
        "policy_write": False,
    }
    assert [t["kind"] for t in body["targets"]] == ["discord", "webhook"]
    assert not any(t["set"] for t in body["targets"])
    assert body["samples"]["worker_stopped"]["title"] == "Worker: Stopped"
    assert set(body["samples"]) == set(body["defaults"])


async def test_switches_save_a_subset_all_or_nothing(client: AsyncClient) -> None:
    saved = await client.put("/api/notifications/events", json={"ready_for_review": True})
    assert saved.status_code == 200 and saved.json()["events"]["ready_for_review"] is True
    for body in ({"failed_run": "no"}, {"failed_run": False, "email": True}):
        refused = await client.put("/api/notifications/events", json=body)
        assert refused.status_code == 422
    assert (await client.get("/api/notifications")).json()["events"]["failed_run"] is True


async def test_a_destination_is_saved_hinted_and_never_returned(
    client: AsyncClient, db_engine: AsyncEngine, sent: list
) -> None:
    bad = await client.put(
        "/api/notifications/targets/discord", json={"address": "http://discord.com/x"}
    )
    assert bad.status_code == 422 and "https://" in bad.text
    _no_address(bad)
    saved = await client.put("/api/notifications/targets/discord", json={"address": DISCORD})
    assert saved.status_code == 200
    _no_address(saved)
    discord = saved.json()["targets"][0]
    assert (discord["set"], discord["hint"], discord["readable"]) == (True, "4f2a", True)
    assert sent == []  # saving sends nothing
    async with create_session_factory(db_engine)() as session:
        row = await session.scalar(select(NotificationTarget))
        assert DISCORD.encode() not in row.address


async def test_a_test_goes_to_the_typed_or_the_stored_address(
    client: AsyncClient, sent: list
) -> None:
    none = await client.post("/api/notifications/targets/webhook/test", json={})
    assert none.status_code == 409
    typed = await client.post("/api/notifications/targets/webhook/test", json={"address": HOOK})
    assert typed.json() == {"delivered": True, "outcome": "Delivered"}
    _no_address(typed)
    again = await client.post("/api/notifications/targets/webhook/test", json={"address": HOOK})
    assert again.status_code == 429
    await client.put("/api/notifications/targets/webhook", json={"address": HOOK})
    routes._last_test.clear()
    stored = await client.post("/api/notifications/targets/webhook/test", json={})
    assert stored.json()["delivered"] is True
    assert sent == [("webhook", HOOK), ("webhook", HOOK)]
    webhook = (await client.get("/api/notifications")).json()["targets"][1]
    assert webhook["last_outcome"] == "Delivered" and webhook["last_at"] is not None


async def test_a_wrong_typed_address_is_refused_without_a_send(
    client: AsyncClient, sent: list
) -> None:
    response = await client.post(
        "/api/notifications/targets/discord/test", json={"address": "https://example.com/x"}
    )
    assert response.status_code == 422 and sent == []


async def test_removing_forgets_the_address_and_its_messages(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    assert (await client.delete("/api/notifications/targets/webhook")).status_code == 404
    await client.put("/api/notifications/targets/webhook", json={"address": HOOK})
    async with create_session_factory(db_engine)() as session:
        await notifications.record(session, "failed_backup", "k", notifications.failed_backup(None))
        await session.commit()
    removed = await client.delete("/api/notifications/targets/webhook")
    assert removed.status_code == 200 and not removed.json()["targets"][1]["set"]
    async with create_session_factory(db_engine)() as session:
        assert list(await session.scalars(select(Notification))) == []


async def test_an_unknown_kind_is_404_or_422(client: AsyncClient) -> None:
    response = await client.put("/api/notifications/targets/email", json={"address": HOOK})
    assert response.status_code == 422


@pytest.mark.parametrize("address", ["http://xn--/x", "http://[v1.x]/", "http://a.example/\x01"])
async def test_an_unsendable_address_is_422_on_test_and_save(
    client: AsyncClient, sent: list, address: str
) -> None:
    tested = await client.post("/api/notifications/targets/webhook/test", json={"address": address})
    saved = await client.put("/api/notifications/targets/webhook", json={"address": address})
    assert (tested.status_code, saved.status_code) == (422, 422) and sent == []
    assert address not in tested.text + saved.text
