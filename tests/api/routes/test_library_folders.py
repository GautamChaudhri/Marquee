"""The Library folders card's routes and the folder picker's listing."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, Movie
from marquee.library import folder_report

pytestmark = pytest.mark.db

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture
def data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [])
    folder = tmp_path / "data"
    (folder / "secrets").mkdir(parents=True)
    monkeypatch.setattr(settings, "DATA_DIR", folder)
    return folder


@pytest.fixture
def radarr(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    answer: dict[str, object] = {"roots": ["/data/movies/4K"], "note": None}

    async def fake(session: AsyncSession) -> tuple[list[str] | None, str | None]:
        return answer["roots"], answer["note"]  # type: ignore[return-value]

    monkeypatch.setattr(folder_report, "radarr_root_folders", fake)
    return answer


async def _stored(db_engine: AsyncEngine) -> object:
    async with create_session_factory(db_engine)() as session:
        return await session.scalar(
            select(AppSetting.value).where(AppSetting.key == "library_folders")
        )


async def test_get_then_save_then_read_back(
    client: AsyncClient, db_engine: AsyncEngine, tmp_path: Path, data: Path, radarr: dict
) -> None:
    local = tmp_path / "share" / "4K"
    (local / "Heat (1995)").mkdir(parents=True)
    async with create_session_factory(db_engine)() as session:
        session.add(
            Movie(
                radarr_id=1,
                title="Heat",
                sort_title="heat",
                radarr_path="/data/movies/4K/Heat (1995)",
                has_file=True,
                genres=[],
                last_seen_at=NOW,
            )
        )
        await session.commit()

    before = (await client.get("/api/library-folders")).json()
    assert before["source"] == "none" and before["pairs"] == []
    assert before["roots"] == [
        {
            "radarr": "/data/movies/4K",
            "local": None,
            "state": "not_set",
            "movies_total": 1,
            "movies_found": None,
            "writable": None,
            "writable_checked_at": None,
        }
    ]
    assert before["example"] == {"radarr": "/data/movies/4K/Heat (1995)", "local": None}

    saved = await client.put(
        "/api/library-folders", json={"pairs": [{"radarr": "/data/movies/4K", "local": str(local)}]}
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["source"] == "settings"
    assert body["pairs"] == [{"radarr": "/data/movies/4K", "local": str(local)}]
    (root,) = body["roots"]
    assert (root["state"], root["movies_found"], root["movies_total"]) == ("found", 1, 1)
    assert body["example"]["local"] == str(local / "Heat (1995)")
    assert await _stored(db_engine) == [{"radarr": "/data/movies/4K", "local": str(local)}]


async def test_a_refused_pair_saves_nothing_and_names_its_row(
    client: AsyncClient, db_engine: AsyncEngine, tmp_path: Path, data: Path, radarr: dict
) -> None:
    good = tmp_path / "good"
    good.mkdir()
    response = await client.put(
        "/api/library-folders",
        json={
            "pairs": [
                {"radarr": "/data/movies/4K", "local": str(good)},
                {"radarr": "/data/movies/1080p", "local": str(tmp_path / "missing")},
            ]
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Row 2: Folder in Marquee does not exist on this machine."
    assert await _stored(db_engine) is None


async def test_a_save_is_refused_while_the_environment_sets_them(
    client: AsyncClient,
    db_engine: AsyncEngine,
    tmp_path: Path,
    data: Path,
    radarr: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = tmp_path / "env"
    env.mkdir()
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [env])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/data/movies/4K")])
    body = (await client.get("/api/library-folders")).json()
    assert body["source"] == "environment"
    assert body["pairs"] == [{"radarr": "/data/movies/4K", "local": str(env)}]
    response = await client.put(
        "/api/library-folders", json={"pairs": [{"radarr": "/data/movies/4K", "local": str(env)}]}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Set by MOVIE_ROOTS in the environment."
    assert await _stored(db_engine) is None


async def test_detect_without_radarr_says_why(
    client: AsyncClient, data: Path, radarr: dict
) -> None:
    radarr.update(roots=None, note="Radarr is not set. Showing the saved folders only.")
    response = await client.post("/api/library-folders/detect")
    assert response.status_code == 200
    assert response.json() == {
        "proposals": [],
        "complete": True,
        "note": "Radarr is not set. Showing the saved folders only.",
    }


async def test_detect_proposes_and_saves_nothing(
    client: AsyncClient,
    db_engine: AsyncEngine,
    tmp_path: Path,
    data: Path,
    radarr: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "mnt" / "4K" / "Heat (1995)").mkdir(parents=True)
    async with create_session_factory(db_engine)() as session:
        session.add(
            Movie(
                radarr_id=1,
                title="Heat",
                sort_title="heat",
                radarr_path="/data/movies/4K/Heat (1995)",
                has_file=True,
                genres=[],
                last_seen_at=NOW,
            )
        )
        await session.commit()
    walked = folder_report.detect_folders
    monkeypatch.setattr(
        folder_report,
        "detect_folders",
        lambda samples, data_dir: walked(samples, data_dir, start=tmp_path),
    )
    response = await client.post("/api/library-folders/detect")
    assert response.json() == {
        "proposals": [{"radarr": "/data/movies/4K", "local": str(tmp_path / "mnt" / "4K")}],
        "complete": True,
        "note": None,
    }
    assert await _stored(db_engine) is None


async def test_the_filesystem_lists_folders_and_says_why_not(
    client: AsyncClient, tmp_path: Path, data: Path
) -> None:
    (tmp_path / "Movies").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "a.txt").write_text("x")
    listing = (await client.get("/api/filesystem", params={"path": str(tmp_path)})).json()
    assert listing["error"] is None and listing["parent"] == str(tmp_path.parent)
    assert [child["name"] for child in listing["children"]] == ["data", "Movies"]
    assert listing["truncated"] is False
    inside_data = (await client.get("/api/filesystem", params={"path": str(data)})).json()
    assert inside_data["children"] == []  # never the secrets folder
    missing = (await client.get("/api/filesystem", params={"path": str(tmp_path / "x")})).json()
    assert missing["error"] == "not_found"
    file = (await client.get("/api/filesystem", params={"path": str(tmp_path / "a.txt")})).json()
    assert file["error"] == "not_a_folder"
    relative = (await client.get("/api/filesystem", params={"path": "movies"})).json()
    assert relative["error"] == "not_absolute"
