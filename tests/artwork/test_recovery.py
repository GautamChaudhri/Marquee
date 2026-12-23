"""Automatic restoration of missing Marquee-deployed posters, deployed-backup lifecycle,
backfill from disk, and the ``poster_recovery`` job and CLI."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
import threading
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee import cli
from marquee.artwork import backup, deploy, recovery
from marquee.config import settings
from marquee.db import engine as db_engine_module
from marquee.db.engine import create_session_factory
from marquee.db.models import Artwork, Deployment, Movie, Notification, PosterRun, RunCandidate
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs import queue
from marquee.jobs.handlers import poster_write
from marquee.jobs.registry import JobContext, JobError, PermanentJobError
from marquee.library import app_settings, notifications
from marquee.library.sync import stat_poster

RADARR_ROOT = PurePosixPath("/radarr/movies")


def jpeg(colour: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (600, 900), colour).save(out, format="JPEG")
    return out.getvalue()


OWNERS = jpeg((20, 20, 20))
PICK_ONE = jpeg((220, 30, 30))
PICK_TWO = jpeg((30, 30, 220))
HAND_REPLACED = jpeg((30, 200, 50))


# ── Pure selection rules (no DB required) ─────────────────────────────────


def _dep(
    dep_id: int,
    *,
    action: str = "deploy",
    by: str = "owner",
    new_sha: str | None = "a" * 64,
    prev_sha: str | None = None,
    prev_origin: str | None = None,
    restores: int | None = None,
) -> Deployment:
    return Deployment(
        id=dep_id,
        movie_id=1,
        artwork_kind="poster",
        action=action,
        initiated_by=by,
        file_name="poster.jpg",
        new_sha256=new_sha,
        new_size_bytes=100 if new_sha else None,
        previous_sha256=prev_sha,
        previous_origin=prev_origin,
        restores_deployment_id=restores,
    )


def test_active_marquee_deployment_identifies_what_is_protected() -> None:
    assert recovery.active_marquee_deployment([], None) is None

    # Normal owner or policy deploy is protected.
    d1 = _dep(1, by="owner", new_sha="1" * 64, prev_sha="0" * 64, prev_origin="library")
    assert recovery.active_marquee_deployment([d1], None) is d1

    d_policy = _dep(2, by="policy", new_sha="2" * 64)
    assert recovery.active_marquee_deployment([d_policy], None) is d_policy

    # Manual restore back to the owner's library poster or no poster stops auto-restoration.
    r_library = _dep(3, action="restore", new_sha="0" * 64, restores=1)
    assert recovery.active_marquee_deployment([d1, r_library], None) is None

    r_none = _dep(4, action="restore", new_sha=None, restores=2)
    assert recovery.active_marquee_deployment([d_policy, r_none], None) is None

    # Manual restore that puts back an earlier Marquee poster stays protected.
    d2 = _dep(5, by="owner", new_sha="2" * 64, prev_sha="1" * 64, prev_origin="marquee")
    r_marquee = _dep(6, action="restore", new_sha="1" * 64, restores=5)
    assert recovery.active_marquee_deployment([d1, d2, r_marquee], None) is r_marquee

    # A sync that saw the owner replace Marquee's poster by hand (origin='library') stops it.
    hand = Artwork(
        movie_id=1,
        artwork_kind="poster",
        file_name="poster.jpg",
        sha256="9" * 64,
        size_bytes=10,
        origin="library",
    )
    assert recovery.active_marquee_deployment([d1], hand) is None


# ── Database + filesystem integration ─────────────────────────────────────


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str) -> tuple[Path, Path]:
    root = tmp_path / "movies"
    (root / "4K").mkdir(parents=True)
    data = tmp_path / "data"
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [root])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [RADARR_ROOT])
    monkeypatch.setattr(settings, "DATA_DIR", data)
    real = db_engine_module.create_engine
    monkeypatch.setattr(poster_write, "create_engine", lambda url=None: real(database_url))
    return root, data


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


async def _add_movie(
    sessions: async_sessionmaker[AsyncSession],
    root: Path,
    radarr_id: int,
    title: str,
    *,
    video_name: str | None = None,
) -> tuple[Movie, Path]:
    folder = root / "4K" / f"{title} (2000)"
    folder.mkdir(parents=True, exist_ok=True)
    if video_name:
        (folder / video_name).write_bytes(b"video")
    now = datetime.now(UTC)
    async with sessions() as session:
        movie = Movie(
            radarr_id=radarr_id,
            title=title,
            sort_title=title.lower(),
            year=2000,
            has_file=True,
            is_present=True,
            file_relative_path=video_name,
            radarr_path=str(RADARR_ROOT / "4K" / f"{title} (2000)"),
            last_seen_at=now,
        )
        session.add(movie)
        await session.commit()
        return movie, folder


@pytest.mark.db
async def test_deploy_stores_backup_rerun_replaces_it_and_radarr_wipe_is_restored(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    movie, folder = await _add_movie(
        sessions, root, 1, "Heat", video_name="Heat (2000) [Bluray-1080p].mkv"
    )
    (folder / "poster.jpg").write_bytes(OWNERS)

    # First deploy backs up OWNERS into backups/posters and PICK_ONE into backups/deployed.
    first = await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
            source_file="one.jpg",
        ),
    )
    assert first.outcome == "written"
    assert backup.exists_deployed(movie.id, backup.sha256_of(PICK_ONE))

    # Rerun deploys PICK_TWO: replaces deployed backup so only PICK_TWO is kept in deployed/.
    second = await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_TWO,
            source=SourceRef("mediux-two.jpg", "mediux", "asset-2", {"creator_username": "sexten"}),
            new_origin="marquee",
            action="deploy",
            initiated_by="policy",
            job_id=None,
            source_file="mediux-two.jpg",
        ),
    )
    assert second.outcome == "written"
    assert backup.exists_deployed(movie.id, backup.sha256_of(PICK_TWO))
    assert not backup.exists_deployed(movie.id, backup.sha256_of(PICK_ONE))

    # Simulate Radarr upgrading the movie: deletes the whole folder and recreates it with a new file.
    shutil.rmtree(folder)
    folder.mkdir()
    (folder / "Heat (2000) [Remux-2160p].mkv").write_bytes(b"upgraded video")
    assert not (folder / "poster.jpg").exists()

    # Dry run changes nothing on disk or in the database.
    dry = await recovery.recover_posters(sessions, dry_run=True)
    assert (dry.checked, dry.restored) == (1, 1)
    assert not (folder / "poster.jpg").exists()

    # Real recovery pass restores PICK_TWO and records action='recover', preserving 'policy'.
    report = await recovery.recover_posters(sessions)
    assert (report.checked, report.restored, report.intact) == (1, 1, 0)
    assert (folder / "poster.jpg").read_bytes() == PICK_TWO

    async with sessions() as session:
        art = await session.scalar(select(Artwork).where(Artwork.movie_id == movie.id))
        newest = await deploy.newest_deployment(session, movie.id)
    assert art is not None and (art.origin, art.sha256) == ("marquee", backup.sha256_of(PICK_TWO))
    assert newest is not None
    assert (newest.action, newest.initiated_by, newest.source_file) == (
        "recover",
        "policy",
        "mediux-two.jpg",
    )
    assert (newest.provider, newest.provider_ref, newest.provider_meta) == (
        "mediux",
        "asset-2",
        {"creator_username": "sexten"},
    )
    # Policy ownership is preserved after recovery so DEPLOY_POLICY=missing still recognises it.
    assert poster_write.policy_owns(art, newest, backup.sha256_of(PICK_TWO))

    # Running again now sees the restored poster intact and writes nothing more.
    again = await recovery.recover_posters(sessions)
    assert (again.checked, again.restored, again.intact) == (1, 0, 1)


@pytest.mark.db
async def test_manual_rollback_to_library_poster_clears_deployed_backup_and_is_not_overwritten(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    movie, folder = await _add_movie(sessions, root, 1, "Alien", video_name="Alien.mkv")
    (folder / "poster.jpg").write_bytes(OWNERS)

    deployed = await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
        ),
    )
    assert backup.exists_deployed(movie.id, backup.sha256_of(PICK_ONE))

    # Manual restore back to OWNERS (origin 'library') clears the deployed backup.
    await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=OWNERS,
            new_origin="library",
            action="restore",
            initiated_by="owner",
            job_id=None,
            restores_deployment_id=deployed.deployment_id,
        ),
    )
    assert backup.deployed_summary() == (0, 0)

    # Even if the folder's poster is later removed, auto-recovery does not put PICK_ONE back.
    (folder / "poster.jpg").unlink()
    report = await recovery.recover_posters(sessions)
    assert (report.checked, report.restored) == (0, 0)
    assert not (folder / "poster.jpg").exists()


@pytest.mark.db
async def test_existing_replaced_poster_is_never_overwritten(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    movie, folder = await _add_movie(sessions, root, 1, "Ronin", video_name="Ronin.mkv")
    await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
        ),
    )
    # User drops a different poster into the folder by hand.
    (folder / "poster.jpg").write_bytes(HAND_REPLACED)

    report = await recovery.recover_posters(sessions)

    assert (report.checked, report.replaced, report.restored) == (1, 1, 0)
    assert (folder / "poster.jpg").read_bytes() == HAND_REPLACED


@pytest.mark.db
async def test_backfills_already_deployed_posters_and_follows_filename_pattern_on_upgrade(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    async with sessions() as session:
        await app_settings.save(session, {"poster_file_name": "{filename}"})

    movie, folder = await _add_movie(
        sessions, root, 1, "Arrival", video_name="Arrival (2000) [1080p].mkv"
    )
    old_poster = folder / "Arrival (2000) [1080p].jpg"
    old_poster.write_bytes(PICK_ONE)
    found = stat_poster(old_poster)
    assert found is not None
    sha = backup.sha256_of(PICK_ONE)

    # Simulate a pre-feature deployment: row in DB and poster on disk, but no deployed backup yet.
    now = datetime.now(UTC)
    async with sessions() as session:
        session.add(
            Artwork(
                movie_id=movie.id,
                artwork_kind="poster",
                file_name=old_poster.name,
                sha256=sha,
                size_bytes=found.size_bytes,
                file_modified_at=found.modified_at,
                origin="marquee",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        session.add(
            Deployment(
                movie_id=movie.id,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                file_name=old_poster.name,
                new_sha256=sha,
                new_size_bytes=len(PICK_ONE),
                source_file="arrival.jpg",
            )
        )
        await session.commit()
    assert not backup.exists_deployed(movie.id, sha)

    # First pass backfills the deployed backup from the intact poster on disk.
    first = await recovery.recover_posters(sessions)
    assert (first.checked, first.backfilled, first.intact, first.restored) == (1, 1, 1, 0)
    assert backup.exists_deployed(movie.id, sha)

    # Radarr upgrades the folder & video file BEFORE library_sync has updated file_relative_path:
    # recovery sees the recorded 1080p video file is gone and defers instead of writing stale name.
    shutil.rmtree(folder)
    folder.mkdir()
    (folder / "Arrival (2000) [2160p].mkv").write_bytes(b"4k")
    before_sync = await recovery.recover_posters(sessions)
    assert (before_sync.stale_movie_file, before_sync.restored) == (1, 0)
    assert not (folder / "Arrival (2000) [1080p].jpg").exists()

    # Once library_sync updates file_relative_path to 2160p, recovery writes Arrival [2160p].jpg.
    async with sessions() as session:
        row = await session.get(Movie, movie.id)
        assert row is not None
        row.file_relative_path = "Arrival (2000) [2160p].mkv"
        await session.commit()

    after_sync = await recovery.recover_posters(sessions)
    assert (after_sync.restored, after_sync.stale_movie_file) == (1, 0)
    assert (folder / "Arrival (2000) [2160p].jpg").read_bytes() == PICK_ONE


@pytest.mark.db
async def test_unmounted_or_empty_movie_root_stops_without_touching_anything(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    movie, folder = await _add_movie(sessions, root, 1, "Sicario", video_name="Sicario.mkv")
    await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
        ),
    )

    # Empty root folder (as an unmounted mountpoint looks) raises retryable RecoveryUnavailableError.
    shutil.rmtree(root / "4K")
    with pytest.raises(recovery.RecoveryUnavailableError, match="Check that the share is mounted"):
        await recovery.recover_posters(sessions)

    # Handler maps RecoveryUnavailableError to retryable JobError (not PermanentJobError).
    ctx = JobContext(99, {}, threading.Event(), lambda *_: None)
    with pytest.raises(JobError) as raised:
        await poster_write.poster_recovery(ctx)
    assert not isinstance(raised.value, PermanentJobError)


@pytest.mark.db
async def test_skips_movie_with_active_write_job_and_cli_recover_works(
    env: tuple[Path, Path],
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, _ = env
    m1, f1 = await _add_movie(sessions, root, 1, "Dune", video_name="Dune.mkv")
    m2, f2 = await _add_movie(sessions, root, 2, "Signs", video_name="Signs.mkv")
    for movie in (m1, m2):
        await deploy.write_poster(
            sessions,
            deploy.Write(
                movie=movie,
                new=PICK_ONE,
                new_origin="marquee",
                action="deploy",
                initiated_by="owner",
                job_id=None,
            ),
        )
    (f1 / "poster.jpg").unlink()
    (f2 / "poster.jpg").unlink()

    # Queue a pending poster_deploy for m1: recovery skips m1 and restores m2.
    async with sessions() as session:
        run = PosterRun(
            movie_id=m1.id,
            state="completed",
            run_folder="00000001-dune",
            started_at=datetime.now(UTC),
        )
        session.add(run)
        await session.flush()
        cand = RunCandidate(
            run_id=run.id, source_file="c.jpg", sha256="1" * 64, rank=1, is_pick=True
        )
        session.add(cand)
        await session.flush()
        await poster_write.enqueue_deploy(session, cand.id)

    parsed = make_url(database_url)
    monkeypatch.setattr(settings, "POSTGRES_USER", parsed.username)
    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", SecretStr(parsed.password or ""))
    monkeypatch.setattr(settings, "POSTGRES_HOST", parsed.host)
    monkeypatch.setattr(settings, "POSTGRES_PORT", parsed.port)
    monkeypatch.setattr(settings, "POSTGRES_DB", parsed.database)
    monkeypatch.setattr(cli, "_quiet_logging", lambda level="ERROR": None)

    code = await asyncio.to_thread(cli.main, ["deployments", "recover", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert (payload["checked"], payload["restored"], payload["active_write"]) == (2, 1, 1)
    assert not (f1 / "poster.jpg").exists()
    assert (f2 / "poster.jpg").read_bytes() == PICK_ONE


@pytest.mark.db
async def test_failed_poster_recovery_job_records_failed_write_notification(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as session:
        await notifications.save_target(session, "webhook", "http://receiver.local:9999/hook")
        job, _ = await queue.add_job(session, poster_write.POSTER_RECOVERY, {})
        await session.commit()
        claimed = await queue.claim(session, ["media_write"])
        assert claimed is not None and claimed.id == job.id
        # Exhaust attempts (max_attempts=3) with a permanent failure.
        await queue.fail(session, job.id, "permission denied on movie root", permanent=True)
        messages = list(await session.scalars(select(Notification)))
    assert len(messages) == 1
    assert messages[0].title == "Missing poster recovery failed"
    assert messages[0].body == "Reason: Permission denied"


@pytest.mark.db
async def test_recovers_from_inplace_filename_fallback_and_historical_rollback_backup(
    env: tuple[Path, Path], sessions: async_sessionmaker[AsyncSession]
) -> None:
    root, _ = env
    async with sessions() as session:
        await app_settings.save(session, {"poster_file_name": "{filename}"})

    # Movie 1: in-place video upgrade left the old {filename}.jpg on disk, with no deployed backup yet.
    m1, f1 = await _add_movie(sessions, root, 1, "Collateral", video_name="Collateral [2160p].mkv")
    old_name = "Collateral [1080p].jpg"
    (f1 / old_name).write_bytes(PICK_ONE)
    sha1 = backup.sha256_of(PICK_ONE)

    # Movie 2: folder wiped before deployed backups existed, but bytes sit in backups/posters/.
    m2, f2 = await _add_movie(sessions, root, 2, "Miami Vice", video_name="Miami Vice [2160p].mkv")
    sha2 = backup.sha256_of(PICK_TWO)
    backup.store(PICK_TWO, m2.id)

    async with sessions() as session:
        session.add_all(
            [
                Deployment(
                    movie_id=m1.id,
                    artwork_kind="poster",
                    action="deploy",
                    initiated_by="owner",
                    file_name=old_name,
                    new_sha256=sha1,
                    new_size_bytes=len(PICK_ONE),
                ),
                Deployment(
                    movie_id=m2.id,
                    artwork_kind="poster",
                    action="deploy",
                    initiated_by="policy",
                    file_name="Miami Vice [1080p].jpg",
                    new_sha256=sha2,
                    new_size_bytes=len(PICK_TWO),
                ),
            ]
        )
        await session.commit()

    report = await recovery.recover_posters(sessions)

    assert (report.checked, report.restored, report.backfilled) == (2, 2, 2)
    assert (f1 / "Collateral [2160p].jpg").read_bytes() == PICK_ONE
    assert (f2 / "Miami Vice [2160p].jpg").read_bytes() == PICK_TWO
    assert backup.exists_deployed(m1.id, sha1)
    assert backup.exists_deployed(m2.id, sha2)


@pytest.mark.db
async def test_manual_restore_of_earlier_marquee_poster_stays_protected_and_cli_text_output(
    env: tuple[Path, Path],
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, _ = env
    movie, folder = await _add_movie(sessions, root, 1, "Thief", video_name="Thief.mkv")
    await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
        ),
    )
    second = await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_TWO,
            new_origin="marquee",
            action="deploy",
            initiated_by="owner",
            job_id=None,
        ),
    )
    # Manually restore back to before deployment 2 (which was PICK_ONE, origin 'marquee').
    await deploy.write_poster(
        sessions,
        deploy.Write(
            movie=movie,
            new=PICK_ONE,
            new_origin="marquee",
            action="restore",
            initiated_by="owner",
            job_id=None,
            restores_deployment_id=second.deployment_id,
        ),
    )
    assert backup.exists_deployed(movie.id, backup.sha256_of(PICK_ONE))
    assert not backup.exists_deployed(movie.id, backup.sha256_of(PICK_TWO))

    # Wipe folder poster and run CLI dry-run + real recovery + list in human-readable text mode.
    (folder / "poster.jpg").unlink()
    parsed = make_url(database_url)
    monkeypatch.setattr(settings, "POSTGRES_USER", parsed.username)
    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", SecretStr(parsed.password or ""))
    monkeypatch.setattr(settings, "POSTGRES_HOST", parsed.host)
    monkeypatch.setattr(settings, "POSTGRES_PORT", parsed.port)
    monkeypatch.setattr(settings, "POSTGRES_DB", parsed.database)
    monkeypatch.setattr(cli, "_quiet_logging", lambda level="ERROR": None)

    assert await asyncio.to_thread(cli.main, ["deployments", "recover", "--dry-run"]) == 0
    dry_out = capsys.readouterr().out
    assert "would restore 1" in dry_out and "dry run   nothing was written" in dry_out
    assert not (folder / "poster.jpg").exists()

    assert await asyncio.to_thread(cli.main, ["deployments", "recover"]) == 0
    real_out = capsys.readouterr().out
    assert "restored 1" in real_out
    assert (folder / "poster.jpg").read_bytes() == PICK_ONE

    assert await asyncio.to_thread(cli.main, ["deployments", "list"]) == 0
    list_out = capsys.readouterr().out
    assert "recover" in list_out
