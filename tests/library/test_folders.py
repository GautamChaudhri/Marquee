from __future__ import annotations

from pathlib import Path

import pytest

from marquee.library.folders import (
    folder_label,
    read_movie_folder,
    split_title_year,
    visible_subfolders,
)

MOVIE_FILE = "Die Hard (1988) - [Bluray-1080p].mkv"


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


@pytest.fixture
def die_hard(tmp_path: Path) -> Path:
    folder = tmp_path / "Die Hard (1988)"
    _touch(folder / MOVIE_FILE)
    _touch(folder / "poster.jpg")
    _touch(folder / "fanart.jpg")
    _touch(folder / "Die Hard (1988) - [Bluray-1080p].png")
    # Hidden entries are never read; a sub-folder of a movie folder is not looked into.
    _touch(folder / ".hidden.jpg")
    _touch(folder / "Featurettes" / "poster.jpg")
    return folder


def test_a_folder_reads_its_title_year_and_poster(die_hard: Path) -> None:
    folder = read_movie_folder(die_hard, "poster.jpg", MOVIE_FILE)

    assert (folder.name, folder.title, folder.year) == ("Die Hard (1988)", "Die Hard", 1988)
    assert folder.poster == die_hard / "poster.jpg"
    assert [i.name for i in folder.images] == [
        "Die Hard (1988) - [Bluray-1080p].png",
        "fanart.jpg",
    ]


def test_an_image_named_after_radarrs_movie_file_is_marked(die_hard: Path) -> None:
    """The movie file's name is Radarr's, not whatever video file the folder holds."""
    _touch(die_hard / "Sample.mkv")
    folder = read_movie_folder(die_hard, "poster.jpg", MOVIE_FILE)
    assert [i.name for i in folder.file_named_images] == ["Die Hard (1988) - [Bluray-1080p].png"]

    other = read_movie_folder(die_hard, "poster.jpg", "Sample.mkv")
    assert not other.has_file_named_image
    assert not read_movie_folder(die_hard, "poster.jpg", None).has_file_named_image


def test_the_poster_is_found_by_the_name_it_is_asked_for(die_hard: Path) -> None:
    named = read_movie_folder(die_hard, "Die Hard (1988) - [Bluray-1080p].png", MOVIE_FILE)
    assert named.poster == die_hard / "Die Hard (1988) - [Bluray-1080p].png"
    assert [i.name for i in named.images] == ["fanart.jpg", "poster.jpg"]

    unnamed = read_movie_folder(die_hard, None, MOVIE_FILE)
    assert unnamed.poster is None and len(unnamed.images) == 3


def test_a_folder_that_is_not_there_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_movie_folder(tmp_path / "absent", "poster.jpg", None)


def test_visible_subfolders_skip_files_and_hidden_entries(tmp_path: Path) -> None:
    (tmp_path / "B (2002)").mkdir()
    (tmp_path / "A (2001)").mkdir()
    (tmp_path / ".marquee").mkdir()
    _touch(tmp_path / "notes.txt")
    assert visible_subfolders(tmp_path) == [tmp_path / "A (2001)", tmp_path / "B (2002)"]
    with pytest.raises(FileNotFoundError):
        visible_subfolders(tmp_path / "absent")


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("/movies/4K/Dune (2021)", "4K/Dune (2021)"),
        ("/movies/Dune (2021)", "movies/Dune (2021)"),
        ("/a/b/c/Collections/Dune (2021)", "Collections/Dune (2021)"),
    ],
)
def test_folder_label_is_the_last_two_parts(path: str, label: str) -> None:
    assert folder_label(path) == label


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Die Hard (1988)", ("Die Hard", 1988)),
        ("2010 (1984)", ("2010", 1984)),
        ("Untitled", ("Untitled", None)),
        ("(1999)", ("(1999)", None)),
        ("Blade Runner 2049 (2017)", ("Blade Runner 2049", 2017)),
    ],
)
def test_split_title_year(name: str, expected: tuple[str, int | None]) -> None:
    assert split_title_year(name) == expected
