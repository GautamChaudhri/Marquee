"""The mount table reader and the write check built on it. Nothing is written to find out
(the table's own parsing is tested through the doctor, which imports it)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from marquee.fs.mounts import mount_read_only, unescape_mount_path, write_blocker


def test_an_escaped_mount_path_reads_back() -> None:
    assert unescape_mount_path(r"/with\040space\011and\134slash") == "/with space\tand\\slash"


def test_a_table_that_cannot_be_read_says_nothing(tmp_path: Path) -> None:
    assert mount_read_only(tmp_path, tmp_path / "absent") is None


def test_a_read_only_mount_blocks_first(tmp_path: Path) -> None:
    assert write_blocker(tmp_path, read_only=lambda path: True) == "mounted read-only"
    assert write_blocker(tmp_path, read_only=lambda path: None) is None
    assert write_blocker(tmp_path, read_only=lambda path: False) is None


def test_permission_bits_block_next(tmp_path: Path) -> None:
    tmp_path.chmod(0o555)
    try:
        if os.access(tmp_path, os.W_OK):
            pytest.skip("this user can write in a read-only folder (root)")
        assert write_blocker(tmp_path, read_only=lambda path: False) == (
            f"its permission bits do not let user {os.geteuid()} write"
        )
    finally:
        tmp_path.chmod(0o755)
