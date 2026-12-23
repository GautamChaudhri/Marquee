"""Content-addressed poster backups under ``DATA_DIR/backups``:

- ``posters/<movie id>/<sha256>.jpg``: posters a write replaced (rollback history, named by
  ``deployments.backup_file``).
- ``deployed/<movie id>/<sha256>.jpg``: each movie's last Marquee-deployed poster (at most
  one active file per movie, replaced on a new deploy and cleared when rolled back to a
  library poster or no poster), used to restore missing posters after a folder replacement.

Every backup is named by the SHA-256 of its bytes and verified on read and write. Every
function here is blocking: call it off the event loop.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from marquee.config import settings
from marquee.fs.boundary import FilesystemBoundary, FilesystemBoundaryError, boundary_for_roots
from marquee.logging import PlainMessageError

ROOT = "backups"
POSTERS = "posters"
DEPLOYED = "deployed"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_KEY = re.compile(r"posters/[1-9][0-9]*/[0-9a-f]{64}\.jpg")
_DEPLOYED_KEY = re.compile(r"deployed/[1-9][0-9]*/[0-9a-f]{64}\.jpg")


class BackupError(PlainMessageError):
    """A backup is missing, cannot be written, or does not hold the bytes its name says."""


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def backup_key(movie_id: int, sha256: str) -> str:
    """The backup's name relative to the backups directory."""
    if movie_id < 1 or not _SHA256.fullmatch(sha256):
        raise BackupError("Backup not valid", f"movie {movie_id}, hash {sha256!r}")
    return f"{POSTERS}/{movie_id}/{sha256}.jpg"


def deployed_key(movie_id: int, sha256: str) -> str:
    """The deployed-poster backup's name relative to the backups directory."""
    if movie_id < 1 or not _SHA256.fullmatch(sha256):
        raise BackupError("Backup not valid", f"deployed, movie {movie_id}, hash {sha256!r}")
    return f"{DEPLOYED}/{movie_id}/{sha256}.jpg"


def _boundary(backups_dir: Path) -> FilesystemBoundary:
    backups_dir.mkdir(parents=True, exist_ok=True)
    return boundary_for_roots({ROOT: backups_dir}, access="read_write", purpose="backups")


def _read(boundary: FilesystemBoundary, base: Path, key: str) -> bytes | None:
    """The bytes stored under ``key``, or ``None`` when there is nothing there.

    The boundary resolves a symbolic link that stays inside the backups directory, so the
    file itself is checked first: a backup is a regular file, never a link.
    """
    try:
        if not stat.S_ISREG(os.lstat(base / key).st_mode):
            raise BackupError("Backup unreadable", f"{key} is not a regular file")
    except FileNotFoundError:
        return None
    try:
        fd = boundary.open_read(boundary.from_key(ROOT, key))
    except FilesystemBoundaryError as exc:
        if isinstance(exc.__cause__, FileNotFoundError) or "missing" in str(exc):
            return None
        raise BackupError("Backup unreadable", key) from exc
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


def _exists(backups_dir: Path, key: str) -> bool:
    return (backups_dir / key).exists() or (backups_dir / key).is_symlink()


def store(data: bytes, movie_id: int, backups_dir: Path | None = None) -> str:
    """Keep ``data`` as a backup of a poster of ``movie_id``; returns the backup's name.

    The file is written under a temporary name, flushed and synced, renamed into place, then
    read back and its hash checked. A backup already there with the right hash is left alone;
    one with the wrong hash is an error, never overwritten.
    """
    base = backups_dir or settings.backups_dir
    digest = sha256_of(data)
    key = backup_key(movie_id, digest)
    boundary = _boundary(base)
    if _exists(base, key):
        verify(key, digest, base)
        return key
    folder = boundary.create_directory(
        boundary.from_key(ROOT, f"{POSTERS}/{movie_id}"), mode=0o700, parents=True
    )
    staged, fd = boundary.temporary_file(folder, prefix=".backup-")
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        finally:
            os.close(fd)
        boundary.atomic_replace(staged, boundary.from_key(ROOT, key))
    except BaseException:
        boundary.delete_file(staged, missing_ok=True)
        raise
    verify(key, digest, base)
    return key


def verify(key: str, sha256: str, backups_dir: Path | None = None) -> bytes:
    """Read a backup and prove it holds the poster whose hash is ``sha256``; return its bytes."""
    base = backups_dir or settings.backups_dir
    if not _KEY.fullmatch(key):
        raise BackupError("Backup not valid", f"{key!r} is not a backup's name")
    data = _read(_boundary(base), base, key)
    if data is None:
        raise BackupError("Backup missing", key)
    actual = sha256_of(data)
    if actual != sha256 or not key.endswith(f"/{sha256}.jpg"):
        raise BackupError("Backup damaged", f"{key} holds bytes with hash {actual}")
    return data


def read_only(key: str, backups_dir: Path | None = None) -> bytes | None:
    """The bytes of the backup ``key``, or ``None`` when it is not there. Unlike
    :func:`verify` it creates nothing, not even the backups directory."""
    base = backups_dir or settings.backups_dir
    if not _KEY.fullmatch(key):
        raise BackupError("Backup not valid", f"{key!r} is not a backup's name")
    if not base.is_dir():
        return None
    boundary = boundary_for_roots({ROOT: base}, access="read", purpose="backups")
    return _read(boundary, base, key)


def exists(movie_id: int, sha256: str, backups_dir: Path | None = None) -> bool:
    """Whether a verified backup of this poster is kept."""
    try:
        verify(backup_key(movie_id, sha256), sha256, backups_dir)
    except BackupError:
        return False
    return True


def summary(backups_dir: Path | None = None) -> tuple[int, int]:
    """How many poster backups are kept, and their total size in bytes."""
    base = (backups_dir or settings.backups_dir) / POSTERS
    count = size = 0
    if base.is_dir():
        for path in base.rglob("*.jpg"):
            if path.is_file() and not path.is_symlink():
                count += 1
                size += path.stat().st_size
    return count, size


# ── Deployed-poster backups (one active backup per movie) ─────────────────


def _prune_other_deployed(
    boundary: FilesystemBoundary, base: Path, movie_id: int, keep_name: str | None
) -> None:
    """Delete any regular ``.jpg`` file in ``deployed/<movie_id>/`` other than ``keep_name``."""
    movie_dir = base / DEPLOYED / str(movie_id)
    if movie_dir.is_symlink() or not movie_dir.is_dir():
        return
    for entry in os.scandir(movie_dir):
        if entry.name == keep_name or entry.name.startswith(".deployed-"):
            continue
        if not entry.name.endswith(".jpg"):
            continue
        try:
            info = os.lstat(entry.path)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        rel = f"{DEPLOYED}/{movie_id}/{entry.name}"
        boundary.delete_file(boundary.from_key(ROOT, rel), missing_ok=True)


def store_deployed(data: bytes, movie_id: int, backups_dir: Path | None = None) -> str:
    """Keep ``data`` as the active deployed-poster backup of ``movie_id``, replacing any
    earlier deployed backup for that movie once the new file is written and verified."""
    base = backups_dir or settings.backups_dir
    digest = sha256_of(data)
    key = deployed_key(movie_id, digest)
    boundary = _boundary(base)
    if _exists(base, key):
        verify_deployed(key, digest, base)
        _prune_other_deployed(boundary, base, movie_id, f"{digest}.jpg")
        return key
    folder = boundary.create_directory(
        boundary.from_key(ROOT, f"{DEPLOYED}/{movie_id}"), mode=0o700, parents=True
    )
    staged, fd = boundary.temporary_file(folder, prefix=".deployed-")
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        finally:
            os.close(fd)
        boundary.atomic_replace(staged, boundary.from_key(ROOT, key))
    except BaseException:
        boundary.delete_file(staged, missing_ok=True)
        raise
    verify_deployed(key, digest, base)
    _prune_other_deployed(boundary, base, movie_id, f"{digest}.jpg")
    return key


def verify_deployed(key: str, sha256: str, backups_dir: Path | None = None) -> bytes:
    """Read a deployed-poster backup and prove its bytes hash to ``sha256``."""
    base = backups_dir or settings.backups_dir
    if not _DEPLOYED_KEY.fullmatch(key):
        raise BackupError("Backup not valid", f"{key!r} is not a deployed backup's name")
    data = _read(_boundary(base), base, key)
    if data is None:
        raise BackupError("Backup missing", key)
    actual = sha256_of(data)
    if actual != sha256 or not key.endswith(f"/{sha256}.jpg"):
        raise BackupError("Backup damaged", f"{key} holds bytes with hash {actual}")
    return data


def read_deployed(movie_id: int, sha256: str, backups_dir: Path | None = None) -> bytes | None:
    """Read and hash-verify ``movie_id``'s deployed backup for ``sha256``, or ``None`` when
    absent. Creates no folder; raises :class:`BackupError` when present and damaged or a link."""
    base = backups_dir or settings.backups_dir
    key = deployed_key(movie_id, sha256)
    if not base.is_dir():
        return None
    boundary = boundary_for_roots({ROOT: base}, access="read", purpose="backups")
    data = _read(boundary, base, key)
    if data is None:
        return None
    actual = sha256_of(data)
    if actual != sha256:
        raise BackupError("Backup damaged", f"{key} holds bytes with hash {actual}")
    return data


def exists_deployed(movie_id: int, sha256: str, backups_dir: Path | None = None) -> bool:
    """Whether a verified deployed backup of this poster is kept."""
    try:
        return read_deployed(movie_id, sha256, backups_dir) is not None
    except BackupError:
        return False


def clear_deployed(movie_id: int, backups_dir: Path | None = None) -> None:
    """Remove any deployed-poster backup kept for ``movie_id`` (for example after a manual
    restore back to the owner's library poster or no poster). Creates nothing when absent."""
    if movie_id < 1:
        raise BackupError("Backup not valid", f"movie {movie_id}")
    base = backups_dir or settings.backups_dir
    movie_dir = base / DEPLOYED / str(movie_id)
    if not base.is_dir() or movie_dir.is_symlink() or not movie_dir.is_dir():
        return
    boundary = _boundary(base)
    _prune_other_deployed(boundary, base, movie_id, keep_name=None)
    try:
        if not any(os.scandir(movie_dir)):
            boundary.cleanup_directory(boundary.from_key(ROOT, f"{DEPLOYED}/{movie_id}"))
    except (OSError, FilesystemBoundaryError):
        pass


def deployed_summary(backups_dir: Path | None = None) -> tuple[int, int]:
    """How many deployed-poster backups are kept, and their total size in bytes."""
    base = (backups_dir or settings.backups_dir) / DEPLOYED
    count = size = 0
    if base.is_dir() and not base.is_symlink():
        for path in base.rglob("*.jpg"):
            if path.is_file() and not path.is_symlink():
                count += 1
                size += path.stat().st_size
    return count, size
