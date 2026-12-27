"""Which of the titles TMDB lists count as a movie's title on a poster: every filter, both ways."""

from __future__ import annotations

import pytest

from marquee.pipeline import title_aliases
from marquee.pipeline.title_aliases import TitleAlias, judge_titles, kept_aliases


def _titles(*listed: tuple[str, ...], original: str | None = None, origin: tuple = ("US",)) -> dict:
    """What the movie keeps: each title given as (title, country[, TMDB's type])."""
    return {
        "original_title": original,
        "origin_country": list(origin),
        "alternative_titles": [
            {"title": title, "iso_3166_1": country, "type": kind[0] if kind else ""}
            for title, country, *kind in listed
        ],
    }


def _judged(title: str, *listed: tuple[str, ...], **movie: object) -> list[str | None]:
    """The filter that dropped each listed title, ``None`` for a kept one."""
    keep = {key: movie.pop(key) for key in ("original", "origin") if key in movie}
    found = judge_titles(_titles(*listed, **keep), title, **movie)  # type: ignore[arg-type]
    return [judged.dropped_by for judged in found[1:]]


def test_a_subtitle_the_library_lacks_is_kept_as_tmdb_writes_it() -> None:
    titles = _titles(("2010: The Year We Make Contact", "US"), original="2010")
    assert kept_aliases(titles, "2010") == (
        TitleAlias("2010: The Year We Make Contact", "2010 the year we make contact"),
    )


@pytest.mark.parametrize("titles", [None, {}, _titles()])
def test_a_movie_without_other_titles_has_none(titles: dict | None) -> None:
    assert kept_aliases(titles, "Dune") == ()


def test_a_title_needs_latin_letters_and_is_not_the_librarys_own() -> None:
    dropped = _judged("Dune", ("沙丘", "US"), ("DUNE!", "US"), ("Dune: Part One", "US"))
    assert dropped == [title_aliases.NO_LATIN_LETTERS, title_aliases.SAME_AS_LIBRARY, None]


def test_a_title_comes_from_an_english_country_or_the_movies_own() -> None:
    listed = [("Ne Zha the Demon Child", code) for code in ("GB", "CA", "AU", "IE", "NZ", "CN")]
    for title, country in listed:
        assert _judged("Ne Zha", (title, country), origin=("CN",)) == [None], country
    assert _judged("Ne Zha", ("Ne Zha the Demon Child", "DE"), origin=("CN",)) == [
        title_aliases.OTHER_COUNTRY
    ]
    # TMDB gives the original title no country, and it needs none.
    found = judge_titles(_titles(original="Ne Zha the Demon Child", origin=("DE",)), "Ne Zha")
    assert found[0].dropped_by is None


@pytest.mark.parametrize(
    ("library", "other", "keeps"),
    [
        ("28 Weeks Later", "28 Days Later 2 The Sequel", False),
        ("Alien Resurrection", "Alien 4 Rebirth", False),
        ("The Witch", "The VVitch: A New-England Folktale", True),
        ("The Godfather Part III", "Godfather Part Three: The Coda", True),
        ("Alien³", "Alien 3: The Prison", True),
        ("Spider-Man", "Spiderman Begins", True),
        ("Us", "Nous Sommes", False),
        ("Amélie", "Amelie from Montmartre", True),
    ],
)
def test_a_title_keeps_every_distinguishing_word(library: str, other: str, keeps: bool) -> None:
    (dropped,) = _judged(library, (other, "US"))
    assert (dropped != title_aliases.LOSES_TITLE_WORDS) is keeps


def test_a_name_before_the_title_is_a_credit() -> None:
    assert _judged("Doctor Sleep", ("Stephen King's Doctor Sleep", "US")) == [title_aliases.NAME]
    titles = _titles(("Stephen King's Doctor Sleep: The Shining Returns", "US"))
    (alias,) = kept_aliases(titles, "Doctor Sleep")
    assert alias.text == "doctor sleep the shining returns"
    # A name the library title holds is part of it.
    own = ("Guy Ritchie's The Covenant of War", "US")
    (alias,) = kept_aliases(_titles(own), "Guy Ritchie's The Covenant")
    assert alias.text == "guy ritchie s the covenant of war"


def test_studio_words_and_the_directors_never_count() -> None:
    movie = {"studios": ["Marvel Studios", "Proximity Media"], "director": "Ryan Coogler"}
    for title, why in (
        ("Marvel Studios' Black Panther", title_aliases.NAME),
        ("Black Panther Proximity", title_aliases.STUDIO),
        ("Disney Black Panther", title_aliases.STUDIO),
        ("Black Panther: The Film", title_aliases.STUDIO),
        ("Black Panther Ryan Coogler", title_aliases.DIRECTOR),
    ):
        assert _judged("Black Panther", (title, "US"), **movie) == [why], title
    kept = kept_aliases(
        _titles(("Marvel's Black Panther: King of Wakanda", "US")), "Black Panther", **movie
    )
    assert [alias.text for alias in kept] == ["black panther king of wakanda"]
    # Another movie's companies and director mean nothing here.
    assert _judged("Black Panther", ("Black Panther Proximity", "US")) == [None]


@pytest.mark.parametrize(
    "listed",
    [
        ("Frankenstein: The Reborn Cut", "US"),
        ("Frankenstein: An IMAX Experience", "US"),
        ("Frankenstein Dolby Nights", "US"),
        ("Frankenstein Reborn", "US", "Director's Cut"),
        ("Frankenstein Reborn", "US", "restoration title"),
    ],
)
def test_an_edition_or_format_word_drops_the_whole_title(listed: tuple[str, ...]) -> None:
    assert _judged("Frankenstein", listed) == [title_aliases.EDITION]
    assert _judged("Frankenstein", ("Frankenstein Reborn", "US", "working title")) == [None]


def test_a_word_of_the_library_title_is_no_edition_word() -> None:
    assert _judged("The Final Cut", ("The Final Cut of Memories", "US")) == [None]


@pytest.mark.parametrize(
    "listed",
    [
        ("2010 l'année du premier contact", "CA"),
        ("2010 Première Odyssée", "CA"),
        ("2010 Rencontre", "CA", "titre français"),
        ("2010 Rencontre", "CA", "Québec title"),
    ],
)
def test_a_french_title_is_dropped(listed: tuple[str, ...]) -> None:
    assert _judged("2010", listed) == [title_aliases.NOT_ENGLISH]
    assert _judged("2010", ("2010 Rencontre", "CA")) == [None]


def test_accents_the_library_title_has_do_not_count_against_another() -> None:
    assert _judged("Amélie", ("Amélie Forever", "US")) == [None]


@pytest.mark.parametrize(
    ("library", "other", "why"),
    [
        ("Incredibles 2", "The Incredibles 2", title_aliases.ADDS_NOTHING),
        ("Incredibles 2", "Incredibles II", title_aliases.ONLY_RESPELLS),
        ("Guardians Vol 2", "Guardians Volume Two", title_aliases.ONLY_RESPELLS),
        ("Captain America: Civil War", "Captain America 3: Civil War", title_aliases.ONLY_A_NUMBER),
        ("Pearl", "Pearl: An X", title_aliases.ONLY_A_NUMBER),
        ("Pearl", "Pearl: An X Origin", None),
    ],
)
def test_what_a_title_adds_is_a_new_word(library: str, other: str, why: str | None) -> None:
    assert _judged(library, (other, "US")) == [why]


def test_a_title_listed_twice_is_kept_once() -> None:
    listed = [("Dune: Part One", "US"), ("Dune - Part One", "GB")]
    assert _judged("Dune", *listed) == [None, title_aliases.DUPLICATE]


@pytest.mark.parametrize(
    ("library", "dropped", "plain", "why"),
    [
        (
            "Frankenstein",
            ("Frankenstein Reborn", "US", "Director's Cut"),
            ("Frankenstein: Reborn", "GB"),
            title_aliases.EDITION,
        ),
        (
            "2010",
            ("2010 Contact", "CA", "titre français"),
            ("2010: Contact", "US"),
            title_aliases.NOT_ENGLISH,
        ),
    ],
)
def test_a_dropped_title_makes_no_other_one_a_duplicate(
    library: str, dropped: tuple[str, ...], plain: tuple[str, ...], why: str
) -> None:
    """The answer does not hang on TMDB's order."""
    assert _judged(library, dropped, plain) == [why, None]
    assert _judged(library, plain, dropped) == [None, why]
