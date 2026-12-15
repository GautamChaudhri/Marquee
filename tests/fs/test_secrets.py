"""The key file and the cipher for stored connection secrets."""

from __future__ import annotations

import stat
import threading
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from marquee.fs import secrets
from marquee.fs.secrets import KeyFileError, SecretCipher, SecretUnreadableError, hint_of


def test_a_secret_round_trips_and_is_not_stored_plain(tmp_path: Path) -> None:
    cipher = SecretCipher.from_key_file(tmp_path / "secrets" / "connections.key")
    token = cipher.encrypt("a-radarr-key-4f2a")
    assert b"a-radarr-key-4f2a" not in token
    assert cipher.decrypt(token) == "a-radarr-key-4f2a"


def test_the_key_file_is_made_once_with_private_modes(tmp_path: Path) -> None:
    path = tmp_path / "secrets" / "connections.key"
    first = secrets.load_or_create_key(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert secrets.load_or_create_key(path) == first
    # Nothing is left behind from the write.
    assert [p.name for p in path.parent.iterdir()] == ["connections.key"]


def test_a_key_that_exists_already_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two processes starting together: the one whose link lands first wins, and the other
    reads that key instead of writing its own."""
    path = tmp_path / "secrets" / "connections.key"
    path.parent.mkdir(mode=0o700)
    winner = Fernet.generate_key()
    real_link = secrets.os.link

    def link_after_another_process(source: str, target: Path) -> None:
        target.write_bytes(winner)  # the other process got there first
        real_link(source, target)

    monkeypatch.setattr(secrets.os, "link", link_after_another_process)
    assert secrets.load_or_create_key(path) == winner
    assert [p.name for p in path.parent.iterdir()] == ["connections.key"]


def test_many_processes_starting_together_share_one_key(tmp_path: Path) -> None:
    path = tmp_path / "secrets" / "connections.key"
    keys: list[bytes] = []
    start = threading.Barrier(8)

    def make() -> None:
        start.wait()
        keys.append(secrets.load_or_create_key(path))

    threads = [threading.Thread(target=make) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(keys)) == 1 and keys[0] == path.read_bytes()


def test_a_secret_under_another_key_is_unreadable(tmp_path: Path) -> None:
    token = SecretCipher.from_key_file(tmp_path / "a.key").encrypt("value")
    with pytest.raises(SecretUnreadableError):
        SecretCipher.from_key_file(tmp_path / "b.key").decrypt(token)


def test_a_damaged_key_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "connections.key"
    path.write_bytes(b"not a key")
    with pytest.raises(KeyFileError):
        secrets.load_or_create_key(path)


def test_the_hint_is_the_last_four_of_a_long_value() -> None:
    assert hint_of("0123456789abcdef4f2a") == "4f2a"
    assert hint_of("short") == ""


def test_the_key_file_lives_under_the_data_directory() -> None:
    from marquee.config import settings

    assert settings.connections_key_path == settings.DATA_DIR / "secrets" / "connections.key"
