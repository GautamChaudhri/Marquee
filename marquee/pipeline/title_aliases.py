"""A movie's other titles, as TMDB lists them, that count as its title on a poster.

The library knows one title for a movie. A poster may carry a longer one ("2010: The Year We
Make Contact" for "2010"), and the text gate took the rest of it for other text. TMDB lists
such titles, among many that must not count: other languages, other films of a series, credits,
and editions. :func:`judge_titles` says which are kept and why each other one is dropped;
:func:`kept_aliases` gives the text gate the kept ones (``ocr_filter.decide_reading``, behind
OCR_TITLE_ALIASES).

The filters were chosen on the titles of 26 movies and measured on the posters of 128 others,
then settled on the titles of 334 more. The movie keeps what TMDB gave, so a changed filter needs
no new request.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from marquee.pipeline.ocr_filter import (
    _DIGIT_WORDS,
    EDITION_WORDS,
    FORMAT_BLOCKLIST,
    STUDIO_KEYWORDS,
    _folding_letters,
    _normalise,
)

# Countries whose alternative titles are normally English. A title of the movie's own country
# counts as well. Any other one is a translation: they admitted 34 wrong posters of 48.
ENGLISH_COUNTRIES = frozenset({"US", "GB", "CA", "AU", "IE", "NZ"})
# Words that do not tell one film from another, so an alias may lose or add them.
WEAK_WORDS = frozenset({"a", "an", "the", "of", "and", "in", "on", "at", "to", "for", "or", "s"})
# A Canadian title is often French. One added function word of French is enough to tell.
FRENCH_WORDS = frozenset(
    {"le", "la", "les", "l", "du", "des", "de", "d", "et", "un", "une", "au", "aux", "en"}
)
# Generic words of a studio credit, beside the movie's own companies and STUDIO_KEYWORDS.
# Without the studio filter the rule would let studio marks back in: 64 wrong posters of 64.
STUDIO_NOUNS = frozenset(
    {
        "studio",
        "studios",
        "picture",
        "pictures",
        "film",
        "films",
        "production",
        "productions",
        "entertainment",
        "presents",
        "present",
    }
)
_ROMAN = {
    roman: str(number)
    for number, roman in enumerate(
        ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"), 1
    )
}
_NUMBER_WORDS = {word: digit for digit, word in _DIGIT_WORDS.items()}
# Part of an edition's name beside an edition word ("The Final Cut", "25th Anniversary"), a
# plain word anywhere else.
_EDITION_COMPANION = re.compile(r"^(final|s|\d+(st|nd|rd|th))$")
# TMDB's own note on a title, free text ("Director's Cut", "titre français").
_EDITION_TYPE = re.compile(
    r"\b(cut|version|edition|imax|blu-?ray|restoration|release)\b", re.IGNORECASE
)
_FRENCH_TYPE = re.compile(r"fran[cç]ais|french|qu[eé]bec", re.IGNORECASE)
# A name before the title: "Stephen King's Doctor Sleep". No name is longer than this.
_NAME_BEFORE_TITLE = re.compile(r"^(.{1,40}?)(?:['’]s|s['’])\s+(.+)$")
# Fewest letters of a title that may be found run together with other words ("Spider-Man" in
# "Spiderman"). "Us" is inside "Nous".
_RUN_TOGETHER_MIN_LETTERS = 4
# Fewest letters of the word an alias must add. A number or a stray letter alone is too little
# to go by: the gate's loose word match takes a 3D mark for the "3" of "Captain America 3".
_ADDED_WORD_MIN_LETTERS = 3

NO_LATIN_LETTERS = "no_latin_letters"
OTHER_COUNTRY = "country"
SAME_AS_LIBRARY = "same_as_library"
LOSES_TITLE_WORDS = "loses_title_words"
NOT_ENGLISH = "not_english"
ADDS_NOTHING = "adds_nothing"
ONLY_RESPELLS = "only_respells"
ONLY_A_NUMBER = "only_a_number"
NAME = "name"
STUDIO = "studio"
FORMAT = "format"
DIRECTOR = "director"
EDITION = "edition"
DUPLICATE = "duplicate"


@dataclass(frozen=True)
class TitleAlias:
    """A title that counts: as TMDB writes it, and the words the gate compares."""

    title: str
    text: str


@dataclass(frozen=True)
class JudgedTitle:
    """One title TMDB lists, with the filter that dropped it (``None``: it is kept)."""

    title: str
    country: str | None
    text: str = ""
    dropped_by: str | None = None


def _words(text: str) -> list[str]:
    """The words of a text, compared as the gate's folded look compares them."""
    with _folding_letters():
        return _normalise(text).split()


def _canonical(word: str) -> str:
    """One spelling for a number ("iii", "three", "3") and a volume mark, and W for VV."""
    word = _NUMBER_WORDS.get(word, _ROMAN.get(word, word))
    return "volume" if word == "vol" else word.replace("vv", "w")


def _accents(text: str) -> set[str]:
    """The letters of a text that carry a mark."""
    return {ch for ch in text.lower() if ch.isalpha() and len(unicodedata.normalize("NFD", ch)) > 1}


def _keeps_title(title: str, other: str) -> bool:
    """Whether ``other`` holds every distinguishing word of the library title, or all its
    letters in a row with the spaces left out, wherever they fall: "Spiderman" for
    "Spider-Man", and also "The Heathen" for "Heat". "28 Days Later 2" is no title of
    "28 Weeks Later"."""
    words, theirs = _words(title), _words(other)
    needed = {_canonical(word) for word in words if word not in WEAK_WORDS} or {
        _canonical(word) for word in words
    }
    if not needed:
        return False
    whole = "".join(words)
    return needed <= {_canonical(word) for word in theirs} or (
        len(whole) >= _RUN_TOGETHER_MIN_LETTERS and whole in "".join(theirs)
    )


def _judge_words(
    raw: str,
    country: str | None,
    kind: str,
    title: str,
    director: str | None,
    studios: Sequence[str],
) -> JudgedTitle:
    """Take out the words that may never count, then look at what the title still adds."""
    own = set(_words(title))
    removed: list[str] = []
    rest = raw
    named = _NAME_BEFORE_TITLE.match(raw)
    if named and _keeps_title(title, named[2]) and not own & set(_words(named[1])):
        removed.append(NAME)
        rest = named[2]
    words = _words(rest)
    studio_words = {word for studio in studios for word in _words(studio)}
    studio_words = (studio_words | STUDIO_KEYWORDS | STUDIO_NOUNS) - WEAK_WORDS
    director_words = set(_words(director or "")) - WEAK_WORDS
    names_edition = any(word in EDITION_WORDS and word not in own for word in words)
    kept: list[str] = []
    after_removed = False
    for word in words:
        why = None
        if word not in own:
            if word in studio_words:
                why = STUDIO
            elif word in FORMAT_BLOCKLIST:
                why = FORMAT
            elif word in director_words:
                why = DIRECTOR
            elif word in EDITION_WORDS or (names_edition and _EDITION_COMPANION.match(word)):
                why = EDITION
            elif word == "s" and after_removed:
                why = STUDIO  # what is left of "Marvel's"
        after_removed = why is not None
        if why is None:
            kept.append(word)
        else:
            removed.append(why)

    added = {word for word in kept if word not in own}
    new = {word for word in added if word not in WEAK_WORDS}
    own_canonical = {_canonical(word) for word in own}
    dropped_by = None
    if added & FRENCH_WORDS:
        dropped_by = NOT_ENGLISH
    elif not new:
        dropped_by = removed[0] if removed else ADDS_NOTHING
    elif all(_canonical(word) in own_canonical for word in new):
        dropped_by = removed[0] if removed else ONLY_RESPELLS
    elif EDITION in removed or FORMAT in removed or _EDITION_TYPE.search(kind):
        # The whole title goes: "The Reborn Cut" without its "cut" would leave "reborn".
        dropped_by = EDITION
    elif country in ENGLISH_COUNTRIES and (
        _FRENCH_TYPE.search(kind) or _accents(raw) - _accents(title)
    ):
        dropped_by = NOT_ENGLISH
    elif not any(
        len(word) >= _ADDED_WORD_MIN_LETTERS and not _canonical(word).isdigit() for word in new
    ):
        dropped_by = removed[0] if removed else ONLY_A_NUMBER
    return JudgedTitle(raw, country, " ".join(kept), dropped_by)


def judge_titles(
    tmdb_titles: Mapping[str, Any] | None,
    title: str,
    *,
    director: str | None = None,
    studios: Sequence[str] | None = None,
) -> list[JudgedTitle]:
    """Every title TMDB lists for a movie whose library title is ``title``, kept or dropped,
    in TMDB's order with the original title first. ``tmdb_titles`` is what the movie keeps
    (``integrations.tmdb.client.MovieDetails.titles``)."""
    if not tmdb_titles:
        return []
    allowed = ENGLISH_COUNTRIES | set(tmdb_titles.get("origin_country") or ())
    listed: list[tuple[str, str | None, str]] = [
        (tmdb_titles.get("original_title") or "", None, "")
    ]
    listed += [
        (entry["title"], entry.get("iso_3166_1"), entry.get("type") or "")
        for entry in tmdb_titles.get("alternative_titles") or ()
    ]
    judged: list[JudgedTitle] = []
    seen: set[str] = set()
    library = _words(title)
    for place, (raw, country, kind) in enumerate(listed):
        words = _words(raw)
        if not words:
            found = JudgedTitle(raw, country, dropped_by=NO_LATIN_LETTERS)
        elif place > 0 and country not in allowed:
            found = JudgedTitle(raw, country, dropped_by=OTHER_COUNTRY)
        elif words == library:
            found = JudgedTitle(raw, country, dropped_by=SAME_AS_LIBRARY)
        elif not _keeps_title(title, raw):
            found = JudgedTitle(raw, country, dropped_by=LOSES_TITLE_WORDS)
        else:
            found = _judge_words(raw, country, kind, title, director, studios or ())
            if found.dropped_by is None:
                # Only a kept title makes a later one a duplicate, whatever TMDB's order.
                if found.text in seen:
                    found = JudgedTitle(raw, country, found.text, DUPLICATE)
                seen.add(found.text)
        judged.append(found)
    return judged


def kept_aliases(
    tmdb_titles: Mapping[str, Any] | None,
    title: str,
    *,
    director: str | None = None,
    studios: Sequence[str] | None = None,
) -> tuple[TitleAlias, ...]:
    """The titles that count beside the library's own."""
    return tuple(
        TitleAlias(judged.title, judged.text)
        for judged in judge_titles(tmdb_titles, title, director=director, studios=studios)
        if judged.dropped_by is None
    )
