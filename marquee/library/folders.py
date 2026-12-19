"""Read-only listing of movie folders.

Radarr says where every movie's folder is; :mod:`marquee.fs.paths` turns that path into the
local one, and that is the folder. Nothing here assumes how deep a folder sits below a root
folder, and nothing reads an id out of a folder or file name. The movie file's name also
comes from Radarr (``movies.file_relative_path``), not from looking for video files.

Entries whose name starts with ``.`` are skipped: the roots hold app state folders that are
not titles. This module only lists directories. It opens no file and writes nothing.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePath

POSTER_NAME = "poster.jpg"
IMAGE_EXTENSIONS = frozenset({".jpeg", ".jpg", ".png", ".webp"})

_TITLE_YEAR = re.compile(r"^(?P<title>.*?)\s*\((?P<year>\d{4})\)$")


@dataclass(frozen=True)
class MovieFolder:
    """One movie's folder, from a listing of its top level."""

    path: Path
    name: str
    title: str
    year: int | None
    poster: Path | None
    """The poster file, under the name the movie's poster is looked for by; ``None`` when absent."""
    images: tuple[Path, ...]
    """Image files in the folder other than the poster."""
    file_named_images: tuple[Path, ...]
    """The subset of ``images`` whose stem equals the movie file's stem."""

    @property
    def has_file_named_image(self) -> bool:
        return bool(self.file_named_images)


def split_title_year(name: str) -> tuple[str, int | None]:
    """``"Die Hard (1988)"`` -> ``("Die Hard", 1988)``; no trailing year -> ``(name, None)``."""
    match = _TITLE_YEAR.match(name.strip())
    if match is None or not match.group("title"):
        return name.strip(), None
    return match.group("title"), int(match.group("year"))


def folder_label(path: PurePath | str) -> str:
    """How a folder is named in reports: its last two parts (``4K/Dune (2021)``)."""
    return "/".join(PurePath(path).parts[-2:])


def _visible_entries(path: Path) -> list[os.DirEntry[str]]:
    with os.scandir(path) as entries:
        return sorted(
            (entry for entry in entries if not entry.name.startswith(".")),
            key=lambda entry: entry.name,
        )


def visible_subfolders(path: Path) -> list[Path]:
    """The visible folders directly in ``path``, by name. Raises ``OSError`` when it cannot be
    listed (``FileNotFoundError`` when it is not there, ``NotADirectoryError`` when it is not
    a folder)."""
    return [Path(entry.path) for entry in _visible_entries(path) if entry.is_dir()]


def read_movie_folder(path: Path, poster_name: str | None, movie_file: str | None) -> MovieFolder:
    """Describe one movie's folder from a listing of its top level.

    ``poster_name`` is the file name the movie's poster goes by (``None`` when it cannot be
    named); ``movie_file`` is the movie file's path relative to the folder, as Radarr reports
    it. Raises ``OSError`` when the folder cannot be listed.
    """
    files = [Path(entry.path) for entry in _visible_entries(path) if entry.is_file()]
    poster = next((f for f in files if poster_name is not None and f.name == poster_name), None)
    images = tuple(f for f in files if f.suffix.lower() in IMAGE_EXTENSIONS and f != poster)
    stem = PurePath(movie_file).stem if movie_file else None
    file_named = tuple(image for image in images if stem is not None and image.stem == stem)
    title, year = split_title_year(path.name)
    return MovieFolder(
        path=path,
        name=path.name,
        title=title,
        year=year,
        poster=poster,
        images=images,
        file_named_images=file_named,
    )
