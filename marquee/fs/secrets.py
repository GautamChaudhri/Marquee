"""The key that encrypts connection secrets stored in the database, and the cipher.

A connection's API key or token is kept in the database encrypted with Fernet (AES in CBC
mode with an HMAC); the key lives in a file of its own under the data directory
(``settings.connections_key_path``), folder mode 700, file mode 600. A database dump alone
therefore holds no usable secret.

The key file is made the first time a secret is stored or read. The API and the worker may
start together, so it is written under a temporary name and hard-linked into place: a link
fails when the name exists, so exactly one process's key wins and every process reads that
one.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from marquee.config import settings

_DIR_MODE = 0o700
_FILE_MODE = 0o600


class SecretUnreadableError(Exception):
    """A stored secret cannot be decrypted: the key file was lost or replaced."""


class KeyFileError(Exception):
    """The key file exists but is not a usable key."""


def _read_key(path: Path) -> bytes:
    key = path.read_bytes().strip()
    try:
        Fernet(key)
    except (ValueError, TypeError) as exc:
        raise KeyFileError(f"{path.name} does not hold a usable key") from exc
    return key


def load_or_create_key(path: Path | None = None) -> bytes:
    """The key in ``path`` (default: the configured key file), made first if it is absent."""
    path = path or settings.connections_key_path
    if path.is_file():
        return _read_key(path)
    path.parent.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
    os.chmod(path.parent, _DIR_MODE)
    temporary = path.parent / f".{path.name}.{secrets.token_hex(8)}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _FILE_MODE)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(Fernet.generate_key())
            handle.flush()
            os.fsync(handle.fileno())
        # Another process's key may have won the race; then this one is thrown away.
        with contextlib.suppress(FileExistsError):
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return _read_key(path)


class SecretCipher:
    """Encrypts and decrypts connection secrets with the key file's key."""

    def __init__(self, key: bytes) -> None:
        self._fernet = Fernet(key)

    @classmethod
    def from_key_file(cls, path: Path | None = None) -> SecretCipher:
        return cls(load_or_create_key(path))

    def encrypt(self, value: str) -> bytes:
        return self._fernet.encrypt(value.encode("utf-8"))

    def decrypt(self, token: bytes) -> str:
        try:
            return self._fernet.decrypt(bytes(token)).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise SecretUnreadableError("the stored secret cannot be decrypted") from exc


def hint_of(value: str) -> str:
    """The last four characters, shown as "ends in …"; nothing for a value that short."""
    return value[-4:] if len(value) > 8 else ""
