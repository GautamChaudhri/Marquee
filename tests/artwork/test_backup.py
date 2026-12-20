"""Content-addressed poster backups."""

from __future__ import annotations

from pathlib import Path

import pytest

from marquee.artwork import backup


def test_a_backup_is_named_by_its_bytes_and_verified(tmp_path: Path) -> None:
    key = backup.store(b"old poster", 7, tmp_path)

    assert key == f"posters/7/{backup.sha256_of(b'old poster')}.jpg"
    assert (tmp_path / key).read_bytes() == b"old poster"
    assert backup.verify(key, backup.sha256_of(b"old poster"), tmp_path) == b"old poster"
    assert backup.exists(7, backup.sha256_of(b"old poster"), tmp_path)
    assert not list((tmp_path / "posters" / "7").glob(".backup-*"))


def test_storing_the_same_bytes_twice_keeps_one_file(tmp_path: Path) -> None:
    first = backup.store(b"same", 3, tmp_path)
    mtime = (tmp_path / first).stat().st_mtime_ns
    second = backup.store(b"same", 3, tmp_path)

    assert first == second
    assert (tmp_path / first).stat().st_mtime_ns == mtime
    assert len(list((tmp_path / "posters" / "3").iterdir())) == 1


def test_a_backup_with_the_wrong_bytes_is_an_error_not_overwritten(tmp_path: Path) -> None:
    key = backup.backup_key(3, backup.sha256_of(b"expected"))
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_bytes(b"tampered")

    with pytest.raises(backup.BackupError, match="holds bytes with hash"):
        backup.store(b"expected", 3, tmp_path)
    assert (tmp_path / key).read_bytes() == b"tampered"
    assert not backup.exists(3, backup.sha256_of(b"expected"), tmp_path)


def test_a_missing_backup_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(backup.BackupError, match="is missing"):
        backup.verify(backup.backup_key(1, "a" * 64), "a" * 64, tmp_path)


@pytest.mark.parametrize(
    "key",
    ["../x.jpg", "/abs/posters/1/x.jpg", "posters/1/short.jpg", "posters/0/" + "a" * 64 + ".jpg"],
)
def test_only_backup_names_are_read(tmp_path: Path, key: str) -> None:
    with pytest.raises(backup.BackupError, match="not a backup's name"):
        backup.verify(key, "a" * 64, tmp_path)


def test_a_symlinked_backup_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.jpg"
    elsewhere.write_bytes(b"x")
    key = backup.backup_key(2, backup.sha256_of(b"x"))
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).symlink_to(elsewhere)
    with pytest.raises(backup.BackupError):
        backup.verify(key, backup.sha256_of(b"x"), tmp_path)


def test_backup_names_need_a_movie_and_a_digest() -> None:
    with pytest.raises(backup.BackupError):
        backup.backup_key(0, "a" * 64)
    with pytest.raises(backup.BackupError):
        backup.backup_key(1, "not-a-digest")


def test_summary_counts_kept_backups(tmp_path: Path) -> None:
    assert backup.summary(tmp_path) == (0, 0)
    backup.store(b"one", 1, tmp_path)
    backup.store(b"three", 2, tmp_path)
    assert backup.summary(tmp_path) == (2, len(b"one") + len(b"three"))


def test_deployed_backup_stores_verifies_and_replaces_previous_for_movie(tmp_path: Path) -> None:
    first_sha = backup.sha256_of(b"first deployed")
    second_sha = backup.sha256_of(b"second deployed")

    first_key = backup.store_deployed(b"first deployed", 12, tmp_path)
    assert first_key == f"deployed/12/{first_sha}.jpg"
    assert backup.exists_deployed(12, first_sha, tmp_path)
    assert backup.read_deployed(12, first_sha, tmp_path) == b"first deployed"
    assert backup.deployed_summary(tmp_path) == (1, len(b"first deployed"))
    assert backup.summary(tmp_path) == (0, 0)  # isolated from rollback backups

    second_key = backup.store_deployed(b"second deployed", 12, tmp_path)
    assert second_key == f"deployed/12/{second_sha}.jpg"
    assert backup.exists_deployed(12, second_sha, tmp_path)
    assert not backup.exists_deployed(12, first_sha, tmp_path)
    assert [p.name for p in (tmp_path / "deployed" / "12").iterdir()] == [f"{second_sha}.jpg"]
    assert backup.deployed_summary(tmp_path) == (1, len(b"second deployed"))


def test_clear_deployed_removes_movie_backup_and_leaves_others(tmp_path: Path) -> None:
    absent = tmp_path / "backups"
    backup.clear_deployed(99, absent)  # creates nothing when absent
    assert not absent.exists()

    backup.store_deployed(b"movie 1", 1, tmp_path)
    backup.store_deployed(b"movie 2", 2, tmp_path)
    backup.store(b"rollback 1", 1, tmp_path)

    backup.clear_deployed(1, tmp_path)

    assert not (tmp_path / "deployed" / "1").exists()
    assert backup.exists_deployed(2, backup.sha256_of(b"movie 2"), tmp_path)
    assert backup.exists(1, backup.sha256_of(b"rollback 1"), tmp_path)


def test_tampered_or_symlinked_deployed_backup_is_refused(tmp_path: Path) -> None:
    sha = backup.sha256_of(b"expected")
    key = backup.deployed_key(4, sha)
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_bytes(b"corrupted")

    with pytest.raises(backup.BackupError, match="holds bytes with hash"):
        backup.read_deployed(4, sha, tmp_path)
    assert not backup.exists_deployed(4, sha, tmp_path)

    (tmp_path / key).unlink()
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"expected")
    (tmp_path / key).symlink_to(outside)
    with pytest.raises(backup.BackupError):
        backup.read_deployed(4, sha, tmp_path)
    assert not backup.exists_deployed(4, sha, tmp_path)
