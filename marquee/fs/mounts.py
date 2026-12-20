"""What this process's mount table says about a folder, read without writing anything.

The doctor and the worker's health check ask it whether a library folder can be written:
the mount's options first (a read-only mount), then the folder's permission bits. Nothing
here writes a file to find out.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path

MOUNTINFO = Path("/proc/self/mountinfo")


def unescape_mount_path(field: str) -> str:
    """mountinfo writes a space, tab, newline, or backslash in a path as an octal escape."""
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), field)


def mount_read_only(path: Path, mountinfo: Path = MOUNTINFO) -> bool | None:
    """Whether the mount ``path`` is on is read-only, from this process's mount table; ``None``
    when the table cannot say. Reads the table only: nothing is written to find out."""
    try:
        lines = mountinfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    target = os.path.realpath(path)
    found: tuple[str, bool] | None = None
    for line in lines:
        fields = line.split(" ")
        if "-" not in fields[6:] or len(fields) < 10:
            continue
        mount_point = unescape_mount_path(fields[4])
        inside = (
            mount_point == "/"
            or target == mount_point
            or target.startswith(mount_point.rstrip("/") + "/")
        )
        if not inside:
            continue
        separator = fields.index("-", 6)
        options = set(fields[5].split(","))
        if len(fields) > separator + 3:
            options |= set(fields[separator + 3].split(","))
        # The deepest mount holds the path; of two at the same point, the later one is on top.
        if found is None or len(mount_point) >= len(found[0]):
            found = (mount_point, "ro" in options)
    return None if found is None else found[1]


def write_blocker(
    root: Path, read_only: Callable[[Path], bool | None] = mount_read_only
) -> str | None:
    """Why this process could not write in ``root``, judged without writing: first the
    mount's options, then the folder's permission bits. ``None`` when it could."""
    if read_only(root):
        return "mounted read-only"
    if not os.access(root, os.W_OK | os.X_OK):
        return f"its permission bits do not let user {os.geteuid()} write"
    return None
