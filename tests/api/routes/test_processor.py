"""The Engine tab's Processor row: GET and PUT /api/settings/processor."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.db.engine import create_session_factory
from marquee.library import processor
from marquee.ml.backends import Detection

pytestmark = pytest.mark.db

GPU = {
    "nvidia": Detection(True, "GeForce RTX 3070", "found"),
    "cpu": Detection(True, None, "always"),
}
NO_GPU = {"nvidia": Detection(False, None, "none"), "cpu": Detection(True, None, "always")}


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


async def _reported(db_engine: AsyncEngine, found: dict) -> None:
    async with create_session_factory(db_engine)() as session:
        await processor.record_detection(session, found)


async def test_before_a_worker_reported(client: AsyncClient) -> None:
    response = await client.get("/api/settings/processor")
    assert response.status_code == 200
    body = response.json()
    assert body["value"] == "auto" and body["reported"] is False
    assert body["effective"] is None and body["checked_at"] is None


async def test_choosing_the_cpu_on_a_gpu_host(client: AsyncClient, db_engine: AsyncEngine) -> None:
    await _reported(db_engine, GPU)
    body = (await client.get("/api/settings/processor")).json()
    assert [c["label"] for c in body["choices"]] == [
        "Automatic",
        "NVIDIA GPU (GeForce RTX 3070)",
        "CPU",
    ]
    assert body["effective"] == "NVIDIA GPU (GeForce RTX 3070)"
    saved = await client.put("/api/settings/processor", json={"processor": "cpu"})
    assert saved.status_code == 200
    assert saved.json()["value"] == "cpu" and saved.json()["effective"] == "CPU"
    values = (await client.get("/api/settings")).json()["values"]
    assert values["processor"] == "cpu"


async def test_a_gpu_the_worker_found_unusable_is_refused(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    await _reported(db_engine, NO_GPU)
    refused = await client.put("/api/settings/processor", json={"processor": "nvidia"})
    assert refused.status_code == 422
    assert "NVIDIA GPU is not usable on this host" in refused.text
    assert (await client.get("/api/settings/processor")).json()["value"] == "auto"


async def test_only_the_three_choices_and_only_through_this_route(client: AsyncClient) -> None:
    bad = await client.put("/api/settings/processor", json={"processor": "openvino"})
    assert bad.status_code == 422
    general = await client.put("/api/settings", json={"processor": "cpu"})
    assert general.status_code == 422
