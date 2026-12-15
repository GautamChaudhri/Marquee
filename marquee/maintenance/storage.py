"""Clearing the thumbnail cache, from the Settings page.

Thumbnails are small copies of posters the web app asks for; any of them is made again on
the next request, so clearing them loses nothing. Every file in ``cache/thumbs/`` is
deleted through the filesystem boundary rooted at the data folder; a link, a folder, or
anything that resolves outside ``cache/thumbs/`` is left alone.
"""

from __future__ import annotations

import logging
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from marquee.config import settings
from marquee.fs.boundary import FilesystemBoundaryError, boundary_for_roots

logger = logging.getLogger(__name__)

_ROOT = "data"


@dataclass(frozen=True)
class Cleared:
    count: int
    bytes: int


def clear_thumbnails(data_dir: Path | None = None) -> Cleared:
    """Blocking: delete every file directly in ``cache/thumbs/``; how many went and their
    bytes. A folder that is not there clears nothing."""
    data = (data_dir or settings.DATA_DIR).resolve()
    folder = data / "cache" / "thumbs"
    if folder.is_symlink() or not folder.is_dir():
        return Cleared(0, 0)
    inside = folder.resolve()
    boundary = boundary_for_roots({_ROOT: data}, access="read_write", purpose="thumbnails")
    count = size = 0
    for entry in os.scandir(folder):
        path = Path(entry.path)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or path.resolve().parent != inside:
            continue
        try:
            classified = boundary.classify(path, roots=(_ROOT,), write=True)
            if boundary.delete_file(classified):
                count += 1
                size += info.st_size
        except (OSError, FilesystemBoundaryError) as exc:
            logger.warning("STORAGE | a thumbnail stays: %s", exc)
    logger.info("STORAGE | thumbnails cleared: %d file(s), %d bytes", count, size)
    return Cleared(count, size)
