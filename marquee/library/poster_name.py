"""The poster's file name: the one place it is checked and built.

The owner names the poster with a pattern (the ``poster_file_name`` setting): text with at
most one token, ``{filename}``, which stands for the movie file's name without its
extension, as Radarr reports it. Marquee adds ``.jpg`` itself, because a deploy writes JPEG
only. ``{filename}`` gives ``Die Hard (1988) [Bluray-1080p].jpg``, ``{filename}-poster``
gives ``Die Hard (1988) [Bluray-1080p]-poster.jpg``, and ``poster`` gives ``poster.jpg``.

The library is usually an SMB share, so the characters Windows refuses in a file name are
refused here too. Every function is pure: nothing here reads a setting or touches a file.
"""

from __future__ import annotations

from pathlib import PurePosixPath

TOKEN = "{filename}"
EXTENSION = ".jpg"
FALLBACK = "poster"
"""The pattern with nothing stored: the name every installation used before the setting."""
NEW_INSTALLATION = TOKEN
"""What a new installation stores (migration ``0016``)."""
MAX_PATTERN = 100
MAX_NAME_BYTES = 255
FORBIDDEN = frozenset('/\\:*?"<>|')
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


class PosterNameError(ValueError):
    """A pattern Marquee refuses, or a name it cannot build for a movie; the message says
    why in words."""


def pattern_problem(pattern: object) -> str | None:
    """Why ``pattern`` is refused, or ``None`` when it is allowed."""
    if not isinstance(pattern, str) or not pattern:
        return "Enter a name."
    if len(pattern) > MAX_PATTERN:
        return f"At most {MAX_PATTERN} characters."
    if found := sorted({c for c in pattern if c in FORBIDDEN}):
        return f"Not allowed in a file name: {' '.join(found)}"
    if any(ord(c) < 32 or ord(c) == 127 for c in pattern):
        return "Control characters are not allowed."
    if pattern.count(TOKEN) > 1:
        return f"{TOKEN} may appear once."
    if "{" in pattern.replace(TOKEN, "") or "}" in pattern.replace(TOKEN, ""):
        return f"Braces are allowed only as {TOKEN}."
    if pattern[0] in ". ":
        return "Must not start with a dot or a space."
    if pattern[-1] in ". ":
        return "Must not end with a dot or a space."
    if pattern.lower().endswith(IMAGE_EXTENSIONS):
        return f"Leave out the extension; {EXTENSION} is added."
    return None


def check_pattern(pattern: object) -> str:
    """``pattern`` when allowed; otherwise :class:`PosterNameError`."""
    if (problem := pattern_problem(pattern)) is not None:
        raise PosterNameError(problem)
    return pattern  # type: ignore[return-value]


def movie_file_stem(movie_file: str | None) -> str | None:
    """The movie file's name without its extension, from Radarr's relative path."""
    if not movie_file:
        return None
    return PurePosixPath(movie_file.replace("\\", "/")).stem or None


def file_name(pattern: str, movie_file: str | None) -> str:
    """The poster's file name for a movie whose file Radarr reports as ``movie_file``.

    Raises :class:`PosterNameError` when the pattern is refused, when it holds the token
    and the movie has no file, or when the name is longer than the filesystem allows.
    """
    check_pattern(pattern)
    if TOKEN in pattern:
        stem = movie_file_stem(movie_file)
        if stem is None:
            raise PosterNameError(f"The movie has no file, so {TOKEN} has nothing to stand for.")
        pattern = pattern.replace(TOKEN, stem)
    name = f"{pattern}{EXTENSION}"
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        raise PosterNameError(f"The poster's name would be longer than {MAX_NAME_BYTES} bytes.")
    return name
