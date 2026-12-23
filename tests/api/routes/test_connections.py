"""The connection routes: no answer ever carries a secret, a save tests first, and only one
Radarr is allowed. The outside world is a stub (``try_connection``)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from marquee.config import settings
from marquee.library import connections

pytestmark = pytest.mark.db

RADARR_KEY = "route-radarr-key-0123456789-4f2a"
NEW_KEY = "route-radarr-new-key-98765-7b7b"
TMDB_TOKEN = "route-tmdb-token-abcdefghijk-9c1e"
ADDRESS = "http://radarr.test:7878"
SECRETS = (RADARR_KEY, NEW_KEY, TMDB_TOKEN)


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture(autouse=True)
def no_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("RADARR_URL", "RADARR_API_KEY", "TMDB_READ_ACCESS_TOKEN"):
        monkeypatch.setattr(settings, name, None)


@pytest.fixture
def outside(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the stub outside world answers next, and every test it was asked for."""
    state: dict[str, Any] = {
        "next": connections.Outcome(
            "connected", None, "7.0.3", [{"path": "/movies/4K", "state": "readable"}]
        ),
        "asked": [],
        "verify": [],
    }

    async def fake(
        kind: str,
        address: str | None,
        secret: str,
        *,
        mapper: object = None,
        proxy: object = None,
        verify: bool = True,
    ) -> connections.Outcome:
        state["asked"].append((kind, address, secret))
        state["verify"].append(verify)
        return state["next"]

    monkeypatch.setattr(connections, "try_connection", fake)
    return state


def _no_secret(response: Any) -> None:
    text = response.text
    for secret in SECRETS:
        assert secret not in text


async def test_with_nothing_stored_every_kind_is_not_set(client: AsyncClient) -> None:
    response = await client.get("/api/connections")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [(i["kind"], i["status"], i["id"], i["key_set"]) for i in items] == [
        ("radarr", "not_set", None, False),
        ("tmdb", "not_set", None, False),
        ("fanart", "not_set", None, False),
    ]


async def test_the_list_imports_the_environment_and_never_shows_a_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RADARR_URL", ADDRESS)
    monkeypatch.setattr(settings, "RADARR_API_KEY", SecretStr(RADARR_KEY))
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", SecretStr(TMDB_TOKEN))
    response = await client.get("/api/connections")
    _no_secret(response)
    radarr, tmdb, fanart = response.json()["items"]
    # fanart.tv has no environment variable: it is entered on the Settings page only.
    assert (fanart["kind"], fanart["status"]) == ("fanart", "not_set")
    assert radarr | {"id": 0, "checked_at": None} == {
        "id": 0,
        "kind": "radarr",
        "name": "Radarr",
        "address": ADDRESS,
        "key_set": True,
        "key_hint": "4f2a",
        "personal_key_set": False,
        "personal_key_hint": None,
        "status": "unchecked",
        "detail": None,
        "checked_at": None,
        "app_version": None,
        "folders": None,
        "env_ignored": True,
        "verify_tls": True,
    }
    assert (tmdb["kind"], tmdb["key_hint"], tmdb["address"], tmdb["folders"]) == (
        "tmdb",
        "9c1e",
        None,
        None,
    )


async def test_a_test_says_how_it_went_and_saves_nothing(
    client: AsyncClient, outside: dict[str, Any]
) -> None:
    body = {"kind": "radarr", "address": ADDRESS + "/", "api_key": RADARR_KEY}
    response = await client.post("/api/connections/test", json=body)
    assert response.status_code == 200
    assert response.json() == {
        "status": "connected",
        "detail": None,
        "app_version": "7.0.3",
        "folders": [{"path": "/movies/4K", "state": "readable"}],
    }
    assert outside["asked"] == [("radarr", ADDRESS, RADARR_KEY)]
    outside["next"] = connections.Outcome("key_refused", "Radarr refused the API key (HTTP 401)")
    refused = await client.post("/api/connections/test", json=body)
    assert refused.status_code == 200 and refused.json()["status"] == "key_refused"
    _no_secret(refused)
    listed = (await client.get("/api/connections")).json()["items"]
    assert listed[0]["status"] == "not_set"


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (
            {"kind": "radarr", "address": "ftp://x", "api_key": RADARR_KEY},
            "Address: Must start with http:// or https://",
        ),
        (
            {"kind": "radarr", "address": "http://u:p@x", "api_key": RADARR_KEY},
            "Address: Must not contain a user name or password",
        ),
        ({"kind": "radarr", "address": ADDRESS}, "API key: Required"),
        ({"kind": "radarr", "address": ADDRESS, "api_key": "has space"}, "API key: Invalid"),
        ({"kind": "tmdb"}, "Read access token: Required"),
        ({"kind": "fanart", "api_key": "has space"}, "Project key: Invalid"),
        (
            {"kind": "fanart", "api_key": "a-project-key", "personal_key": "has space"},
            "Personal key: Invalid",
        ),
    ],
)
async def test_a_refused_address_or_key_is_a_422_with_a_reason(
    client: AsyncClient, outside: dict[str, Any], body: dict, reason: str
) -> None:
    response = await client.post("/api/connections/test", json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == reason
    assert outside["asked"] == []


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("radarr", "API key: Required"),
        ("tmdb", "Read access token: Required"),
        ("fanart", "Project key: Required"),
    ],
)
async def test_a_save_without_a_key_names_the_field_as_the_form_does(
    client: AsyncClient, outside: dict[str, Any], kind: str, reason: str
) -> None:
    body = {"kind": kind, "address": ADDRESS if kind == "radarr" else None}
    for key in ({}, {"api_key": "  "}):
        response = await client.post("/api/connections", json=body | key)
        assert (response.status_code, response.json()["detail"]) == (422, reason)
    assert outside["asked"] == []


async def test_a_malformed_body_does_not_echo_the_key(client: AsyncClient) -> None:
    body = {"kind": "radarr", "address": ADDRESS, "api_key": RADARR_KEY, "extra": RADARR_KEY}
    response = await client.post("/api/connections/test", json=body)
    assert response.status_code == 422
    _no_secret(response)
    response = await client.post("/api/connections", json={"kind": "sonarr", "api_key": RADARR_KEY})
    assert response.status_code == 422
    _no_secret(response)


async def test_save_refuses_a_failed_test(client: AsyncClient, outside: dict[str, Any]) -> None:
    outside["next"] = connections.Outcome("unreachable", "No answer at this address")
    body = {"kind": "radarr", "address": ADDRESS, "api_key": RADARR_KEY}
    response = await client.post("/api/connections", json=body)
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Not saved: No answer at this address",
        "outcome": {
            "status": "unreachable",
            "detail": "No answer at this address",
            "app_version": None,
            "folders": None,
        },
    }
    _no_secret(response)
    assert (await client.get("/api/connections")).json()["items"][0]["status"] == "not_set"


async def test_save_update_and_check(
    client: AsyncClient, outside: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    created = await client.post(
        "/api/connections",
        json={"kind": "radarr", "name": "Home", "address": ADDRESS, "api_key": RADARR_KEY},
    )
    assert created.status_code == 201
    _no_secret(created)
    entry = created.json()
    assert (entry["name"], entry["status"], entry["key_hint"], entry["app_version"]) == (
        "Home",
        "connected",
        "4f2a",
        "7.0.3",
    )
    connection_id = entry["id"]

    second = await client.post(
        "/api/connections", json={"kind": "radarr", "address": ADDRESS, "api_key": RADARR_KEY}
    )
    assert second.status_code == 409 and second.json()["detail"] == (
        "Radarr connections: 1 maximum"
    )

    # Changing only the path: tested and saved with the stored key, not retyped.
    other = ADDRESS + "/radarr"
    tested = await client.post(
        "/api/connections/test", json={"kind": "radarr", "address": other, "id": connection_id}
    )
    assert tested.json()["status"] == "connected"
    updated = await client.put(
        f"/api/connections/{connection_id}",
        json={"kind": "radarr", "name": "Home", "address": other},
    )
    assert updated.status_code == 200 and updated.json()["address"] == other
    assert outside["asked"][-2:] == [("radarr", other, RADARR_KEY)] * 2

    # A new key that fails is refused and the stored one stays.
    outside["next"] = connections.Outcome("key_refused", "Radarr refused the API key (HTTP 401)")
    refused = await client.put(
        f"/api/connections/{connection_id}",
        json={"kind": "radarr", "address": other, "api_key": NEW_KEY},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Not saved: Radarr refused the API key (HTTP 401)"
    _no_secret(refused)
    checked = await client.post(f"/api/connections/{connection_id}/check")
    assert checked.json()["status"] == "key_refused"
    assert outside["asked"][-1] == ("radarr", other, RADARR_KEY)

    outside["next"] = connections.Outcome("connected", None, "7.1.0", [])
    saved = await client.put(
        f"/api/connections/{connection_id}",
        json={"kind": "radarr", "address": other, "api_key": NEW_KEY},
    )
    assert saved.json()["key_hint"] == "7b7b" and saved.json()["status"] == "connected"
    _no_secret(saved)
    listed = await client.get("/api/connections")
    _no_secret(listed)
    for secret in SECRETS:
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "elsewhere",
    ["http://attacker.test:7878", "http://radarr.test:9999", "https://radarr.test:7878"],
)
async def test_the_stored_key_goes_only_to_the_address_it_was_saved_for(
    client: AsyncClient, outside: dict[str, Any], elsewhere: str
) -> None:
    created = await client.post(
        "/api/connections", json={"kind": "radarr", "address": ADDRESS, "api_key": RADARR_KEY}
    )
    connection_id = created.json()["id"]
    asked = len(outside["asked"])
    tested = await client.post(
        "/api/connections/test", json={"kind": "radarr", "address": elsewhere, "id": connection_id}
    )
    saved = await client.put(
        f"/api/connections/{connection_id}", json={"kind": "radarr", "address": elsewhere}
    )
    for response in (tested, saved):
        assert response.status_code == 422
        assert response.json()["detail"] == "Address changed. Enter the API key again."
        _no_secret(response)
    # Nothing was sent anywhere, and nothing changed.
    assert len(outside["asked"]) == asked
    listed = (await client.get("/api/connections")).json()["items"][0]
    assert listed["address"] == ADDRESS
    # With the key typed again, the new address is fine.
    retyped = await client.post(
        "/api/connections/test",
        json={"kind": "radarr", "address": elsewhere, "api_key": RADARR_KEY, "id": connection_id},
    )
    assert retyped.status_code == 200 and outside["asked"][-1] == ("radarr", elsewhere, RADARR_KEY)


async def test_an_unknown_connection_is_a_404(client: AsyncClient) -> None:
    assert (await client.post("/api/connections/99/check")).status_code == 404
    response = await client.put("/api/connections/99", json={"kind": "radarr", "address": ADDRESS})
    assert response.status_code == 404


async def test_tmdb_is_saved_with_its_token_alone(
    client: AsyncClient, outside: dict[str, Any]
) -> None:
    response = await client.post("/api/connections", json={"kind": "tmdb", "api_key": TMDB_TOKEN})
    assert response.status_code == 201
    assert (response.json()["address"], response.json()["key_hint"]) == (None, "9c1e")
    assert outside["asked"] == [("tmdb", None, TMDB_TOKEN)]
    _no_secret(response)


FANART_KEY = "fanart-project-key-0a1b"
FANART_PERSONAL = "fanart-personal-key-7c8d"


async def test_fanart_saves_two_keys_shows_neither_and_keeps_the_personal_one(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[Any, ...]] = []

    async def fake(kind: str, address: str | None, secret: str, *extra: str | None, **_):  # noqa: ANN001, ANN202, ANN003
        asked.append((kind, address, secret, *extra))
        return connections.Outcome("connected")

    monkeypatch.setattr(connections, "try_connection", fake)
    body = {"kind": "fanart", "api_key": FANART_KEY, "personal_key": FANART_PERSONAL}
    created = await client.post("/api/connections", json=body)
    assert created.status_code == 201
    entry = created.json()
    for secret in (FANART_KEY, FANART_PERSONAL):
        assert secret not in created.text
    assert (entry["kind"], entry["address"], entry["key_hint"]) == ("fanart", None, "0a1b")
    assert (entry["personal_key_set"], entry["personal_key_hint"]) == (True, "7c8d")
    assert asked == [("fanart", None, FANART_KEY, FANART_PERSONAL)]

    # No keys typed: both stored ones are kept and tested.
    kept = await client.put(f"/api/connections/{entry['id']}", json={"kind": "fanart"})
    assert kept.status_code == 200 and kept.json()["personal_key_set"] is True
    assert asked[-1] == ("fanart", None, FANART_KEY, FANART_PERSONAL)

    # An empty personal key removes it.
    cleared = await client.put(
        f"/api/connections/{entry['id']}", json={"kind": "fanart", "personal_key": ""}
    )
    assert cleared.json()["personal_key_set"] is False
    assert asked[-1] == ("fanart", None, FANART_KEY, None)


async def test_radarr_s_certificate_switch_is_kept_for_an_https_address_only(
    client: AsyncClient, outside: dict[str, Any]
) -> None:
    https = "https://radarr.test:7878"
    body = {"kind": "radarr", "address": https, "api_key": RADARR_KEY, "verify_tls": False}
    created = await client.post("/api/connections", json=body)
    assert created.status_code == 201
    entry = created.json()
    assert entry["verify_tls"] is False
    # Omitted on an update, or on a test of the stored row, the stored value applies.
    renamed = await client.put(
        f"/api/connections/{entry['id']}",
        json={"kind": "radarr", "name": "Home", "address": https},
    )
    assert renamed.json()["verify_tls"] is False
    tested = await client.post(
        "/api/connections/test", json={"kind": "radarr", "address": https, "id": entry["id"]}
    )
    assert tested.status_code == 200
    # An http address has no certificate: the switch does not apply.
    plain = await client.put(
        f"/api/connections/{entry['id']}",
        json={"kind": "radarr", "address": ADDRESS, "api_key": RADARR_KEY, "verify_tls": False},
    )
    assert plain.json()["verify_tls"] is True
    assert outside["verify"] == [False, False, False, True]
