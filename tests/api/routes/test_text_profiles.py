"""The text profile routes: every answer in the routes table. Against a real PostgreSQL
server (tests/conftest.py)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.db


@pytest.fixture
def signed_in(client: AsyncClient, api_key: str) -> AsyncClient:
    client.headers["X-Api-Key"] = api_key
    return client


ALL_NOT_ALLOWED = dict.fromkeys(
    ("title", "tagline", "billing", "director", "studio", "rating", "format", "other"),
    "not_allowed",
)


async def _list(client: AsyncClient) -> dict:
    response = await client.get("/api/text-profiles")
    assert response.status_code == 200
    return response.json()


async def _by_key(client: AsyncClient, key: str) -> dict:
    return next(p for p in (await _list(client))["profiles"] if p["key"] == key)


async def test_get_lists_the_built_ins_and_every_element(signed_in: AsyncClient) -> None:
    body = await _list(signed_in)
    assert [(p["key"], p["name"], p["builtin"], p["active"]) for p in body["profiles"]] == [
        ("title_only", "Title only", True, True),
        ("textless", "Textless", True, False),
    ]
    title_only, textless = body["profiles"]
    assert title_only["rules"] == {**ALL_NOT_ALLOWED, "title": "required"}
    assert textless["rules"] == ALL_NOT_ALLOWED
    assert title_only["reliability"] is None
    assert textless["reliability"] == {"fit": 31, "sample": 36}
    elements = {e["key"]: e for e in body["elements"]}
    assert list(elements) == list(ALL_NOT_ALLOWED)
    assert elements["other"]["rules"] == ["optional", "not_allowed"]
    assert elements["title"]["rules"] == ["required", "optional", "not_allowed"]
    assert elements["studio"]["reliability"] == {"fit": 24, "sample": 25}
    assert elements["rating"]["reliability"] is None


async def test_create_answers_201_with_the_profile(signed_in: AsyncClient) -> None:
    response = await signed_in.post(
        "/api/text-profiles",
        json={"name": "Title and studio", "rules": {"title": "required", "studio": "optional"}},
    )
    assert response.status_code == 201
    made = response.json()
    assert made["key"] == f"custom-{made['id']}"
    assert (made["builtin"], made["active"], made["reliability"]) == (False, False, None)
    assert made["rules"] == {**ALL_NOT_ALLOWED, "title": "required", "studio": "optional"}
    assert [p["name"] for p in (await _list(signed_in))["profiles"]][-1] == "Title and studio"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "rules": {"logo": "optional"}},
        {"name": "x", "rules": {"title": "maybe"}},
        {"name": "x", "rules": {"other": "required"}},
        {"name": "", "rules": {}},
        {"name": "   ", "rules": {}},
        {"name": "x" * 65, "rules": {}},
        {"rules": {}},
        {"name": "x"},
        {"name": "x", "rules": {}, "active": True},
    ],
)
async def test_create_refuses_a_bad_body_with_422(signed_in: AsyncClient, body: dict) -> None:
    response = await signed_in.post("/api/text-profiles", json=body)
    assert response.status_code == 422
    assert len((await _list(signed_in))["profiles"]) == 2


@pytest.mark.parametrize("name", ["Title only", "textless", "MINE"])
async def test_a_name_in_use_is_409(signed_in: AsyncClient, name: str) -> None:
    await signed_in.post("/api/text-profiles", json={"name": "mine", "rules": {}})
    response = await signed_in.post("/api/text-profiles", json={"name": name, "rules": {}})
    assert response.status_code == 409
    assert response.json()["detail"] == "Name: Already in use"


async def test_put_changes_the_name_the_rules_or_both(signed_in: AsyncClient) -> None:
    made = (await signed_in.post("/api/text-profiles", json={"name": "A", "rules": {}})).json()
    url = f"/api/text-profiles/{made['id']}"
    renamed = await signed_in.put(url, json={"name": "B"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "B"
    assert renamed.json()["rules"] == ALL_NOT_ALLOWED
    ruled = await signed_in.put(url, json={"rules": {"tagline": "required"}})
    assert ruled.json()["rules"]["tagline"] == "required" and ruled.json()["name"] == "B"
    both = await signed_in.put(url, json={"name": "C", "rules": {"other": "optional"}})
    assert (both.json()["name"], both.json()["rules"]["other"]) == ("C", "optional")
    assert both.json()["rules"]["tagline"] == "not_allowed"
    assert (await signed_in.put(url, json={"rules": {"other": "required"}})).status_code == 422
    assert (await signed_in.put(url, json={"name": ""})).status_code == 422
    other = (await signed_in.post("/api/text-profiles", json={"name": "D", "rules": {}})).json()
    assert (
        await signed_in.put(f"/api/text-profiles/{other['id']}", json={"name": "c"})
    ).status_code == (409)


async def test_built_ins_are_409_to_change_or_delete(signed_in: AsyncClient) -> None:
    for key in ("title_only", "textless"):
        profile = await _by_key(signed_in, key)
        url = f"/api/text-profiles/{profile['id']}"
        assert (await signed_in.put(url, json={"name": "Mine"})).status_code == 409
        assert (await signed_in.delete(url)).status_code == 409
    assert len((await _list(signed_in))["profiles"]) == 2


async def test_delete_answers_204_and_refuses_the_active_one(signed_in: AsyncClient) -> None:
    made = (await signed_in.post("/api/text-profiles", json={"name": "A", "rules": {}})).json()
    url = f"/api/text-profiles/{made['id']}"
    activated = await signed_in.post(f"{url}/activate")
    assert activated.status_code == 200
    active = [p["key"] for p in activated.json()["profiles"] if p["active"]]
    assert active == [made["key"]]
    assert activated.json()["elements"]  # the same answer as GET
    refused = await signed_in.delete(url)
    assert refused.status_code == 409 and "in use" in refused.json()["detail"]
    title_only = await _by_key(signed_in, "title_only")
    await signed_in.post(f"/api/text-profiles/{title_only['id']}/activate")
    response = await signed_in.delete(url)
    assert response.status_code == 204 and response.content == b""
    assert len((await _list(signed_in))["profiles"]) == 2


async def test_unknown_ids_are_404(signed_in: AsyncClient) -> None:
    assert (await signed_in.put("/api/text-profiles/999", json={"name": "x"})).status_code == 404
    assert (await signed_in.delete("/api/text-profiles/999")).status_code == 404
    assert (await signed_in.post("/api/text-profiles/999/activate")).status_code == 404


async def test_every_route_needs_the_key(offline_client: AsyncClient) -> None:
    for method, url in (
        ("GET", "/api/text-profiles"),
        ("POST", "/api/text-profiles"),
        ("PUT", "/api/text-profiles/1"),
        ("DELETE", "/api/text-profiles/1"),
        ("POST", "/api/text-profiles/1/activate"),
    ):
        assert (await offline_client.request(method, url)).status_code == 401
