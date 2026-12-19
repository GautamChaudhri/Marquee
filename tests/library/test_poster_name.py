from __future__ import annotations

import ast
from pathlib import Path

import pytest

from marquee.library import poster_name
from marquee.library.poster_name import PosterNameError, file_name, pattern_problem

MOVIE_FILE = "Die Hard (1988) [Bluray-1080p].mkv"
PACKAGE = Path(poster_name.__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("pattern", "name"),
    [
        ("{filename}", "Die Hard (1988) [Bluray-1080p].jpg"),
        ("{filename}-poster", "Die Hard (1988) [Bluray-1080p]-poster.jpg"),
        ("poster", "poster.jpg"),
        ("cover {filename}", "cover Die Hard (1988) [Bluray-1080p].jpg"),
        ("folder", "folder.jpg"),
    ],
)
def test_a_pattern_and_the_movie_file_give_the_name(pattern: str, name: str) -> None:
    assert pattern_problem(pattern) is None
    assert file_name(pattern, MOVIE_FILE) == name


def test_the_movie_files_name_is_its_last_part_without_the_extension() -> None:
    assert file_name("{filename}", "Extras/Die Hard.2160p.mkv") == "Die Hard.2160p.jpg"
    assert file_name("{filename}", "Die Hard.m2ts") == "Die Hard.jpg"


@pytest.mark.parametrize(
    ("pattern", "says"),
    [
        ("", "Enter a name."),
        ("x" * 101, "At most 100 characters."),
        ("a/b", "Not allowed in a file name: /"),
        ("a\\b", "Not allowed in a file name: \\"),
        ("a:b", "Not allowed in a file name: :"),
        ("a*b", "Not allowed in a file name: *"),
        ("a?b", "Not allowed in a file name: ?"),
        ('a"b', 'Not allowed in a file name: "'),
        ("a<b>", "Not allowed in a file name: < >"),
        ("a|b", "Not allowed in a file name: |"),
        ("a\tb", "Control characters are not allowed."),
        ("a\x7fb", "Control characters are not allowed."),
        ("{filename}{filename}", "{filename} may appear once."),
        ("{title}", "Braces are allowed only as {filename}."),
        ("{filename}}", "Braces are allowed only as {filename}."),
        ("{file", "Braces are allowed only as {filename}."),
        (".poster", "Must not start with a dot or a space."),
        (" poster", "Must not start with a dot or a space."),
        ("poster.", "Must not end with a dot or a space."),
        ("poster ", "Must not end with a dot or a space."),
        ("poster.jpg", "Leave out the extension; .jpg is added."),
        ("{filename}.JPEG", "Leave out the extension; .jpg is added."),
        ("cover.png", "Leave out the extension; .jpg is added."),
        ("cover.webp", "Leave out the extension; .jpg is added."),
    ],
)
def test_a_refused_pattern_says_why(pattern: str, says: str) -> None:
    assert pattern_problem(pattern) == says
    with pytest.raises(PosterNameError, match="."):
        file_name(pattern, MOVIE_FILE)


def test_at_most_100_characters_is_allowed() -> None:
    assert pattern_problem("x" * 100) is None
    assert pattern_problem(None) == "Enter a name."


def test_the_token_needs_a_movie_file() -> None:
    with pytest.raises(PosterNameError, match="no file"):
        file_name("{filename}", None)
    assert file_name("poster", None) == "poster.jpg"


def test_a_name_longer_than_the_filesystem_allows_is_refused() -> None:
    long_file = "é" * 126 + ".mkv"  # 252 bytes of stem, 256 with .jpg
    with pytest.raises(PosterNameError, match="255 bytes"):
        file_name("{filename}", long_file)
    assert file_name("{filename}", "é" * 125 + ".mkv") == "é" * 125 + ".jpg"


def test_no_other_module_builds_the_posters_name() -> None:
    """The name is built only here: no other module holds the old fixed name, the token, or
    the extension as code (docstrings may mention them)."""
    allowed = {PACKAGE / "library" / "poster_name.py"}
    found: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path in allowed or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text())
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and ("poster.jpg" in node.value or poster_name.TOKEN in node.value)
            ):
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno}")
            if isinstance(node, ast.Name | ast.Attribute) and (
                getattr(node, "id", None) == "POSTER_NAME"
                or getattr(node, "attr", None) == "POSTER_NAME"
            ):
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno} POSTER_NAME")
    assert found == []
