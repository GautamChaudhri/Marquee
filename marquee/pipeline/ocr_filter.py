"""Three-pass PaddleOCR text gate with title and residual box emission."""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import multiprocessing
import os
import queue
import re
import signal
import sys
import time
import unicodedata
import warnings
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import numpy as np
from PIL import Image

from marquee.config.pipeline import OCR_DOCUMENT_PREPROCESSOR, pipeline_settings

if TYPE_CHECKING:
    from marquee.pipeline.text_profiles import TextProfile
    from marquee.pipeline.title_aliases import TitleAlias
from marquee.logging import PlainMessageError, setup_logging, with_detail
from marquee.ml.hardware import active_backend, effective_ocr_omp_threads, effective_ocr_workers
from marquee.ml.native_log import importing_paddle
from marquee.pipeline.types import BoundingBox, OCRCandidateResult, OCRTextBox


@dataclass
class OcrPool:
    """Handle to a running pool of PaddleOCR worker processes.

    Created by ``PosterTextFilter.start_ocr_pool()`` — workers are already
    loaded and ready to accept tasks.  Feed them once with ``run_ocr_tasks()``
    (which consumes the workers) and release the queues with ``stop_ocr_pool()``.
    """

    workers: list[Any]
    task_queue: Any
    result_queue: Any

    @property
    def worker_count(self) -> int:
        return len(self.workers)


class TextReaderError(PlainMessageError, RuntimeError):
    """The text reader could not start, or stopped; the message says which."""


NOT_STARTED = "The text reader could not start"
STOPPED = "The text reader stopped unexpectedly"
NOT_STOPPED = "The text reader did not stop correctly"


class OcrPoolTeardownError(PlainMessageError, RuntimeError):
    """OCR workers or queues could not be certified as fully released."""


type _OcrTask = (
    tuple[Path, set[str], set[str]]
    | tuple[Path, str, set[str], set[str]]
    | tuple[Path, str, set[str], set[str], dict[str, object] | None]
)


logger = logging.getLogger(__name__)

FORMAT_BLOCKLIST: frozenset[str] = frozenset(
    {
        "4k",
        "uhd",
        "hdr",
        "bluray",
        "blu",
        "ray",
        "dolby",
        "atmos",
        "imax",
        "dts",
        "hevc",
        "remux",
        "1080p",
        "2160p",
        "720p",
        "ultra",
        "cinerama",
        "panavision",
        "metrocolor",
    }
)
STUDIO_KEYWORDS: frozenset[str] = frozenset(
    {
        "paramount",
        "warner",
        "bros",
        "disney",
        "universal",
        "sony",
        "columbia",
        "lionsgate",
        "mgm",
        "netflix",
        "a24",
        "focus",
        "features",
        "dreamworks",
        "pixar",
        "searchlight",
        "miramax",
        "orion",
        "touchstone",
        "blumhouse",
        "legendary",
    }
)
# Studio marks too short for the word rule, which needs four letters
# (OCR_SHORT_STUDIO_MARKS). Whole words only, and only when read this surely: a two or
# three letter piece of a misread title is mostly read under it.
SHORT_STUDIO_MARKS: frozenset[str] = frozenset({"a24", "mgm", "fox", "hbo", "wb"})
_SHORT_MARK_MIN_CONFIDENCE = 0.80
# Words of an edition's name, never part of a movie's title unless its library title has them
# (OCR_TITLE_ALIASES).
EDITION_WORDS: frozenset[str] = frozenset(
    {
        "edition",
        "editions",
        "special",
        "extended",
        "cut",
        "remastered",
        "remaster",
        "restored",
        "restoration",
        "anniversary",
        "collector",
        "collectors",
        "unrated",
        "uncut",
        "theatrical",
        "redux",
        "version",
        "deluxe",
        "ultimate",
        "limited",
        "director",
        "directors",
        "3d",
        "2d",
        "4dx",
        "70mm",
        "35mm",
        "imax",
        "bluray",
        "dvd",
        "vhs",
        "steelbook",
    }
)
TOP_STRIP_FRACTION = 0.18
_DIGIT_WORDS = {
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
}

_worker_ocr = None
_worker_device: str | None = None
"""In a text-reader process: the device its spawner's backend named (``None``: this
process's own backend's)."""
_worker_title_text = ""
_worker_title_tokens: set[str] = set()
_worker_director_tokens: set[str] = set()
_WORKER_READY = "ready"
_WORKER_RESULT = "result"
_WORKER_INIT_ERROR = "init_error"
_WORKER_POLL_SECONDS = 0.5
_WORKER_SHUTDOWN_SECONDS = 15.0
_active_worker_pids: dict[int, str] = {}


@dataclass(frozen=True)
class _DetectedBox:
    text: str
    confidence: float
    bbox: BoundingBox
    # False when the polygon came back in a rotated frame (vertical-textline
    # reads, e.g. stacked title letters). The TEXT is real — vertical titles
    # like Interstellar's teaser are only readable through this pathway — but
    # the coordinates are unusable for geometry decisions.
    geometry_valid: bool = True


@dataclass(frozen=True)
class _SemanticEvidence:
    """Why an OCR box belongs to an allowed season semantic span."""

    category: str
    source: str
    span_text: str


@dataclass(frozen=True)
class _CustomTextDecision:
    accepted: bool
    allowed_boxes: tuple[OCRTextBox, ...]
    denied_boxes: tuple[OCRTextBox, ...]
    categories: dict[tuple[str, BoundingBox], str]
    allowed_area_fraction: float
    denied_area_fraction: float


# Letters read as a to z (OCR_FOLD_RESCUE). The reader answers full-width letters for some
# thin, widely spaced capitals ("ＡＢＩＧＡＩＬ" at 0.99), and _normalise drops every character
# outside a-z0-9, so a title it read well is "no text". NFKD turns full-width letters,
# ligatures, and accented letters into plain ones; these are the look-alikes it leaves.
_LOOK_ALIKE_LETTERS = str.maketrans(
    {
        # Greek
        "Λ": "a",
        "λ": "a",
        "Α": "a",
        "Ε": "e",
        "Ν": "n",
        "Μ": "m",
        "Ο": "o",
        # Cyrillic
        "А": "a",
        "Е": "e",
        "О": "o",
        # Latin letters with no decomposition
        "ı": "i",
        "ß": "ss",
        "ø": "o",
        "Ø": "o",
        "æ": "ae",
        "Æ": "ae",
        "đ": "d",
        "ł": "l",
        "Ł": "l",
        # A raised digit is a word of its own ("Alien³" is "alien 3", not "alien3").
        "¹": " 1",
        "²": " 2",
        "³": " 3",
    }
)
# Fewest letters a title recognised only through folding may hold. A 2 on a street sign, read
# as "②", made a textless Zootopia 2 poster a titled one.
_FOLD_MIN_TITLE_LETTERS = 3

_letters_folded: ContextVar[bool] = ContextVar("letters_folded", default=False)
"""Whether :func:`_normalise` folds letters. Per context, so a re-sort in one thread of the
API never changes how another thread reads."""


@contextmanager
def _folding_letters() -> Iterator[None]:
    """Fold letters in every comparison the block makes."""
    token = _letters_folded.set(True)
    try:
        yield
    finally:
        _letters_folded.reset(token)


def _fold_letters(text: str) -> str:
    """``text`` with full-width, accented, and look-alike letters as plain ones."""
    if text.isascii():
        return text
    decomposed = unicodedata.normalize("NFKD", text.translate(_LOOK_ALIKE_LETTERS))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalise(text: str) -> str:
    if _letters_folded.get():
        text = _fold_letters(text)
    text = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return " ".join(text.split())


@dataclass(frozen=True)
class _TitleEvidence:
    source: str
    group_text: str
    is_fragment: bool


def _compact_text(text: str) -> str:
    return _normalise(text).replace(" ", "")


def _bbox_bounds(bbox: BoundingBox) -> tuple[float, float, float, float]:
    xs = [p[0] for p in bbox]
    ys = [p[1] for p in bbox]
    return min(xs), min(ys), max(xs), max(ys)


def _bbox_width(bbox: BoundingBox) -> float:
    left, _, right, _ = _bbox_bounds(bbox)
    return right - left


def _bbox_height(bbox: BoundingBox) -> float:
    _, top, _, bottom = _bbox_bounds(bbox)
    return bottom - top


def _bbox_union(boxes: list[_DetectedBox]) -> BoundingBox:
    left = min(min(p[0] for p in box.bbox) for box in boxes)
    top = min(min(p[1] for p in box.bbox) for box in boxes)
    right = max(max(p[0] for p in box.bbox) for box in boxes)
    bottom = max(max(p[1] for p in box.bbox) for box in boxes)
    return ((left, top), (right, top), (right, bottom), (left, bottom))


def _box_center(box: _DetectedBox) -> tuple[float, float]:
    return sum(p[0] for p in box.bbox) / 4, sum(p[1] for p in box.bbox) / 4


def _reading_order(box: _DetectedBox) -> tuple[float, float]:
    x_center, y_center = _box_center(box)
    return y_center, x_center


def _is_ordered_subsequence(needle: str, haystack: str) -> bool:
    if not needle:
        return False
    position = 0
    for char in needle:
        position = haystack.find(char, position)
        if position < 0:
            return False
        position += 1
    return True


def _compact_matches_title(
    compact: str,
    *,
    title_compact: str,
    title_token_compacts: set[str],
    allow_letter_cluster: bool = False,
) -> bool:
    if len(compact) < 2 or (not title_compact and not title_token_compacts):
        return False
    if compact == title_compact or compact in title_token_compacts:
        return True
    if len(compact) >= 3 and title_compact and compact in title_compact:
        return True

    fuzzy_cutoff = max(0.72, pipeline_settings.OCR_FUZZY_CUTOFF)
    for token in title_token_compacts:
        if len(token) < 3:
            continue
        if len(compact) >= 3 and len(compact) <= len(token) and compact in token:
            return True
        if (
            len(compact) >= 3
            and 0.40 <= len(compact) / len(token) <= 1.10
            and difflib.SequenceMatcher(None, compact, token).ratio() >= fuzzy_cutoff
        ):
            return True
        if (
            len(compact) >= 4
            and len(compact) / len(token) >= 0.55
            and len(compact) <= len(token)
            and _is_ordered_subsequence(compact, token)
        ):
            return True

    if title_compact and len(compact) >= 4:
        if (
            0.35 <= len(compact) / len(title_compact) <= 1.15
            and difflib.SequenceMatcher(None, compact, title_compact).ratio() >= fuzzy_cutoff
        ):
            return True
        if len(compact) / len(title_compact) >= 0.35 and _is_ordered_subsequence(
            compact, title_compact
        ):
            return True

    if allow_letter_cluster:
        haystacks = {title_compact, *title_token_compacts}
        for haystack in haystacks:
            if len(compact) < 3 or len(haystack) < 3:
                continue
            if len(compact) / len(haystack) < 0.50:
                continue
            if len(compact) > len(haystack) + 1:
                continue
            if _is_ordered_subsequence(compact, haystack):
                return True
            if len(compact) / len(haystack) >= 0.75 and difflib.SequenceMatcher(
                None, compact, haystack
            ).ratio() >= max(0.80, fuzzy_cutoff):
                return True
    return False


def _same_line_groups(boxes: list[_DetectedBox], image_height: int) -> list[list[_DetectedBox]]:
    groups: list[list[_DetectedBox]] = []
    for box in sorted((b for b in boxes if b.geometry_valid), key=_reading_order):
        _, y_center = _box_center(box)
        height = max(1.0, _bbox_height(box.bbox))
        for group in groups:
            centers = [_box_center(existing)[1] for existing in group]
            heights = [max(1.0, _bbox_height(existing.bbox)) for existing in group]
            group_center = sum(centers) / len(centers)
            threshold = max(image_height * 0.018, max([height, *heights]) * 0.70)
            if abs(y_center - group_center) <= threshold:
                group.append(box)
                break
        else:
            groups.append([box])
    return groups


# Spaced/stylized title bands. PaddleOCR splits a widely letter-spaced title
# ("A L I E N", big red "R U N") into one box per glyph. Those per-letter boxes
# rarely re-assemble through text matching, and left as residuals each large
# glyph trips the geometry-significance rule (big_area) — so a single stray
# title letter rejects the poster, or no title forms at all. _letter_band_evidence
# folds a wide, tall row (or a stacked pair of rows) of short high-confidence
# boxes into the title when their letters cover a title token. Coverage is
# order-independent, so it tolerates the scrambled reading order and misreads
# ("3"/"7"/"P") that defeat the sequence matchers above.
_BAND_MIN_BOXES = 3
_BAND_MIN_WIDTH_FRACTION = 0.18
_BAND_MIN_GLYPH_HEIGHT_FRACTION = 0.035
_BAND_MAX_MEMBER_CHARS = 4
_BAND_LETTER_COVERAGE = 0.55
_BAND_LETTER_PRECISION = 0.55
# High-precision rescue: when nearly every large glyph in the band belongs to the
# title (taglines mix in off-title letters and miss this bar), a band that only
# covers part of a heavily-misread title is still unmistakably the title.
_BAND_HIGH_PRECISION = 0.80
_BAND_HIGH_PRECISION_COVERAGE = 0.40
_BAND_MERGE_GAP_RATIO = 1.2
_TOP_BILLING_MIN_BOXES = 3
_TOP_BILLING_MIN_WIDTH_FRACTION = 0.28
_TOP_BILLING_MAX_HEIGHT_FRACTION = 0.055
_TOP_BILLING_MAX_HEIGHT_RATIO = 1.8

# Title pieces (OCR_TITLE_PIECE_RULE). A stylised title is often read in pieces, and a
# piece the matchers above cannot place ("RAHAWN" beside "TOMA" for TOMAHAWK, "Hake Hp"
# for "Wake Up") is left over and rejects the poster as other text. A leftover box is a
# piece of the title when it sits with a box that has title evidence (on its line, or
# stacked against it), its glyphs are about as tall as that box's, most of its letters
# are letters of the title, and it is no longer than the title. Height and letters work
# together: a studio mark beside a title shares many of its letters ("DREAMWORKS" over
# HOW TO TRAIN YOUR DRAGON, 6 of 10) but not three quarters of them, and a credit line
# is set much smaller.
# Tuned on the tuning half of session E5's labelled set (312 posters from the first
# blind evaluation's masked runs, labelled by eye) and reported on the held-out half.
# Of that half's posters rejected as text_heavy, these bounds pass 3 title-only posters
# and none with other text; the start values (0.6 to 1.6, half the letters, no length
# bound) passed 1 and 4 with other text.
_PIECE_MIN_HEIGHT_RATIO = 0.4
_PIECE_MAX_HEIGHT_RATIO = 1.6
# Largest gap to the title box, in that box's glyph heights: beside it on its line, or
# above or below it while overlapping it horizontally. 0.5 to 1.5 decided the same.
_PIECE_MAX_GAP_RATIO = 1.0
# Share of the box's letters (with repeats) that are letters of the title.
_PIECE_MIN_LETTER_PRECISION = 0.75
_PIECE_MIN_LETTERS = 2
# Most letters a piece may hold, as a share of the title's letters: a piece of the
# title is not longer than the title ("IN THEATRES, ON DIGITAL" under a subtitle).
_PIECE_MAX_TITLE_SHARE = 1.0
# Least height of a piece, as a share of the poster's tallest box with title evidence: a
# small subtitle line must not take in text set at its own size beside it (a tagline by
# THE LAST AIRBENDER under AANG, a studio mark by a small CAPTAIN AMERICA). Added after
# the held-out half showed those three, at the owner's ruling; 0.4 is the largest value
# that changes no decision on the tuning half (0.5 lost two title-only posters there), so
# the held-out half is not a blind check of this one bound.
_PIECE_MIN_SHARE_OF_TALLEST = 0.4

# Smaller-copy retry (OCR_SMALL_COPY_RETRY): the whole poster read again at these
# fractions of its 500 px size when no title was found. Copies are made from the
# 500 px image and every box is mapped back to the poster's own coordinates.
_SMALL_COPY_PASSES = (("small_60", 0.6), ("small_40", 0.4))

# Short finds of a recovery step (OCR_RECOVERY_SHORT_PIECE_RULE). The title recovery and the
# smaller copies read at a low confidence and keep whatever matches the title, and one or two
# characters match loosely: "d" is close to the "ad" of Ad Astra, "KA" to the "a" of A Good Day
# to Die Hard. Of the 22 posters accepted on so little from these two steps (the sixth blind
# evaluation and the review queue, looked at by eye) 13 had no title on them; all 27 accepted
# on three or four characters had one. Least characters a recovery step's title evidence spells.
_RECOVERY_MIN_CHARACTERS = 3

# Second reads (OCR_SECOND_READ_RULE). The gate reads a poster in several passes (the whole
# poster, the top and bottom strips at twice their size, the contrast and recovery passes,
# the smaller copies), and _dedupe_boxes drops a box only when another one has the same
# text. A big title read again by another pass and misread there ("NATT" on the RIVER of
# WIND RIVER, read by the bottom strip) is not the title, so it was left over and rejected
# the poster as other text. A leftover box that counts toward rejection is set aside as a
# second read when it was read by another pass than a box with title evidence, most of its
# own polygon lies inside that box's polygon, its glyphs are not much smaller than that
# box's, and the gate's own classifier does not call it a studio mark or a director's
# credit. Polygons, not bounding rectangles: the rectangle of a slanted title covers the
# credit line above it. Marks and credits sit inside a title box's slack all the time (the
# Disney Pixar mark over THE INCREDIBLES), read by a strip while the title came from the
# full pass; they are set much smaller than the title, which the height bound uses.
# Tuned on the tuning half of session E7's labelled set (133 posters, 57 movies, drawn from
# what a loose form of the rule admits among the third blind evaluation's text_heavy
# rejections, labelled by eye) and reported on the held-out half: on the tuning half these
# bounds admit 60 posters, 58 of them title-only.
# Least share of the box's polygon inside the title box's polygon. 0.6 admitted three more
# posters with other text and two more title-only; 0.85 lost five title-only.
_SECOND_READ_MIN_SHARE = 0.75
# Least glyph height (the polygon's shorter side) as a share of the title box's: marks,
# credits, and names inside a title box measured 0.04 to 0.19 of it, second reads mostly
# 0.25 and more. 0.19 to 0.25 decided the same on the tuning half.
_SECOND_READ_MIN_HEIGHT_RATIO = 0.2
# What the gate's classifier calls a box it never sets aside. On the tuning half it changes
# nothing at the height bound, but a studio mark taller than it (MARVEL STUDIOS over THOR,
# 0.26 of the title) is still a studio mark.
_SECOND_READ_KEPT_CATEGORIES = frozenset({"studio", "director"})

# Text near the title (OCR_CONFIDENT_NEAR_TITLE_COUNTS). A small box whose centre lies within
# OCR_TITLE_PROXIMITY_PIXELS of the title's was never counted, because pieces of a misread
# title land there. So do marks and dates set over the title (MARVEL STUDIOS at 0.83, JUNE 15).
# Garble is read with low confidence, so from this confidence on the ordinary word rule
# decides. In the 26 runs measured it rejects 10 posters, all with other text, and counting
# every such box whatever its confidence would reject 2 clean ones too.
_NEAR_TITLE_GARBLE_BELOW = 0.80

# Column titles (OCR_COLUMN_TITLE). Titles are grouped by line, so M / A / D / S set down the
# poster was four stray letters. Only when nothing else is the title: large single letters in
# one column that spell most of it, in order. The bounds were set on three posters of one
# MadS design, with two Hokum posters of an older set found as well, and they change none of
# the 6,926 posters of the fifth blind evaluation.
_COLUMN_MIN_CONFIDENCE = 0.70
# Least height of a letter, as a share of the poster: the letter band's own bound.
_COLUMN_MIN_GLYPH_HEIGHT_FRACTION = _BAND_MIN_GLYPH_HEIGHT_FRACTION
# Furthest a letter's centre may lie sideways from the column's, in glyph heights.
_COLUMN_MAX_SIDEWAYS_RATIO = 0.6
_COLUMN_MIN_LETTERS = 3
# Least share of the title's letters the column spells: a letter may be missed, half may not.
_COLUMN_MIN_TITLE_SHARE = 0.60

# A whole token in square brackets (OCR_IGNORE_BRACKET_TOKENS): "[Table]", "[a]", "[]".
_BRACKET_TOKEN = re.compile(r"\s*\[([^\[\]]*)\]\s*")

# The next four rules are for the newer recognition model (OCR_RECOGNITION_MODEL) and off. It
# reads fragments, stylised lettering, and stray digits with high confidence, which the rules
# above trust. They were worked out offline on its readings of the sixth blind evaluation's
# 9,615 posters, 1,770 of them labelled by eye, half of the movies held back: all bounds below
# come from that trial, set by what a rule is about and not searched for one by one. Together
# they rank 801 clean posters and 136 unwanted ones, where the model alone ranks 754 and 165.
#
# Short finds (OCR_SHORT_FIND_RULE). A lone "2" is a word of "Zootopia 2", and "mm" is close to
# a word of a longer title. Left out of the four, 42 more unwanted posters and 12 more clean
# ones are ranked. Fewest characters a box alone needs to be a find, unless it is all of the
# title.
_SHORT_FIND_MIN_CHARACTERS = 2
# Up to this many, a box alone must be exactly a word of the title or a piece of it.
_SHORT_FIND_MAX_CHARACTERS = 3
# The title needs one find that spells this many, or all of a shorter title.
_TITLE_FIND_MIN_CHARACTERS = 3
# The sources of title evidence that are one box alone, not a line, a band, or a column.
_ONE_BOX_SOURCES = frozenset({"box", "stray_signs"})

# One glyph once (OCR_BAND_GLYPH_ONCE). Three passes read No Time to Die's one "007" as "007",
# "0075", and "L00", which looked like a row of spaced letters. Least share of the smaller
# rectangle two boxes have in common to be reads of the same lettering.
_BAND_TWIN_MIN_OVERLAP = 0.5

# Odd spellings (OCR_ODD_SPELLING_RULE): the title with other signs where letters should be.
# Marks that stand for nothing and are left out, like white space.
_STRAY_IGNORED_MARKS = frozenset(":-.,'!?·_")
# Fewest letters that must still be letters, and their least share of the box's signs: with
# fewer, a pattern of "any sign" fits too many titles.
_STRAY_MIN_LETTERS = 5
_STRAY_MIN_LETTER_SHARE = 0.6
# The box is at least this long, as a share of the title's shortest word of so many letters.
_STRAY_MIN_WORD_SHARE = 0.5
_STRAY_WORD_MIN_LETTERS = 5
# Fewest characters of a box that is read upside down: a shorter one turns into too much.
_TURNED_MIN_CHARACTERS = 4
# What a character looks like upside down; in capitals only these four look like another.
_TURNED = str.maketrans("mwnudpbq69", "wmunpdqb96")
_TURNED_CAPITALS = str.maketrans("mw69", "wm96")

# Misreads at the title's size (OCR_TITLE_SIZE_MISREAD_RULE). A confident box of two characters
# counts as other text by its size alone, and stylised title lettering is read as "M:1-4", "HI",
# or "EN". Least glyph height as a share of the title boxes' median: marks and credits beside a
# title are set smaller.
_TITLE_SIZE_MIN_HEIGHT_RATIO = 0.8
# A word of this many characters is a word, not a misread ("FROM"); one of digits is no word.
_TITLE_SIZE_WORD_CHARACTERS = 4

# Big title lettering (OCR_BIG_TITLE_LETTERING_RULE). A confident box of two characters counts as
# other text for its size alone, and most clean posters lost to that are lost to their own title,
# misread ("PANTHER E", "Hake Hp") or in pieces ("BL" of BLACK PANTHER). Worked out offline on
# the newer model's readings of 155 movies, where it ranks 27 more clean posters and no unwanted
# one. Without the size clause altogether 50 clean ones and 68 unwanted ones would be ranked.
# Fewest characters of a piece of the title: as many as the size clause itself asks for.
_LETTERING_MIN_PIECE = 2
# Least likeness of a near-match (_title_likeness): the middle of three values listed before any
# number was seen (0.60, 0.70, 0.80).
_LETTERING_MIN_LIKENESS = 0.70
# A near-match read this surely is print that holds the title, not the title misread:
# "I'm Deadpool!" and "DRAGONTATTOO.COM" are both read at 1.00.
_LETTERING_PRINT_CONFIDENCE = 0.99
# Fewest characters of a near-match. Set after two mistakes were seen: "IER" on Die Hard and
# "V'ER" on Tucker and Dale match two letters of the title by chance.
_LETTERING_NEAR_MIN_CHARACTERS = 4
# How much longer or shorter than the box a stretch of the title may be: one letter read as two,
# or two as one.
_LETTERING_LENGTH_SLACK = 1

# Studio marks beside the title (OCR_STUDIO_MARK_NEVER_TITLE). A mark on the title's line was
# taken into it ("MARVEL THEDARKWORLD", "HIGH LIFE A24"), and "Paramount+" is a loose match for
# "Apartment". Least confidence a mark is read with, as for the short marks.
_STUDIO_MARK_MIN_CONFIDENCE = 0.80
# Fewest letters a word of the movie's own production companies needs to be a mark.
_COMPANY_WORD_MIN_LETTERS = 4
# Words of a company's name that name no company.
GENERIC_COMPANY_WORDS: frozenset[str] = frozenset(
    {
        "picture",
        "pictures",
        "film",
        "films",
        "studio",
        "studios",
        "entertainment",
        "production",
        "productions",
        "animation",
        "cinema",
        "company",
        "group",
        "media",
        "international",
    }
)


@dataclass(frozen=True)
class _DecidingRules:
    """The switched rules the deciding step decides with. The reader's choice of passes takes
    one of them, ``short_finds`` (:func:`_reader_rules`), and never one that hangs on the text
    policy: what is read, and so what a run keeps, does not depend on how it will be decided."""

    confident_near_title: bool = False
    director_words: bool = False
    short_marks: bool = False
    whole_format_marks: bool = False
    column_title: bool = False
    ignore_brackets: bool = False
    studio_marks: frozenset[str] = frozenset()
    """The words that are a studio mark on this movie's posters and never a piece of its title
    (:func:`_studio_marks`); none with OCR_STUDIO_MARK_NEVER_TITLE off."""
    short_finds: bool = False
    band_glyph_once: bool = False
    odd_spelling: bool = False
    title_size_misread: bool = False
    title_letters: str = ""
    """The letters and digits of the title this decision looks for, which a big leftover box may
    be made of (:func:`_is_title_lettering`); none with OCR_BIG_TITLE_LETTERING_RULE off, and
    none where the text policy does not allow the title."""


_NO_RULES = _DecidingRules()


def _reader_rules() -> _DecidingRules:
    """What the reader asks when it looks whether the title has been found: nothing but whether
    a character or two is enough (OCR_SHORT_FIND_RULE)."""
    return _DecidingRules(short_finds=pipeline_settings.OCR_SHORT_FIND_RULE)


def _deciding_rules(
    knobs: Mapping[str, Any], context: GateContext, *, title_tried: str | None = None
) -> _DecidingRules:
    """The rules switched on, for a decision on one of the movie's posters under ``knobs``
    (:func:`effective_gate_knobs`). ``title_tried`` is the other title a poster is being decided
    again with (OCR_TITLE_ALIASES).
    The director's words count except where a custom profile allows the director: one word of
    a name ("GUILLERMO") is not enough for the classifier to call the box a director's, so
    counting it would reject the very text the profile allows."""
    allows_director = knobs["mode"] == "custom" and knobs["allow_map"]["director"]
    # The built-in Textless pins its mode alone, so its allow map still says the title is allowed.
    allows_title = knobs["mode"] != "textless" and knobs["allow_map"]["title"]
    return _DecidingRules(
        confident_near_title=pipeline_settings.OCR_CONFIDENT_NEAR_TITLE_COUNTS,
        director_words=pipeline_settings.OCR_DIRECTOR_WORDS_COUNT and not allows_director,
        short_marks=pipeline_settings.OCR_SHORT_STUDIO_MARKS,
        whole_format_marks=pipeline_settings.OCR_FORMAT_WHOLE_MARKS,
        column_title=pipeline_settings.OCR_COLUMN_TITLE,
        ignore_brackets=pipeline_settings.OCR_IGNORE_BRACKET_TOKENS,
        studio_marks=(
            _studio_marks(context) if pipeline_settings.OCR_STUDIO_MARK_NEVER_TITLE else frozenset()
        ),
        short_finds=pipeline_settings.OCR_SHORT_FIND_RULE,
        band_glyph_once=pipeline_settings.OCR_BAND_GLYPH_ONCE,
        odd_spelling=pipeline_settings.OCR_ODD_SPELLING_RULE,
        title_size_misread=pipeline_settings.OCR_TITLE_SIZE_MISREAD_RULE,
        title_letters=(
            _compact_text(title_tried or context.title_text or "")
            if pipeline_settings.OCR_BIG_TITLE_LETTERING_RULE and allows_title
            else ""
        ),
    )


def _studio_marks(context: GateContext) -> frozenset[str]:
    """The words that are a studio mark on the movie's posters: the known ones and those of its
    own production companies, but for generic words and every word its title or one of its kept
    other titles holds ("marvel" for The Marvels)."""
    companies = {
        word
        for word in context.studio_tokens - GENERIC_COMPANY_WORDS
        if sum(ch.isalpha() for ch in word) >= _COMPANY_WORD_MIN_LETTERS
    }
    titles = [context.title_text, *(alias.text for alias in context.title_aliases)]
    compacts = [_compact_text(title) for title in titles]
    return frozenset(
        word
        for word in (STUDIO_KEYWORDS | SHORT_STUDIO_MARKS | companies) - context.title_tokens
        if not any(word in compact for compact in compacts)
    )


def _is_studio_mark(box: _DetectedBox | OCRTextBox, marks: frozenset[str]) -> bool:
    """Whether a box is surely a studio mark: one of its whole words is one of ``marks``, never
    by the loose match, which would take a title word away ("Apartment" is near "Paramount")."""
    return box.confidence >= _STUDIO_MARK_MIN_CONFIDENCE and not marks.isdisjoint(
        _normalise(box.text).split()
    )


def _band_letters(boxes: list[_DetectedBox]) -> set[str]:
    return {ch for box in boxes for ch in _compact_text(box.text) if ch.isalpha()}


def _coverage_precision(letters: set[str], target: str) -> tuple[float, float]:
    """Order-independent overlap of *letters* with the alphabetic letters of
    *target*. Returns (coverage, precision): how much of the title the band
    covers, and how much of the band belongs to the title."""
    target_letters = {ch for ch in target if ch.isalpha()}
    if not target_letters or not letters:
        return 0.0, 0.0
    overlap = letters & target_letters
    return len(overlap) / len(target_letters), len(overlap) / len(letters)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _letter_band_evidence(
    boxes: list[_DetectedBox],
    *,
    title_compact: str,
    title_token_compacts: set[str],
    image_width: int,
    image_height: int,
) -> dict[int, _TitleEvidence]:
    conf_thr = pipeline_settings.OCR_CONFIDENCE_THRESHOLD
    members = [
        box
        for box in boxes
        if box.geometry_valid
        and box.confidence >= conf_thr
        and 1 <= len(_compact_text(box.text)) <= _BAND_MAX_MEMBER_CHARS
    ]
    if len(members) < _BAND_MIN_BOXES:
        return {}
    # The title words come as a set, whose order follows the hash seed of the process. The
    # band is measured against the target it covers most, and among equal coverage the first
    # one wins (No Time to Die: "time" and "to" both fully covered, with different
    # precision), so the words are taken in sorted order to give the same answer every time.
    targets = [t for t in (title_compact, *sorted(title_token_compacts)) if len(t) >= 2]
    if not targets:
        return {}

    groups = _same_line_groups(members, image_height)
    groups.sort(key=lambda g: sum(_box_center(b)[1] for b in g) / len(g))

    # Candidate bands: each line on its own, plus runs of vertically adjacent
    # lines (a stacked title like "ALIEN" over "ROMULUS"). Only merge lines whose
    # vertical gap is within ~1 glyph height so the title never fuses with a
    # distant credits block.
    candidates: list[list[_DetectedBox]] = list(groups)
    for i in range(len(groups) - 1):
        run = list(groups[i])
        for j in range(i + 1, len(groups)):
            run_bottom = _bbox_bounds(_bbox_union(run))[3]
            next_top = _bbox_bounds(_bbox_union(groups[j]))[1]
            median_h = _median([_bbox_height(b.bbox) for b in (*run, *groups[j])])
            if next_top - run_bottom > _BAND_MERGE_GAP_RATIO * median_h:
                break
            run = [*run, *groups[j]]
            candidates.append(list(run))

    evidence: dict[int, _TitleEvidence] = {}
    for band in candidates:
        if len(band) < _BAND_MIN_BOXES:
            continue
        if _bbox_width(_bbox_union(band)) < image_width * _BAND_MIN_WIDTH_FRACTION:
            continue
        if _median([_bbox_height(b.bbox) for b in band]) < (
            image_height * _BAND_MIN_GLYPH_HEIGHT_FRACTION
        ):
            continue
        letters = _band_letters(band)
        if not letters:
            continue
        coverage, precision = max(
            (_coverage_precision(letters, t) for t in targets), key=lambda cp: cp[0]
        )
        strong = coverage >= _BAND_LETTER_COVERAGE and precision >= _BAND_LETTER_PRECISION
        high_precision = (
            precision >= _BAND_HIGH_PRECISION and coverage >= _BAND_HIGH_PRECISION_COVERAGE
        )
        if strong or high_precision:
            group_text = " ".join(b.text for b in sorted(band, key=lambda b: _box_center(b)[0]))
            for box in band:
                evidence.setdefault(
                    id(box),
                    _TitleEvidence(source="letter_band", group_text=group_text, is_fragment=True),
                )
    return evidence


def _reads_of_one_glyph(
    boxes: list[_DetectedBox],
) -> tuple[list[_DetectedBox], dict[int, _DetectedBox]]:
    """``boxes`` with each piece of lettering once (OCR_BAND_GLYPH_ONCE): the most confident
    read of it, in the given order, and for every other read, by its id, the one kept."""
    kept: list[_DetectedBox] = []
    twins: dict[int, _DetectedBox] = {}
    for box in sorted(boxes, key=lambda box: -box.confidence):
        for other in kept:
            if _box_overlap_fraction(box.bbox, other.bbox) >= _BAND_TWIN_MIN_OVERLAP:
                twins[id(box)] = other
                break
        else:
            kept.append(box)
    return [box for box in boxes if id(box) not in twins], twins


def _is_made_up_token(box: _DetectedBox, title_compact: str, title_tokens: set[str]) -> bool:
    """Whether the box is one token in square brackets that does not name the title
    (OCR_IGNORE_BRACKET_TOKENS). The reader makes such tokens up on artwork, and its loose
    matching took "[Table]" on a textless Alien: Romulus poster for ALIEN. What stands in the
    brackets must be the title or a whole word of it, so [REC] is still a title."""
    found = _BRACKET_TOKEN.fullmatch(box.text)
    if found is None:
        return False
    inside = _compact_text(found.group(1))
    return inside != title_compact and not (len(inside) >= 3 and inside in title_tokens)


def _may_be_title(
    boxes: list[_DetectedBox], *, title_text: str, title_tokens: set[str], rules: _DecidingRules
) -> list[_DetectedBox]:
    """The boxes title evidence may come from: all of them but the reader's made-up tokens
    (OCR_IGNORE_BRACKET_TOKENS) and the studio marks (OCR_STUDIO_MARK_NEVER_TITLE)."""
    if rules.ignore_brackets:
        title_compact = _compact_text(title_text)
        boxes = [box for box in boxes if not _is_made_up_token(box, title_compact, title_tokens)]
    if rules.studio_marks:
        boxes = [box for box in boxes if not _is_studio_mark(box, rules.studio_marks)]
    return boxes


def _column_evidence(
    boxes: list[_DetectedBox], *, title_compact: str, image_height: int
) -> dict[int, _TitleEvidence]:
    """Single letters stacked in one column that spell most of the title
    (OCR_COLUMN_TITLE). A digit must stand where the title has it ("SE7EN"), and only
    letters count toward the bounds, so a column of digits alone is never a title."""
    title_letters = sum(ch.isalpha() for ch in title_compact)
    if not title_letters:
        return {}
    glyphs = [
        box
        for box in boxes
        if box.geometry_valid
        and box.confidence >= _COLUMN_MIN_CONFIDENCE
        and len(_compact_text(box.text)) == 1
        and _bbox_height(box.bbox) >= _COLUMN_MIN_GLYPH_HEIGHT_FRACTION * image_height
    ]
    for anchor in glyphs:
        reach = _COLUMN_MAX_SIDEWAYS_RATIO * _bbox_height(anchor.bbox)
        x_center = _box_center(anchor)[0]
        column = sorted(
            (box for box in glyphs if abs(_box_center(box)[0] - x_center) <= reach),
            key=lambda box: _box_center(box)[1],
        )
        spelled = "".join(_compact_text(box.text) for box in column)
        letters = sum(ch.isalpha() for ch in spelled)
        if (
            letters >= _COLUMN_MIN_LETTERS
            and letters / title_letters >= _COLUMN_MIN_TITLE_SHARE
            and _is_ordered_subsequence(spelled, title_compact)
        ):
            return {
                id(box): _TitleEvidence(
                    source="letter_column", group_text=spelled, is_fragment=True
                )
                for box in column
            }
    return {}


def _spells_with_stray_signs(text: str, *, title_compact: str, token_compacts: set[str]) -> bool:
    """Whether a box spells a stretch of the title with other signs in place of some letters
    ("POSS三22OR"), each standing for any one character (OCR_ODD_SPELLING_RULE)."""
    signs = [
        sign
        for sign in _fold_letters(text).lower()
        if not sign.isspace() and sign not in _STRAY_IGNORED_MARKS
    ]
    letters = sum("a" <= sign <= "z" for sign in signs)
    if (
        letters < _STRAY_MIN_LETTERS
        or letters == len(signs)
        or letters / len(signs) < _STRAY_MIN_LETTER_SHARE
    ):
        return False
    shortest = min(
        (len(token) for token in token_compacts if len(token) >= _STRAY_WORD_MIN_LETTERS),
        default=len(title_compact),
    )
    if len(signs) < _STRAY_MIN_WORD_SHARE * shortest:
        return False
    pattern = "".join(sign if "a" <= sign <= "z" else "." for sign in signs)
    return re.search(pattern, title_compact) is not None


def _spells_turned(text: str, *, title_text: str, title_tokens: set[str]) -> bool:
    """Whether a box is the title read upside down ("NOSSIW" on Mission: Impossible), with its
    letters turned into the ones they look like or not (OCR_ODD_SPELLING_RULE)."""
    compact = _compact_text(text)
    if len(compact) < _TURNED_MIN_CHARACTERS:
        return False
    title_compact = _compact_text(title_text)
    token_compacts = {_compact_text(token) for token in title_tokens if _compact_text(token)}
    backwards = compact[::-1]
    return any(
        _compact_matches_title(
            spelled, title_compact=title_compact, title_token_compacts=token_compacts
        )
        for spelled in (
            backwards.translate(_TURNED),
            backwards,
            backwards.translate(_TURNED_CAPITALS),
        )
    )


def _without_short_finds(
    evidence: dict[int, _TitleEvidence],
    boxes: list[_DetectedBox],
    *,
    title_compact: str,
    token_compacts: set[str],
) -> dict[int, _TitleEvidence]:
    """The title evidence without the character or two that only happens to match, and none at
    all when no find spells enough to be the title (OCR_SHORT_FIND_RULE)."""
    texts = {id(box): _compact_text(box.text) for box in boxes}
    kept: dict[int, _TitleEvidence] = {}
    longest = 0
    for box_id, found in evidence.items():
        if found.source in _ONE_BOX_SOURCES:
            spelled = texts[box_id]
            if len(spelled) < _SHORT_FIND_MIN_CHARACTERS and spelled != title_compact:
                continue
            exact = spelled in token_compacts or spelled in title_compact
            if len(spelled) <= _SHORT_FIND_MAX_CHARACTERS and not exact:
                continue
        else:
            spelled = _compact_text(found.group_text)
        kept[box_id] = found
        longest = max(longest, len(spelled))
    return kept if longest >= min(_TITLE_FIND_MIN_CHARACTERS, len(title_compact)) else {}


def _find_title_evidence(
    boxes: list[_DetectedBox],
    *,
    title_text: str,
    title_tokens: set[str],
    image_width: int,
    image_height: int,
    rules: _DecidingRules = _NO_RULES,
) -> dict[int, _TitleEvidence]:
    title_compact = _compact_text(title_text)
    token_compacts = {_compact_text(token) for token in title_tokens if _compact_text(token)}
    evidence: dict[int, _TitleEvidence] = {}
    boxes = _may_be_title(boxes, title_text=title_text, title_tokens=title_tokens, rules=rules)

    for box in boxes:
        compact = _compact_text(box.text)
        if _matches_allowed(box.text, title_tokens) or _compact_matches_title(
            compact,
            title_compact=title_compact,
            title_token_compacts=token_compacts,
        ):
            evidence[id(box)] = _TitleEvidence(
                source="box",
                group_text=box.text,
                is_fragment=not _matches_allowed(box.text, title_tokens),
            )

    for group in _same_line_groups(boxes, image_height):
        ordered = sorted(group, key=lambda box: _box_center(box)[0])
        for start in range(len(ordered)):
            stop_limit = min(len(ordered), start + 8)
            for stop in range(start + 2, stop_limit + 1):
                window = ordered[start:stop]
                compact_parts = [_compact_text(box.text) for box in window]
                compact = "".join(compact_parts)
                if not compact:
                    continue
                all_short = all(len(part) <= 2 for part in compact_parts if part)
                window_width = _bbox_width(_bbox_union(window))
                allow_letter_cluster = all_short and window_width >= image_width * 0.18
                if not _compact_matches_title(
                    compact,
                    title_compact=title_compact,
                    title_token_compacts=token_compacts,
                    allow_letter_cluster=allow_letter_cluster,
                ):
                    continue
                group_text = " ".join(box.text for box in window)
                for box in window:
                    evidence[id(box)] = _TitleEvidence(
                        source="line_window",
                        group_text=group_text,
                        is_fragment=True,
                    )

    # Spaced-title band: absorb whole rows of large glyphs that cover a title
    # token but never matched as text. Existing per-box / line-window matches win.
    band_boxes, twins = _reads_of_one_glyph(boxes) if rules.band_glyph_once else (boxes, {})
    band = _letter_band_evidence(
        band_boxes,
        title_compact=title_compact,
        title_token_compacts=token_compacts,
        image_width=image_width,
        image_height=image_height,
    )
    band |= {box_id: band[id(kept)] for box_id, kept in twins.items() if id(kept) in band}
    for box_id, band_evidence in band.items():
        evidence.setdefault(box_id, band_evidence)
    if rules.column_title and not evidence:
        evidence = _column_evidence(boxes, title_compact=title_compact, image_height=image_height)
    if rules.odd_spelling:
        for box in boxes:
            if id(box) not in evidence and _spells_with_stray_signs(
                box.text, title_compact=title_compact, token_compacts=token_compacts
            ):
                evidence[id(box)] = _TitleEvidence(
                    source="stray_signs", group_text=box.text, is_fragment=True
                )
    if rules.short_finds:
        evidence = _without_short_finds(
            evidence, boxes, title_compact=title_compact, token_compacts=token_compacts
        )
    return evidence


def _sits_with_title(box: _DetectedBox, anchor: _DetectedBox, image_height: int) -> bool:
    """True when *box* is about as tall as *anchor* and sits beside it on its line, or
    directly above or below it while overlapping it horizontally."""
    left, top, right, bottom = _bbox_bounds(box.bbox)
    a_left, a_top, a_right, a_bottom = _bbox_bounds(anchor.bbox)
    height = max(1.0, bottom - top)
    anchor_height = max(1.0, a_bottom - a_top)
    if not _PIECE_MIN_HEIGHT_RATIO <= height / anchor_height <= _PIECE_MAX_HEIGHT_RATIO:
        return False
    max_gap = _PIECE_MAX_GAP_RATIO * anchor_height
    # The line tolerance _same_line_groups uses.
    line_tolerance = max(image_height * 0.018, max(height, anchor_height) * 0.70)
    if abs((top + bottom) / 2 - (a_top + a_bottom) / 2) <= line_tolerance:
        return max(0.0, max(left, a_left) - min(right, a_right)) <= max_gap
    overlaps_horizontally = min(right, a_right) - max(left, a_left) > 0
    return overlaps_horizontally and max(0.0, max(top, a_top) - min(bottom, a_bottom)) <= max_gap


def _title_piece_evidence(
    boxes: list[_DetectedBox],
    title_evidence: dict[int, _TitleEvidence],
    *,
    title_text: str,
    image_height: int,
) -> dict[int, _TitleEvidence]:
    """Leftover boxes that are pieces of the title (OCR_TITLE_PIECE_RULE)."""
    title_sequence = [ch for ch in _compact_text(title_text) if ch.isalpha()]
    title_letters = set(title_sequence)
    if not title_letters:
        return {}
    candidates = []
    for box in boxes:
        if id(box) in title_evidence or not box.geometry_valid:
            continue
        letters = [ch for ch in _compact_text(box.text) if ch.isalpha()]
        if not _PIECE_MIN_LETTERS <= len(letters) <= _PIECE_MAX_TITLE_SHARE * len(title_sequence):
            continue
        precision = sum(ch in title_letters for ch in letters) / len(letters)
        if precision >= _PIECE_MIN_LETTER_PRECISION:
            candidates.append(box)

    anchors = [box for box in boxes if id(box) in title_evidence and box.geometry_valid]
    if not anchors:
        return {}
    least_height = _PIECE_MIN_SHARE_OF_TALLEST * max(_bbox_height(a.bbox) for a in anchors)
    pieces: dict[int, _TitleEvidence] = {}
    for box in candidates:
        if _bbox_height(box.bbox) < least_height:
            continue
        anchor = next((a for a in anchors if _sits_with_title(box, a, image_height)), None)
        if anchor is not None:
            pieces[id(box)] = _TitleEvidence(
                source="title_piece", group_text=anchor.text, is_fragment=True
            )
    return pieces


def _signed_area(points: list[tuple[float, float]]) -> float:
    return (
        sum(
            points[i][0] * points[(i + 1) % len(points)][1]
            - points[(i + 1) % len(points)][0] * points[i][1]
            for i in range(len(points))
        )
        / 2
    )


def _convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Counter-clockwise hull (monotone chain); a reader's polygon is a quadrilateral
    that is convex in practice, and the hull keeps the clipping below exact when not."""
    ordered = sorted(set(points))
    if len(ordered) <= 2:
        return ordered

    def turn(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in ordered:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def _polygon_share_inside(inner: BoundingBox, outer: BoundingBox) -> float:
    """Share of *inner*'s polygon area that lies inside *outer*'s polygon (Sutherland-Hodgman
    clipping against the convex hull of *outer*)."""
    subject = [(float(x), float(y)) for x, y in inner]
    own_area = abs(_signed_area(subject))
    clipper = _convex_hull([(float(x), float(y)) for x, y in outer])
    if own_area <= 0 or len(clipper) < 3:
        return 0.0
    clipped = subject
    for i in range(len(clipper)):
        a, b = clipper[i], clipper[(i + 1) % len(clipper)]

        def inside(p: tuple[float, float], a=a, b=b) -> bool:
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0

        def crossing(p: tuple[float, float], q: tuple[float, float], a=a, b=b):
            dx1, dy1 = q[0] - p[0], q[1] - p[1]
            dx2, dy2 = b[0] - a[0], b[1] - a[1]
            denominator = dx1 * dy2 - dy1 * dx2
            if abs(denominator) < 1e-12:
                return q
            t = ((a[0] - p[0]) * dy2 - (a[1] - p[1]) * dx2) / denominator
            return (p[0] + t * dx1, p[1] + t * dy1)

        previous_points, clipped = clipped, []
        if not previous_points:
            break
        start = previous_points[-1]
        for end in previous_points:
            if inside(end):
                if not inside(start):
                    clipped.append(crossing(start, end))
                clipped.append(end)
            elif inside(start):
                clipped.append(crossing(start, end))
            start = end
    if len(clipped) < 3:
        return 0.0
    return abs(_signed_area(clipped)) / own_area


def _glyph_height(bbox: BoundingBox) -> float:
    """The shorter of a box's two side lengths (each the mean of two opposite sides): the
    height of its glyphs, also when the box is slanted."""
    p = bbox

    def length(a: tuple[float, float], b: tuple[float, float]) -> float:
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    return min(
        (length(p[0], p[1]) + length(p[2], p[3])) / 2,
        (length(p[1], p[2]) + length(p[3], p[0])) / 2,
    )


def _is_second_read(
    box: _DetectedBox,
    anchors: list[_DetectedBox],
    *,
    pass_by_id: dict[int, str],
    category: str,
) -> bool:
    """Whether a counted leftover box is a second read of title glyphs (OCR_SECOND_READ_RULE):
    read by another pass than a box with title evidence, mostly inside that box's polygon,
    not much smaller than it, and not a studio mark or a director's credit."""
    if not box.geometry_valid or category in _SECOND_READ_KEPT_CATEGORIES:
        return False
    box_pass = pass_by_id.get(id(box), "full")
    height = _glyph_height(box.bbox)
    for anchor in anchors:
        if pass_by_id.get(id(anchor), "full") == box_pass:
            continue
        if height < _SECOND_READ_MIN_HEIGHT_RATIO * _glyph_height(anchor.bbox):
            continue
        if _polygon_share_inside(box.bbox, anchor.bbox) >= _SECOND_READ_MIN_SHARE:
            return True
    return False


def _is_title_size_misread(box: _DetectedBox, anchors: list[_DetectedBox]) -> bool:
    """Whether a counted leftover box is title lettering misread as something short
    (OCR_TITLE_SIZE_MISREAD_RULE): about as tall as the title's own, and neither a word nor a
    number."""
    if not box.geometry_valid or not anchors:
        return False
    compact = _compact_text(box.text)
    if not compact or compact.isdigit():
        return False
    if any(
        len(word) >= _TITLE_SIZE_WORD_CHARACTERS and not word.isdigit()
        for word in _normalise(box.text).split()
    ):
        return False
    title_height = _median([_glyph_height(anchor.bbox) for anchor in anchors])
    return _glyph_height(box.bbox) >= _TITLE_SIZE_MIN_HEIGHT_RATIO * title_height


def _detect_top_billing_bands(
    boxes: list[_DetectedBox],
    *,
    image_width: int,
    image_height: int,
) -> set[int]:
    candidates = [
        box
        for box in boxes
        if box.geometry_valid
        and box.confidence >= pipeline_settings.OCR_STRIP_CONFIDENCE_THRESHOLD
        and _box_center(box)[1] <= image_height * TOP_STRIP_FRACTION
        and _compact_text(box.text)
    ]
    if len(candidates) < _TOP_BILLING_MIN_BOXES:
        return set()

    billing_ids: set[int] = set()
    for group in _same_line_groups(candidates, image_height):
        meaningful = [
            box for box in group if not (set(_normalise(box.text).split()) & FORMAT_BLOCKLIST)
        ]
        if len(meaningful) < _TOP_BILLING_MIN_BOXES:
            continue
        union = _bbox_union(meaningful)
        if _bbox_width(union) < image_width * _TOP_BILLING_MIN_WIDTH_FRACTION:
            continue
        heights = [max(1.0, _bbox_height(box.bbox)) for box in meaningful]
        if _median(heights) > image_height * _TOP_BILLING_MAX_HEIGHT_FRACTION:
            continue
        if max(heights) / min(heights) > _TOP_BILLING_MAX_HEIGHT_RATIO:
            continue
        billing_ids.update(id(box) for box in meaningful)
    return billing_ids


def _synthetic_title_box(
    boxes: list[_DetectedBox],
    *,
    fallback_text: str,
) -> _DetectedBox | None:
    if not boxes:
        return None
    ordered = sorted(boxes, key=_reading_order)
    text = _normalise(" ".join(box.text for box in ordered)) or fallback_text
    confidence = max(box.confidence for box in boxes)
    return _DetectedBox(
        text=text,
        confidence=confidence,
        bbox=_bbox_union(boxes),
        geometry_valid=all(box.geometry_valid for box in boxes),
    )


def _add_digit_words(tokens: set[str]) -> None:
    for digit, word in _DIGIT_WORDS.items():
        if digit in tokens:
            tokens.add(word)
        if word in tokens:
            tokens.add(digit)


def _paddle_cuda_probe(*, allow_import: bool = False) -> tuple[bool, str]:
    if not allow_import and "paddle" not in sys.modules:
        return False, "Paddle is not imported in this process"
    try:
        with importing_paddle():
            import paddle

        if not paddle.device.is_compiled_with_cuda():
            return False, "Paddle is not compiled with CUDA"
        device_count = paddle.device.cuda.device_count()
        if device_count <= 0:
            return False, "Paddle reports zero usable CUDA devices (driver unavailable or hidden)"
        # A CUDA-enabled wheel is not enough: deployed drivers can be absent or
        # unusable. This isolated worker probe is intentionally tiny.
        cuda_device = paddle.CUDAPlace(0)
        paddle.zeros([1], dtype="float32", device=cuda_device)
        paddle.device.synchronize(cuda_device)
    except Exception as exc:
        return False, f"Paddle CUDA probe failed: {type(exc).__name__}: {exc}"
    return True, f"Paddle CUDA device 0 is usable ({device_count} detected)"


def active_worker_status() -> dict:
    alive: list[dict[str, object]] = []
    stale: list[dict[str, object]] = []
    for pid, name in list(_active_worker_pids.items()):
        entry = {"pid": pid, "name": name}
        if _pid_alive(pid):
            alive.append(entry)
        else:
            stale.append(entry)
            _active_worker_pids.pop(pid, None)
    return {"active": alive, "stale_reaped": stale}


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _register_worker(worker: Any) -> None:
    if worker.pid is None:
        return
    _active_worker_pids[int(worker.pid)] = worker.name
    logger.info("OCR worker started: name=%s pid=%s", worker.name, worker.pid)


def _unregister_worker(worker: Any) -> None:
    if worker.pid is None:
        return
    _active_worker_pids.pop(int(worker.pid), None)
    logger.info(
        "OCR worker exited: name=%s pid=%s exitcode=%s",
        worker.name,
        worker.pid,
        worker.exitcode,
    )


def _quiet_text_reader() -> None:
    """Send the text reader's own log through Marquee's, warnings and worse only. The library
    writes to the error stream itself, in colour, and describes every weight it loads."""
    own = logging.getLogger("paddlex")
    own.handlers.clear()
    own.propagate = True
    own.setLevel(logging.WARNING)


def _load_ocr(device: str | None = None) -> object:
    """PaddleOCR as the engine reads with it, on ``device`` (default: the active backend's
    text-reader device). A GPU device that does not work is an error, never a quiet move
    to the CPU: the backend was chosen because the GPU was usable."""
    with importing_paddle():
        from paddleocr import PaddleOCR

    _quiet_text_reader()

    # engine="paddle_dynamic" uses eager execution (safetensors weights) instead of
    # the static Paddle Inference API, which has a PIR+oneDNN bug on Intel 13th-gen CPUs.
    # paddle_dynamic works identically on macOS, Linux CPU, and Linux GPU.
    # PP-OCRv5_mobile_det is used instead of the default server_det because the server
    # model is ~15× slower in dynamic mode on CPU with no meaningful accuracy improvement
    # for the title-detection task. On GPU the difference is smaller but mobile is still
    # the better choice for throughput across many workers.
    if device is None:
        device = active_backend().paddle_device()
    if device != "cpu":
        cuda_available, cuda_diagnostic = _paddle_cuda_probe(allow_import=True)
        if not cuda_available:
            raise TextReaderError(
                "The text reader cannot use the GPU", f"{device}: {cuda_diagnostic}"
            )
    logger.info("Loading PaddleOCR on device=%s", device)
    # The models are named below, so the library says it ignores the language. Known.
    warnings.filterwarnings("ignore", message="`lang` and `ocr_version` will be ignored")
    # Without the document preprocessor nothing turns or unwarps the poster before it is
    # read, so every box is in the poster's own frame (see OCR_DOCUMENT_PREPROCESSOR).
    # Text-line orientation stays on: a single line set vertically is read through it.
    # Every model the reader opens is named: what the library takes by itself changes with its
    # release (from 3.7.0 its recognition model is a PP-OCRv6 one).
    return PaddleOCR(
        use_doc_orientation_classify=OCR_DOCUMENT_PREPROCESSOR,
        use_doc_unwarping=OCR_DOCUMENT_PREPROCESSOR,
        use_textline_orientation=True,
        lang="en",
        device=device,
        engine="paddle_dynamic",
        text_detection_model_name="PP-OCRv5_mobile_det",
        text_recognition_model_name=pipeline_settings.OCR_RECOGNITION_MODEL,
        textline_orientation_model_name="PP-LCNet_x1_0_textline_ori",
        text_det_box_thresh=0.3,
        text_det_unclip_ratio=2.0,
    )


def _polygon_area(bbox: BoundingBox) -> float:
    points = np.asarray(bbox, dtype=np.float32)
    x = points[:, 0]
    y = points[:, 1]
    return float(abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2)


_RATING_PATTERN = re.compile(
    r"\b(rated\s+)?(g|pg|pg-13|nc-17|r|nr|unrated|not\s*rated)\b",
    re.IGNORECASE,
)


def effective_gate_knobs(profile: dict | None) -> dict:
    """Resolve the text-gate knobs from an injected profile payload.

    A text profile (resolved per movie by the runner and pickled into the OCR
    workers) wins over the raw ``pipeline_settings`` knobs; any key the
    profile omits falls back to the live setting, so built-in presets pin only
    the mode while the advanced knobs keep working.

    A custom profile's payload carries its ``rules`` (``{"mode": "custom", "rules": ...}``):
    its knobs come from those rules alone (:func:`_rule_knobs`). A payload without rules
    (the built-ins, and no profile at all) resolves exactly as it always has.
    """
    prof = profile or {}
    if "rules" in prof:
        return _rule_knobs(prof.get("rules"))
    return {
        "mode": prof.get("mode") or pipeline_settings.OCR_TEXT_MODE,
        "allow_map": {
            "title": bool(prof.get("allow_title", pipeline_settings.OCR_ALLOW_TITLE)),
            "director": bool(prof.get("allow_director", pipeline_settings.OCR_ALLOW_DIRECTOR)),
            "studio": bool(prof.get("allow_studio", pipeline_settings.OCR_ALLOW_STUDIO)),
            "rating": bool(prof.get("allow_rating", pipeline_settings.OCR_ALLOW_RATING)),
            "tagline": bool(prof.get("allow_tagline", pipeline_settings.OCR_ALLOW_TAGLINE)),
            "billing": bool(prof.get("allow_billing", pipeline_settings.OCR_ALLOW_BILLING)),
            "season": bool(prof.get("allow_season", pipeline_settings.OCR_ALLOW_SEASON)),
            "season_title": bool(prof.get("allow_season_title", False)),
            "season_edition": bool(prof.get("allow_season_edition", False)),
        },
        "max_residual_boxes": int(
            prof.get("max_residual_boxes", pipeline_settings.OCR_MAX_RESIDUAL_BOXES)
        ),
        "max_residual_area_fraction": float(
            prof.get(
                "max_residual_area_fraction",
                pipeline_settings.OCR_MAX_RESIDUAL_AREA_FRACTION,
            )
        ),
        "require_title": bool(prof.get("require_title", pipeline_settings.OCR_REQUIRE_TITLE)),
    }


def _rule_knobs(rules: object) -> dict:
    """The knobs for a custom profile's rules: an element is allowed when its rule is
    ``optional`` or ``required``, the title is required when its rule is ``required``, and
    ``required`` lists the elements other than the title that must be read. The residual
    tolerances are the engine's own, as for the built-ins; the season classes are never
    allowed (Marquee picks movie posters)."""
    from marquee.pipeline.text_profiles import ALLOWING, ELEMENTS, REQUIRED

    given = rules if isinstance(rules, dict) else {}

    def allowed(element: str) -> bool:
        return given.get(element) in ALLOWING

    return {
        "mode": "custom",
        "allow_map": {
            "title": allowed("title"),
            "director": allowed("director"),
            "studio": allowed("studio"),
            "rating": allowed("rating"),
            "tagline": allowed("tagline"),
            "billing": allowed("billing"),
            "season": False,
            "season_title": False,
            "season_edition": False,
            "format": allowed("format"),
            "other": allowed("other"),
        },
        "max_residual_boxes": int(pipeline_settings.OCR_MAX_RESIDUAL_BOXES),
        "max_residual_area_fraction": float(pipeline_settings.OCR_MAX_RESIDUAL_AREA_FRACTION),
        "require_title": given.get("title") == REQUIRED,
        "required": [
            element for element in ELEMENTS if element != "title" and given.get(element) == REQUIRED
        ],
    }


PRESENCE_BY_PATTERN: frozenset[str] = frozenset(
    {"rating", "format", "director", "studio", "tagline"}
)
"""The classes a leftover box under the significance filter can show a required element
by: each rests on a pattern or a name (a rating mark, a format word, the director's name or
"directed by", a studio's name or mark, TMDB's tagline). The position guesses (a centred
short box as a tagline, a bottom box as billing) count only for significant boxes."""


_SEASON_PATTERNS = [
    re.compile(r"^season\s*\d{1,3}$"),
    re.compile(r"^s\d{1,2}$"),
    re.compile(r"^\d{1,2}(?:st|nd|rd|th)?\s+season$"),
    re.compile(r"^(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+season$"),
    re.compile(r"^season\s+(?:one|two|three|four|five|six|seven|eight|nine|ten)$"),
    re.compile(r"^(?:the\s+)?(?:final|last)\s+season$"),
    re.compile(r"^part\s+(?:\d{1,2}|one|two|three|four|five|six)$"),
    re.compile(r"^vol(?:ume)?\s*\d{1,2}$"),
    re.compile(r"^book\s+\w+$"),
    re.compile(r"^chapter\s+\w+$"),
    re.compile(r"^[ivxlc]{1,4}$"),
    re.compile(r"^\d{1,2}$"),
]


_CARDINALS = {
    0: "zero",
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
    13: "thirteen",
    14: "fourteen",
    15: "fifteen",
    16: "sixteen",
    17: "seventeen",
    18: "eighteen",
    19: "nineteen",
    20: "twenty",
}
_ORDINALS = {
    0: "zeroth",
    1: "first",
    2: "second",
    3: "third",
    4: "fourth",
    5: "fifth",
    6: "sixth",
    7: "seventh",
    8: "eighth",
    9: "ninth",
    10: "tenth",
    11: "eleventh",
    12: "twelfth",
    13: "thirteenth",
    14: "fourteenth",
    15: "fifteenth",
    16: "sixteenth",
    17: "seventeenth",
    18: "eighteenth",
    19: "nineteenth",
    20: "twentieth",
}
_ROMAN_NUMERALS = (
    "",
    "i",
    "ii",
    "iii",
    "iv",
    "v",
    "vi",
    "vii",
    "viii",
    "ix",
    "x",
    "xi",
    "xii",
    "xiii",
    "xiv",
    "xv",
    "xvi",
    "xvii",
    "xviii",
    "xix",
    "xx",
)
_SEASON_DESIGNATORS = {"season", "book", "part", "chapter", "volume", "vol"}
_TENS = {
    20: "twenty",
    30: "thirty",
    40: "forty",
    50: "fifty",
    60: "sixty",
    70: "seventy",
    80: "eighty",
    90: "ninety",
}
_TENS_ORDINAL = {
    20: "twentieth",
    30: "thirtieth",
    40: "fortieth",
    50: "fiftieth",
    60: "sixtieth",
    70: "seventieth",
    80: "eightieth",
    90: "ninetieth",
}


def _ordinal_suffix(number: int) -> str:
    if 10 <= number % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")


def _cardinal_words(number: int) -> str | None:
    """English cardinal form for realistic TV season numbers (0-999)."""
    if number in _CARDINALS:
        return _CARDINALS[number]
    if not 0 <= number <= 999:
        return None
    if number < 100:
        tens, remainder = divmod(number, 10)
        prefix = _TENS.get(tens * 10)
        return f"{prefix} {_CARDINALS[remainder]}" if prefix and remainder else prefix
    hundreds, remainder = divmod(number, 100)
    prefix = f"{_CARDINALS[hundreds]} hundred"
    suffix = _cardinal_words(remainder) if remainder else None
    return f"{prefix} {suffix}" if suffix else prefix


def _ordinal_words(number: int) -> str | None:
    """English ordinal form paired with :func:`_cardinal_words`."""
    if number in _ORDINALS:
        return _ORDINALS[number]
    if not 0 <= number <= 999:
        return None
    if number < 100:
        tens, remainder = divmod(number, 10)
        if not remainder:
            return _TENS_ORDINAL.get(tens * 10)
        prefix = _TENS.get(tens * 10)
        suffix = _ORDINALS.get(remainder)
        return f"{prefix} {suffix}" if prefix and suffix else None
    hundreds, remainder = divmod(number, 100)
    prefix = f"{_CARDINALS[hundreds]} hundred"
    if not remainder:
        return f"{prefix}th"
    suffix = _ordinal_words(remainder)
    return f"{prefix} {suffix}" if suffix else None


def _roman_numeral(number: int) -> str | None:
    if not 0 < number <= 3999:
        return None
    values = (
        (1000, "m"),
        (900, "cm"),
        (500, "d"),
        (400, "cd"),
        (100, "c"),
        (90, "xc"),
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    )
    remainder = number
    parts: list[str] = []
    for value, token in values:
        count, remainder = divmod(remainder, value)
        parts.extend([token] * count)
    return "".join(parts)


def _season_number_forms(season_number: int) -> set[str]:
    forms = {str(season_number), f"{season_number}{_ordinal_suffix(season_number)}"}
    cardinal = _cardinal_words(season_number)
    ordinal = _ordinal_words(season_number)
    if cardinal:
        forms.add(cardinal)
    if ordinal:
        forms.add(ordinal)
    roman = _roman_numeral(season_number)
    if roman:
        forms.add(roman)
    return forms


def _is_season_text(text: str, season_number: int | None = None) -> bool:
    text = _normalise(text)
    if season_number is None:
        return any(pattern.match(text) for pattern in _SEASON_PATTERNS)

    forms = _season_number_forms(season_number)
    compact = _compact_text(text)
    phrases = {
        *(f"{designator} {form}" for designator in _SEASON_DESIGNATORS for form in forms),
        *(f"{form} season" for form in forms),
        f"s{season_number}",
        f"s{season_number:02d}",
    }
    if text in phrases or compact in {_compact_text(phrase) for phrase in phrases}:
        return True
    return text in {"final season", "last season", "the final season", "the last season"}


def _is_season_edition_text(text: str, season_number: int | None) -> bool:
    if season_number is None:
        return False
    forms = _season_number_forms(season_number)
    normalized = _normalise(text)
    phrases = {
        *(f"the complete {form} season" for form in forms),
        *(f"complete {form} season" for form in forms),
        *(f"the complete season {form}" for form in forms),
        *(f"complete season {form}" for form in forms),
    }
    compact = _compact_text(normalized)
    return normalized in phrases or compact in {_compact_text(phrase) for phrase in phrases}


def _matches_season_title(text: str, season_title: str | None) -> bool:
    expected = _compact_text(season_title or "")
    actual = _compact_text(text)
    if not expected or not actual:
        return False
    return actual == expected or difflib.SequenceMatcher(None, actual, expected).ratio() >= 0.82


def _box_overlap_fraction(left: BoundingBox, right: BoundingBox) -> float:
    """Intersection divided by the smaller box, useful for nested OCR passes."""
    lx1, ly1, lx2, ly2 = _bbox_bounds(left)
    rx1, ry1, rx2, ry2 = _bbox_bounds(right)
    intersection = max(0.0, min(lx2, rx2) - max(lx1, rx1)) * max(0.0, min(ly2, ry2) - max(ly1, ry1))
    smaller = min(
        max(0.0, lx2 - lx1) * max(0.0, ly2 - ly1), max(0.0, rx2 - rx1) * max(0.0, ry2 - ry1)
    )
    return intersection / smaller if smaller > 0 else 0.0


def _season_box_relation(
    left: _DetectedBox,
    right: _DetectedBox,
    *,
    image_width: int,
    image_height: int,
) -> str | None:
    """Return a conservative spatial relation for two pieces of one phrase."""
    if not left.geometry_valid or not right.geometry_valid:
        return None
    if _box_overlap_fraction(left.bbox, right.bbox) >= 0.25:
        return "overlap"

    lx1, ly1, lx2, ly2 = _bbox_bounds(left.bbox)
    rx1, ry1, rx2, ry2 = _bbox_bounds(right.bbox)
    left_height = max(1.0, ly2 - ly1)
    right_height = max(1.0, ry2 - ry1)
    left_width = max(1.0, lx2 - lx1)
    right_width = max(1.0, rx2 - rx1)
    lcx, lcy = _box_center(left)
    rcx, rcy = _box_center(right)

    horizontal_gap = max(0.0, max(lx1, rx1) - min(lx2, rx2))
    same_line = abs(lcy - rcy) <= max(image_height * 0.025, max(left_height, right_height) * 1.25)
    if same_line and horizontal_gap <= max(
        image_width * 0.10, max(left_height, right_height) * 3.0
    ):
        return "same_line"

    vertical_gap = max(0.0, max(ly1, ry1) - min(ly2, ry2))
    centered = abs(lcx - rcx) <= max(left_width, right_width) * 0.45
    if centered and vertical_gap <= max(image_height * 0.05, max(left_height, right_height) * 2.25):
        return "stacked"
    return None


def _contiguous_tokens(fragment: str, span: str) -> bool:
    fragment_tokens = _normalise(fragment).split()
    span_tokens = _normalise(span).split()
    if not fragment_tokens or len(fragment_tokens) > len(span_tokens):
        return False
    width = len(fragment_tokens)
    return any(
        span_tokens[index : index + width] == fragment_tokens
        for index in range(len(span_tokens) - width + 1)
    )


def _season_semantic_category(
    text: str, *, season_number: int | None, season_title: str | None
) -> str | None:
    # A database's official name is often just "Season 5". Keep ordinary numbering
    # under the less restrictive season toggle; only additional title words become
    # season-title evidence. Packaging phrases retain their explicit edition toggle.
    if _is_season_text(text, season_number):
        return "season"
    if _is_season_edition_text(text, season_number):
        return "season_edition"
    if _matches_season_title(text, season_title):
        return "season_title"
    return None


def _ordered_semantic_span(
    members: tuple[_DetectedBox, ...],
    *,
    image_width: int,
    image_height: int,
) -> tuple[list[_DetectedBox], str] | None:
    """Order a connected same-line or centered-stacked candidate span."""
    if len(members) < 2:
        return None
    relations = [
        _season_box_relation(left, right, image_width=image_width, image_height=image_height)
        for left, right in combinations(members, 2)
    ]
    if not any(relations):
        return None

    centers = [_box_center(box) for box in members]
    heights = [max(1.0, _bbox_height(box.bbox)) for box in members]
    widths = [max(1.0, _bbox_width(box.bbox)) for box in members]
    same_line = max(y for _, y in centers) - min(y for _, y in centers) <= max(
        image_height * 0.025, max(heights) * 1.25
    )
    if same_line:
        ordered = sorted(members, key=lambda box: _box_center(box)[0])
        adjacent = [
            _season_box_relation(left, right, image_width=image_width, image_height=image_height)
            for left, right in zip(ordered, ordered[1:], strict=False)
        ]
        if all(relation in {"same_line", "overlap"} for relation in adjacent):
            return ordered, "paired_same_line"

    centered = max(x for x, _ in centers) - min(x for x, _ in centers) <= max(widths) * 0.45
    if centered:
        ordered = sorted(members, key=lambda box: _box_center(box)[1])
        adjacent = [
            _season_box_relation(top, bottom, image_width=image_width, image_height=image_height)
            for top, bottom in zip(ordered, ordered[1:], strict=False)
        ]
        if all(relation in {"stacked", "overlap"} for relation in adjacent):
            return ordered, "paired_stacked"
    return None


# Most boxes one phrase of season text may be split over.
_SEASON_SPAN_MAX_BOXES = 5


def _season_span_candidates(
    boxes: list[_DetectedBox], *, image_width: int, image_height: int
) -> list[tuple[_DetectedBox, ...]]:
    """The sets of two to five of ``boxes`` that can be one phrase, in the order
    ``combinations`` gives them.

    :func:`_ordered_semantic_span` takes a set only when its boxes, put in order along a line
    or down a stack, are each related to the next. So only such chains are built here. Trying
    every set took a minute and more for one poster: "the" is a word of the season vocabulary,
    and two posters of The Report hold a few dozen boxes with it, so over a million sets.
    """
    relation: dict[tuple[int, int], str | None] = {}
    for one, other in combinations(range(len(boxes)), 2):
        relation[one, other] = relation[other, one] = _season_box_relation(
            boxes[one], boxes[other], image_width=image_width, image_height=image_height
        )
    found: set[tuple[int, ...]] = set()
    for axis, kinds in ((0, {"same_line", "overlap"}), (1, {"stacked", "overlap"})):
        # Boxes with the same centre stay in their given order, as in the span's own sort.
        order = sorted(range(len(boxes)), key=lambda index: _box_center(boxes[index])[axis])
        following = {
            index: [later for later in order[place + 1 :] if relation[index, later] in kinds]
            for place, index in enumerate(order)
        }
        chains = [(index,) for index in order]
        for _ in range(_SEASON_SPAN_MAX_BOXES - 1):
            chains = [(*chain, later) for chain in chains for later in following[chain[-1]]]
            found.update(tuple(sorted(chain)) for chain in chains)
    return [
        tuple(boxes[index] for index in members)
        for members in sorted(found, key=lambda members: (len(members), members))
    ]


def _season_semantic_evidence(
    boxes: list[_DetectedBox],
    *,
    image_width: int,
    image_height: int,
    season_number: int | None,
    season_title: str | None,
) -> dict[tuple[str, BoundingBox], _SemanticEvidence]:
    """Resolve season spans across full, split, stacked, and duplicate OCR reads."""
    valid = [box for box in boxes if box.geometry_valid and _normalise(box.text)]
    evidence: dict[tuple[str, BoundingBox], _SemanticEvidence] = {}
    spans: list[tuple[list[_DetectedBox], str, str, str]] = []

    def key(box: _DetectedBox) -> tuple[str, BoundingBox]:
        return _normalise(box.text), box.bbox

    def record(members: list[_DetectedBox], category: str, source: str, span_text: str) -> None:
        semantic = _SemanticEvidence(
            category=category, source=source, span_text=_normalise(span_text)
        )
        # Edition packaging governs every member of its phrase. Generic numbering
        # remains generic when it is also a fragment of a longer official title.
        precedence = {"season_title": 1, "season": 2, "season_edition": 3}
        for member in members:
            current = evidence.get(key(member))
            if current is None or precedence[semantic.category] > precedence[current.category]:
                evidence[key(member)] = semantic
        spans.append((members, category, source, span_text))

    for box in valid:
        category = _season_semantic_category(
            box.text, season_number=season_number, season_title=season_title
        )
        if category:
            record([box], category, "direct_phrase", box.text)

    vocabulary = set(_SEASON_DESIGNATORS) | {"complete", "the", "final", "last"}
    if season_number is not None:
        vocabulary.update(
            token
            for form in _season_number_forms(season_number)
            for token in _normalise(form).split()
        )
    vocabulary.update(_normalise(season_title or "").split())
    semantic_candidates = [box for box in valid if set(_normalise(box.text).split()) & vocabulary]

    # Enumerate short spatially coherent spans. Poster phrases are small, while the
    # five-box ceiling and context vocabulary avoid joining an entire credit block.
    for members in _season_span_candidates(
        semantic_candidates, image_width=image_width, image_height=image_height
    ):
        ordered_span = _ordered_semantic_span(
            members, image_width=image_width, image_height=image_height
        )
        if ordered_span is None:
            continue
        ordered, source = ordered_span
        joined = " ".join(box.text for box in ordered)
        category = _season_semantic_category(
            joined, season_number=season_number, season_title=season_title
        )
        if category:
            record(ordered, category, source, joined)

    # A whole-phrase detection from one pass often overlaps word detections from
    # another. Project its meaning only to exact contiguous token fragments with a
    # spatial relation; this fixes SEASON/FIVE without allowing a distant FIVE.
    for members, category, _source, span_text in list(spans):
        for candidate in valid:
            if key(candidate) in evidence or not _contiguous_tokens(candidate.text, span_text):
                continue
            relations = [
                _season_box_relation(
                    candidate,
                    member,
                    image_width=image_width,
                    image_height=image_height,
                )
                for member in members
            ]
            relation = next((value for value in relations if value), None)
            if relation:
                record(
                    [candidate],
                    category,
                    f"{relation}_with_phrase",
                    span_text,
                )
    return evidence


def _season_category_evidence(
    boxes: list[_DetectedBox],
    *,
    image_height: int,
    season_number: int | None,
    season_title: str | None,
    image_width: int | None = None,
) -> tuple[
    set[tuple[str, BoundingBox]],
    set[tuple[str, BoundingBox]],
    set[tuple[str, BoundingBox]],
]:
    """Compatibility projection of the richer season semantic evidence."""
    resolved_width = image_width or max(
        (int(_bbox_bounds(box.bbox)[2]) for box in boxes if box.geometry_valid), default=1
    )
    evidence = _season_semantic_evidence(
        boxes,
        image_width=resolved_width,
        image_height=image_height,
        season_number=season_number,
        season_title=season_title,
    )
    number_evidence = {key for key, value in evidence.items() if value.category == "season"}
    title_evidence = {key for key, value in evidence.items() if value.category == "season_title"}
    edition_evidence = {
        key for key, value in evidence.items() if value.category == "season_edition"
    }
    return number_evidence, title_evidence, edition_evidence


def classify_text_box(
    box: _DetectedBox,
    *,
    image_w: int,
    image_h: int,
    title_box: _DetectedBox | None,
    title_tokens: set[str],
    director_tokens: set[str],
    studio_tokens: set[str] | None = None,
    tagline_text: str | None = None,
    billing_band_ids: set[int] | None = None,
    billing_band_keys: set[tuple[str, BoundingBox]] | None = None,
    season_number: int | None = None,
    season_number_ids: set[tuple[str, BoundingBox]] | None = None,
    season_title_ids: set[tuple[str, BoundingBox]] | None = None,
    season_edition_ids: set[tuple[str, BoundingBox]] | None = None,
    classify_format: bool = False,
    position_guesses: bool = True,
    rules: _DecidingRules = _NO_RULES,
) -> str:
    """Classify a detected text box into a semantic category.

    Returns one of: ``title``, ``director``, ``rating``, ``studio``,
    ``tagline``, ``billing``, ``other``, and with ``classify_format`` (a custom
    profile only) ``format`` for a box holding a word of ``FORMAT_BLOCKLIST``.
    Without ``position_guesses`` a box is never a tagline or billing by its
    place alone: a centred short box and a bottom box are ``other``.
    """
    text = _normalise(box.text)
    words = set(text.split())
    if not words:
        return "other"

    # Title: already matched via _matches_allowed against title_tokens.
    if title_box is not None and box is title_box:
        return "title"

    evidence_key = (text, box.bbox)
    if season_number_ids and evidence_key in season_number_ids:
        return "season"
    if season_title_ids and evidence_key in season_title_ids:
        return "season_title"

    if season_edition_ids and evidence_key in season_edition_ids:
        return "season_edition"

    if _is_season_text(text, season_number):
        return "season"

    if classify_format and _format_words(text, title_tokens, rules):
        return "format"

    if (billing_band_ids and id(box) in billing_band_ids) or (
        billing_band_keys and evidence_key in billing_band_keys
    ):
        return "billing"

    # Director: regex match OR word match against director_tokens.
    if re.search(r"directed\s+by", box.text, re.IGNORECASE):
        return "director"
    if director_tokens and _contains_director_tokens(box.text, director_tokens):
        return "director"

    # Rating: MPAA-ish certification marks.
    if _RATING_PATTERN.search(text):
        return "rating"

    # Studio: any word in the known studio keyword set.
    if words & STUDIO_KEYWORDS:
        return "studio"
    if studio_tokens and _matches_allowed(box.text, studio_tokens):
        return "studio"
    # Only a box that is nothing but the mark: "A. FOX" is an actor's name.
    if (
        rules.short_marks
        and words <= SHORT_STUDIO_MARKS
        and _has_short_mark(box, words, title_tokens)
    ):
        return "studio"

    compact_tagline = _compact_text(tagline_text or "")
    compact_text = _compact_text(box.text)
    if (
        compact_tagline
        and compact_text
        and difflib.SequenceMatcher(None, compact_text, compact_tagline).ratio() >= 0.70
    ):
        return "tagline"

    if not position_guesses:
        return "other"

    # Tagline heuristic: not any of the above, short-ish, roughly centered,
    # upper/mid zone — promotional text.
    y_center = sum(p[1] for p in box.bbox) / 4
    y_center_frac = y_center / image_h
    x_center = sum(p[0] for p in box.bbox) / 4
    x_center_frac = x_center / image_w
    word_count = len(words)
    is_centered = 0.30 < x_center_frac < 0.70
    is_upper_mid = 0.05 < y_center_frac < 0.65
    is_short = word_count <= 8
    if is_centered and is_upper_mid and is_short:
        return "tagline"

    # Billing: dense small bottom-zone text — only classify as billing
    # when the box is unambiguously in the bottom region.
    if y_center_frac > 0.85:
        return "billing"

    return "other"


def evaluate_custom_text_profile(
    significant_residual: Sequence[OCRTextBox],
    *,
    allow_map: dict[str, bool],
    max_residual_boxes: int,
    max_residual_area_fraction: float,
    image_width: int,
    image_height: int,
    image_area: float,
    title_box: _DetectedBox | None,
    title_tokens: set[str],
    director_tokens: set[str],
    studio_tokens: set[str] | None = None,
    tagline_text: str | None = None,
    billing_band_ids: set[int] | None = None,
    billing_band_keys: set[tuple[str, BoundingBox]] | None = None,
    season_number: int | None = None,
    season_number_ids: set[tuple[str, BoundingBox]] | None = None,
    season_title_ids: set[tuple[str, BoundingBox]] | None = None,
    season_edition_ids: set[tuple[str, BoundingBox]] | None = None,
    classify_format: bool = False,
    short_mark_only: Collection[tuple[str, BoundingBox]] = frozenset(),
    rules: _DecidingRules = _NO_RULES,
) -> _CustomTextDecision:
    """Deterministically evaluate classified residual boxes against a resolved profile.

    A box of ``short_mark_only`` counts for nothing but the studio mark in it, and with other
    words beside the mark ("HBO MAX") its class is a guess from its place. So a profile that
    allows the studio allows it, whatever that class; the class stays what it is."""
    allowed: list[OCRTextBox] = []
    denied: list[OCRTextBox] = []
    categories: dict[tuple[str, BoundingBox], str] = {}
    for box in significant_residual:
        source = _DetectedBox(
            text=box.text,
            confidence=box.confidence,
            bbox=box.bbox,
            geometry_valid=box.geometry_valid,
        )
        category = classify_text_box(
            source,
            image_w=image_width,
            image_h=image_height,
            title_box=title_box,
            title_tokens=title_tokens,
            director_tokens=director_tokens,
            studio_tokens=studio_tokens,
            tagline_text=tagline_text,
            billing_band_ids=billing_band_ids,
            billing_band_keys=billing_band_keys,
            season_number=season_number,
            season_number_ids=season_number_ids,
            season_title_ids=season_title_ids,
            season_edition_ids=season_edition_ids,
            classify_format=classify_format,
            rules=rules,
        )
        key = (_normalise(box.text), box.bbox)
        categories[key] = category
        allows = allow_map.get(category, False) or (
            key in short_mark_only and allow_map.get("studio", False)
        )
        (allowed if allows else denied).append(box)

    denominator = image_area if image_area > 0 else 1.0
    allowed_area = sum(box.area for box in allowed) / denominator
    denied_area = sum(box.area for box in denied) / denominator
    return _CustomTextDecision(
        accepted=(len(denied) <= max_residual_boxes and denied_area <= max_residual_area_fraction),
        allowed_boxes=tuple(allowed),
        denied_boxes=tuple(denied),
        categories=categories,
        allowed_area_fraction=allowed_area,
        denied_area_fraction=denied_area,
    )


def _missing_required(
    required: Sequence[str],
    *,
    read: Mapping[tuple[str, BoundingBox], str],
    quiet: Sequence[OCRTextBox],
    image_width: int,
    image_height: int,
    title_box: _DetectedBox | None,
    title_tokens: set[str],
    director_tokens: set[str],
    studio_tokens: set[str] | None,
    tagline_text: str | None,
    billing_band_keys: set[tuple[str, BoundingBox]] | None,
    season_number: int | None,
    season_number_ids: set[tuple[str, BoundingBox]] | None,
    season_title_ids: set[tuple[str, BoundingBox]] | None,
    season_edition_ids: set[tuple[str, BoundingBox]] | None,
    rules: _DecidingRules = _NO_RULES,
) -> list[str]:
    """The required elements (other than the title) no leftover box was read as.

    ``read`` holds the significant leftover boxes' classes, which count whatever they are.
    The leftover boxes under the significance filter (``quiet``) are classified too, without
    the position guesses, and count only by :data:`PRESENCE_BY_PATTERN`."""
    present = set(read.values())
    for box in quiet:
        category = classify_text_box(
            _DetectedBox(
                text=box.text,
                confidence=box.confidence,
                bbox=box.bbox,
                geometry_valid=box.geometry_valid,
            ),
            image_w=image_width,
            image_h=image_height,
            title_box=title_box,
            title_tokens=title_tokens,
            director_tokens=director_tokens,
            studio_tokens=studio_tokens,
            tagline_text=tagline_text,
            billing_band_keys=billing_band_keys,
            season_number=season_number,
            season_number_ids=season_number_ids,
            season_title_ids=season_title_ids,
            season_edition_ids=season_edition_ids,
            classify_format=True,
            position_guesses=False,
            rules=rules,
        )
        if category in PRESENCE_BY_PATTERN:
            present.add(category)
    return [element for element in required if element not in present]


def _as_bbox(
    polygon: np.ndarray,
    *,
    scale: float = 1.0,
    y_offset: float = 0.0,
) -> BoundingBox:
    points = np.asarray(polygon, dtype=np.float32).reshape(4, 2)
    points[:, 0] /= scale
    points[:, 1] = points[:, 1] / scale + y_offset
    return tuple((float(x), float(y)) for x, y in points)  # type: ignore[return-value]


def _detect_boxes(
    ocr: object,
    image: np.ndarray,
    confidence: float,
    *,
    scale: float = 1.0,
    y_offset: float = 0.0,
) -> list[_DetectedBox]:
    try:
        import paddle
    except ModuleNotFoundError:
        paddle = None

    grad_context = paddle.no_grad() if paddle is not None else nullcontext()
    with grad_context:
        result = ocr.predict(image)
    if not result:
        return []
    height, width = image.shape[0], image.shape[1]
    first = result[0]
    texts = first.get("rec_texts", [])
    scores = first.get("rec_scores", [])
    polygons = first.get("rec_polys", [])
    boxes: list[_DetectedBox] = []
    for text, score, polygon in zip(texts, scores, polygons, strict=False):
        if float(score) < confidence:
            continue
        # Vertical-textline reads come back with coordinates in a rotated
        # frame — outside the analyzed image. The text itself is real
        # (vertical titles are only readable through this pathway) but the
        # geometry is unusable for size/position decisions.
        points = np.asarray(polygon, dtype=np.float32).reshape(-1, 2)
        geometry_valid = bool(
            points[:, 0].min() >= -2
            and points[:, 0].max() <= width + 2
            and points[:, 1].min() >= -2
            and points[:, 1].max() <= height + 2
        )
        boxes.append(
            _DetectedBox(
                text=str(text),
                confidence=float(score),
                bbox=_as_bbox(polygon, scale=scale, y_offset=y_offset),
                geometry_valid=geometry_valid,
            )
        )
    return boxes


def _bbox_iou(left: BoundingBox, right: BoundingBox) -> float:
    lx1, lx2 = min(p[0] for p in left), max(p[0] for p in left)
    ly1, ly2 = min(p[1] for p in left), max(p[1] for p in left)
    rx1, rx2 = min(p[0] for p in right), max(p[0] for p in right)
    ry1, ry2 = min(p[1] for p in right), max(p[1] for p in right)
    ix1, iy1 = max(lx1, rx1), max(ly1, ry1)
    ix2, iy2 = min(lx2, rx2), min(ly2, ry2)
    intersection = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (lx2 - lx1) * (ly2 - ly1) + (rx2 - rx1) * (ry2 - ry1) - intersection
    return intersection / union if union > 0 else 0.0


def _dedupe_boxes(boxes: list[_DetectedBox]) -> list[_DetectedBox]:
    kept: list[_DetectedBox] = []
    for candidate in sorted(boxes, key=lambda box: box.confidence, reverse=True):
        normalized = _normalise(candidate.text)
        duplicate = any(
            normalized == _normalise(existing.text)
            and _bbox_iou(candidate.bbox, existing.bbox) >= 0.5
            for existing in kept
        )
        if not duplicate:
            kept.append(candidate)
    return kept


def _matches_allowed(text: str, allowed_tokens: set[str]) -> bool:
    words = set(_normalise(text).split())
    if not words:
        return False
    for word in words:
        if _word_matches_token(word, allowed_tokens):
            continue
        return False
    return True


def _word_matches_token(word: str, allowed_tokens: set[str]) -> bool:
    """Return True if *word* is explainable by any token in *allowed_tokens*.

    Checks (in order):
    1. Exact match
    2. Fuzzy similarity ≥ OCR_FUZZY_CUTOFF (catches garbled reads like "latef")
    3. A title token is a substring of the word (e.g. "reloaded" inside "thereloaded")
    4. The word is a substring of a title token (e.g. "redem" inside "redemption")
    """
    if word in allowed_tokens:
        return True
    cutoff = pipeline_settings.OCR_FUZZY_CUTOFF
    if difflib.get_close_matches(word, allowed_tokens, n=1, cutoff=cutoff):
        return True
    if any(token in word for token in allowed_tokens if len(token) >= 3):
        return True
    return any(word in token for token in allowed_tokens if len(word) >= 3)


def _contains_director_tokens(text: str, director_tokens: set[str]) -> bool:
    words = _normalise(text).split()
    if not words or not director_tokens:
        return False
    tokens = {token for token in director_tokens if len(token) > 2} or set(director_tokens)
    matched = sum(
        1 for token in tokens if any(_word_matches_token(word, {token}) for word in words)
    )
    required = max(1, (len(tokens) + 1) // 2)
    return len(words) <= len(tokens) + 5 and matched >= required


def _is_significant_residual_word(word: str, allowed_tokens: set[str]) -> bool:
    """Return True if *word* is unambiguously non-title and long enough to matter.

    A word must be ≥ 4 characters AND not composed solely of digits to be
    considered significant.  Pure-digit strings (catalog numbers, years, VHS
    labels) are noise, not promotional text.
    """
    if _word_matches_token(word, allowed_tokens):
        return False
    return len(word) >= 4 and not word.isdigit()


def _has_short_mark(
    box: _DetectedBox | OCRTextBox, words: set[str], allowed_tokens: set[str]
) -> bool:
    """Whether a leftover box holds a studio mark the word rule is too long for
    (OCR_SHORT_STUDIO_MARKS): one of them as a whole word, read surely, and not a word of
    ``allowed_tokens``. ``words`` are the box's own, normalised."""
    return box.confidence >= _SHORT_MARK_MIN_CONFIDENCE and bool(
        words & SHORT_STUDIO_MARKS - allowed_tokens
    )


def _bbox_center_distance(b1: BoundingBox, b2: BoundingBox) -> float:
    """Euclidean distance (pixels) between the centres of two bounding boxes."""
    c1x = sum(p[0] for p in b1) / 4
    c1y = sum(p[1] for p in b1) / 4
    c2x = sum(p[0] for p in b2) / 4
    c2y = sum(p[1] for p in b2) / 4
    return ((c1x - c2x) ** 2 + (c1y - c2y) ** 2) ** 0.5


def _title_likeness(letters: str, title: str) -> float:
    """How well a box's letters lie on some stretch of the title's, both as
    :func:`_compact_text` gives them: 1.0 is a piece of the title."""
    if not letters or not title:
        return 0.0
    if letters in title:
        return 1.0
    best = 0.0
    for size in range(
        max(1, len(letters) - _LETTERING_LENGTH_SLACK), len(letters) + _LETTERING_LENGTH_SLACK + 1
    ):
        for start in range(max(1, len(title) - size + 1)):
            stretch = title[start : start + size]
            likeness = difflib.SequenceMatcher(None, letters, stretch, autojunk=False).ratio()
            best = max(best, likeness)
    return best


def _is_title_lettering(box: _DetectedBox | OCRTextBox, title: str) -> bool:
    """Whether a big leftover box is the title's own lettering, in pieces or misread
    (OCR_BIG_TITLE_LETTERING_RULE). ``title`` is the title's letters
    (``_DecidingRules.title_letters``)."""
    letters = _compact_text(box.text)
    if len(letters) >= _LETTERING_MIN_PIECE and letters in title:
        return True
    return (
        len(letters) >= _LETTERING_NEAR_MIN_CHARACTERS
        and box.confidence < _LETTERING_PRINT_CONFIDENCE
        and _title_likeness(letters, title) >= _LETTERING_MIN_LIKENESS
    )


def _residual_significance(
    box: _DetectedBox | OCRTextBox,
    *,
    title_box: _DetectedBox | None,
    min_big_area: float,
    min_big_width: float,
    prox: float,
    all_tokens: set[str],
    rules: _DecidingRules = _NO_RULES,
) -> tuple[bool, str | None, bool]:
    """Decide whether one residual (non-title) box is "significant" text.

    Returns ``(is_significant, reason, proximity_discounted)`` where reason is
    ``big_area`` / ``big_width`` / ``word_level`` / ``studio_mark`` / ``None``. This is
    the single source of truth for the residual-significance rule — used both by the
    live gate decision and by the OCR trace builder so they can never drift.
    """
    xs = [p[0] for p in box.bbox]
    area = _polygon_area(box.bbox)
    # A lone glyph is title/design typography, never a promotional text block, so
    # it must not be "significant" on size alone — this is what spaced titles
    # ("A L I E N", "R U N") shed when a stray letter escapes the title band.
    # Multi-char garble ("mm" from "70MM", "4K") stays subject to the geometry
    # rule so genuine format/junk text is still caught.
    box_is_big = (
        len(_compact_text(box.text)) >= 2
        and box.geometry_valid
        and box.confidence >= pipeline_settings.OCR_CONFIDENCE_THRESHOLD
        and (area >= min_big_area or (max(xs) - min(xs)) >= min_big_width)
    )
    # The title's own lettering is not other text for its size; its words are still looked at.
    if box_is_big and not (rules.title_letters and _is_title_lettering(box, rules.title_letters)):
        return True, ("big_area" if area >= min_big_area else "big_width"), False
    discounted = (
        title_box is not None
        and _bbox_center_distance(box.bbox, title_box.bbox) <= prox
        and not (rules.confident_near_title and box.confidence >= _NEAR_TITLE_GARBLE_BELOW)
    )
    words_in_box = _normalise(box.text).split()
    # A studio mark is not excused for being like a title word ("ROVIO" is near "movie").
    marks = (
        rules.studio_marks - all_tokens if _is_studio_mark(box, rules.studio_marks) else frozenset()
    )
    if not discounted and any(
        _is_significant_residual_word(w, set() if w in marks else all_tokens) for w in words_in_box
    ):
        return True, "word_level", False
    if rules.short_marks and _has_short_mark(box, set(words_in_box), all_tokens):
        return True, "studio_mark", False
    return False, None, discounted


def _build_detected_boxes_trace(
    boxes: list[_DetectedBox],
    *,
    title_box: _DetectedBox | None,
    title_evidence: dict[int, _TitleEvidence],
    all_tokens: set[str],
    title_tokens: set[str],
    director_tokens: set[str],
    studio_tokens: set[str] | None,
    tagline_text: str | None,
    billing_band_ids: set[int] | None,
    season_number: int | None,
    season_number_ids: set[tuple[str, BoundingBox]] | None,
    season_title_ids: set[tuple[str, BoundingBox]] | None,
    season_edition_ids: set[tuple[str, BoundingBox]] | None,
    season_semantic_evidence: dict[tuple[str, BoundingBox], _SemanticEvidence] | None,
    rejection_box_keys: set[tuple[str, BoundingBox]],
    image_width: int,
    image_height: int,
    min_big_area: float,
    min_big_width: float,
    prox: float,
    pass_by_id: dict[int, str],
    classify_format: bool = False,
    allowed_extra: set[int] | None = None,
    rules: _DecidingRules = _NO_RULES,
) -> list[dict]:
    """Per-box trace: what OCR read, how it was classified, and the significance
    decision for residual boxes. Read-only — never changes the gate outcome."""
    out: list[dict] = []
    for box in boxes:
        semantic = (season_semantic_evidence or {}).get((_normalise(box.text), box.bbox))
        evidence = title_evidence.get(id(box))
        is_title = evidence is not None
        is_residual = not is_title
        category = (
            "title"
            if is_title
            else classify_text_box(
                box,
                image_w=image_width,
                image_h=image_height,
                title_box=title_box,
                title_tokens=title_tokens,
                director_tokens=director_tokens,
                studio_tokens=studio_tokens,
                tagline_text=tagline_text,
                billing_band_ids=billing_band_ids,
                season_number=season_number,
                season_number_ids=season_number_ids,
                season_title_ids=season_title_ids,
                season_edition_ids=season_edition_ids,
                classify_format=classify_format,
                rules=rules,
            )
        )
        if is_residual:
            is_sig, sig_reason, discounted = _residual_significance(
                box,
                title_box=title_box,
                min_big_area=min_big_area,
                min_big_width=min_big_width,
                prox=prox,
                all_tokens=all_tokens,
                rules=rules,
            )
        else:
            is_sig, sig_reason, discounted = False, None, False
        out.append(
            {
                "text": box.text,
                "confidence": float(box.confidence),
                "bbox": [[float(x), float(y)] for x, y in box.bbox],
                "area": _polygon_area(box.bbox),
                "geometry_valid": bool(box.geometry_valid),
                "pass": pass_by_id.get(id(box), "full"),
                "category": category,
                "semantic_source": semantic.source if semantic else None,
                "semantic_span_text": semantic.span_text if semantic else None,
                "is_title": is_title,
                "is_title_fragment": bool(evidence and evidence.is_fragment),
                "title_match_source": evidence.source if evidence else None,
                "title_group_text": evidence.group_text if evidence else None,
                "is_residual": is_residual,
                "is_significant": is_sig,
                "counts_toward_rejection": is_sig
                and (_normalise(box.text), box.bbox) in rejection_box_keys,
                "significant_reason": sig_reason,
                "proximity_discounted": discounted,
                # Only when the movie has additional allowed text, so every other trace is
                # what it was before it existed.
                **(
                    {"is_allowed_extra": id(box) in allowed_extra}
                    if allowed_extra is not None
                    else {}
                ),
            }
        )
    return out


def _enhance_contrast(image: np.ndarray) -> np.ndarray:
    """Return a contrast-boosted copy of *image* to help OCR find low-contrast text."""
    from PIL import ImageEnhance

    return np.asarray(ImageEnhance.Contrast(Image.fromarray(image)).enhance(2.0))


def _title_match_score(text: str, title_tokens: set[str]) -> float:
    # Each word once, in reading order: a sum of floats taken in a set's order could differ
    # in its last digit from one process to the next.
    words = list(dict.fromkeys(_normalise(text).split()))
    if not words:
        return 0.0
    scores = []
    for word in words:
        scores.append(
            max(
                (difflib.SequenceMatcher(None, word, token).ratio() for token in title_tokens),
                default=0.0,
            )
        )
    return sum(scores) / len(scores)


def _profile_settings_fingerprint(profile: dict | None) -> str | None:
    if not profile:
        return None
    canonical = json.dumps(profile, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _init_worker(
    title_tokens: set[str],
    director_tokens: set[str],
    title_text: str = "",
) -> None:
    global _worker_ocr, _worker_title_text, _worker_title_tokens, _worker_director_tokens
    _worker_title_text = _normalise(title_text) if title_text else " ".join(sorted(title_tokens))
    _worker_title_tokens = title_tokens
    _worker_director_tokens = director_tokens
    # Idempotent on the model load: the taste trainer re-initializes the
    # tokens once per exemplar (every poster has a different title) and must
    # not reload PaddleOCR 430 times. Workers only ever call this once.
    if _worker_ocr is None:
        _worker_ocr = _load_ocr(_worker_device)


def _stop_quietly_on_sigterm() -> None:
    """Let SIGTERM end this process as it does by default.

    Importing PaddlePaddle installs C++ signal handlers. On SIGTERM (a worker stopped on a
    cancel or after a shutdown that timed out) its handler prints a "Termination signal"
    traceback, though nothing failed. Paddle's handlers for crash signals stay.
    """
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


def _exit_worker(result_queue: Any, exit_code: int) -> NoReturn:
    """Flush pending messages without invoking Paddle's native destructors."""
    result_queue.close()
    result_queue.join_thread()
    os._exit(exit_code)


def _worker_main(
    task_queue: Any,
    result_queue: Any,
    title_tokens: set[str],
    director_tokens: set[str],
    omp_threads: int = 0,
    paddle_device: str | None = None,
    log_level: int = logging.WARNING,
) -> NoReturn:
    global _worker_device
    # A new process has no logging of its own: without this a warning is a bare line.
    setup_logging(level=logging.getLevelName(max(log_level, logging.WARNING)))
    logging.captureWarnings(True)
    # The spawning process's backend decides the device; this process never resolves one.
    _worker_device = paddle_device
    # Grow GPU memory on demand instead of pre-reserving most of the card, so
    # OCR workers can start even when other GPU jobs are resident (set before
    # paddle is imported in this spawned process).
    os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
    if omp_threads > 0:
        # Must be set before paddle is imported: workers x threads ~= cores,
        # otherwise every worker spawns one thread per core and they thrash.
        os.environ.setdefault("OMP_NUM_THREADS", str(omp_threads))
        os.environ.setdefault("OPENBLAS_NUM_THREADS", str(omp_threads))
    try:
        _init_worker(title_tokens, director_tokens)
    except BaseException as exc:
        result_queue.put(
            (
                _WORKER_INIT_ERROR,
                os.getpid(),
                f"{type(exc).__name__}: {with_detail(exc)}",
            )
        )
        task_queue.cancel_join_thread()
        _exit_worker(result_queue, 1)

    _stop_quietly_on_sigterm()
    result_queue.put((_WORKER_READY, os.getpid(), None))
    while True:
        task = task_queue.get()
        if task is None:
            break
        task_extras: dict | None = None
        if len(task) == 6:
            (
                index,
                path_string,
                task_title_text,
                task_title_tokens,
                task_director_tokens,
                task_extras,
            ) = task
        elif len(task) == 5:
            index, path_string, task_title_text, task_title_tokens, task_director_tokens = task
        else:
            index, path_string, task_title_tokens, task_director_tokens = task
            task_title_text = " ".join(sorted(task_title_tokens))
        result_queue.put(
            (
                _WORKER_RESULT,
                index,
                _process_image(
                    path_string,
                    task_title_tokens,
                    task_director_tokens,
                    title_text=task_title_text,
                    extras=task_extras,
                ),
            )
        )

    task_queue.cancel_join_thread()
    _exit_worker(result_queue, 0)


READING_VERSION = 1
"""The shape of :meth:`TextReading.to_json`."""


@dataclass(frozen=True)
class GateContext:
    """One movie's inputs to the text gate that do not depend on its text policy: the title
    and director tokens, the title as text, the studios, TMDB's tagline, and the season.

    ``folded`` is the same movie with its letters folded (OCR_FOLD_RESCUE), when that gives
    other words: the ones here are normalised already ("Fede Álvarez" is "fede" and
    "lvarez"), so they cannot be folded afterwards.

    ``title_aliases`` are the movie's other titles that count (OCR_TITLE_ALIASES). Only the
    deciding step looks at them, never the reader."""

    title_tokens: set[str]
    director_tokens: set[str]
    title_text: str
    studio_tokens: set[str]
    tagline_text: str | None
    season_number: int | None
    season_title_text: str | None
    folded: GateContext | None = None
    title_aliases: tuple[TitleAlias, ...] = ()


def gate_context(
    title_tokens: set[str] | None,
    director_tokens: set[str] | None,
    title_text: str | None,
    extras: dict | None,
) -> GateContext:
    """The gate's movie context from a task's arguments; tokens left out fall back to the
    worker's own (the single-movie and test path)."""
    studio_tokens: set[str] = set((extras or {}).get("studio_tokens") or ())
    tagline_text = (extras or {}).get("tagline") or None
    raw_season_number = (extras or {}).get("season_number")
    season_number = raw_season_number if isinstance(raw_season_number, int) else None
    season_title_text = (extras or {}).get("season_title") or None
    using_worker_title_text = title_tokens is None
    if title_tokens is None:
        title_tokens = _worker_title_tokens
    if director_tokens is None:
        director_tokens = _worker_director_tokens
    if title_text is None:
        title_text = (
            _worker_title_text if using_worker_title_text else " ".join(sorted(title_tokens))
        )
    title_text = _normalise(title_text) if title_text else " ".join(sorted(title_tokens))
    return GateContext(
        title_tokens=set(title_tokens),
        director_tokens=set(director_tokens),
        title_text=title_text,
        studio_tokens=studio_tokens,
        tagline_text=tagline_text,
        season_number=season_number,
        season_title_text=season_title_text,
        folded=(extras or {}).get("folded") or None,
        title_aliases=tuple((extras or {}).get("title_aliases") or ()),
    )


@dataclass
class TextReading:
    """What the reader read on one poster, before any decision: every box it kept, in
    order, with the pass that read it; the image's size; the passes that ran; and how the
    contrast retry, the title recovery, and the smaller-copy retry went. JSON-native through
    :meth:`to_json`, so a run can keep it and the gate can decide again from it alone."""

    image_width: int
    image_height: int
    boxes: list[_DetectedBox]
    passes: list[str]
    passes_run: list[str]
    retry_triggered: bool = False
    title_recovery_triggered: bool = False
    title_recovery_recovered: bool = False
    title_recovery_error: str | None = None
    small_copy_triggered: bool = False
    small_copy_recovered: bool = False
    small_copy_error: str | None = None

    def to_json(self) -> dict:
        return {
            "version": READING_VERSION,
            "size": [self.image_width, self.image_height],
            "boxes": [
                [
                    box.text,
                    float(box.confidence),
                    [[float(x), float(y)] for x, y in box.bbox],
                    bool(box.geometry_valid),
                    pass_name,
                ]
                for box, pass_name in zip(self.boxes, self.passes, strict=True)
            ],
            "passes_run": list(self.passes_run),
            "retry": self.retry_triggered,
            "title_recovery": [
                self.title_recovery_triggered,
                self.title_recovery_recovered,
                self.title_recovery_error,
            ],
            "small_copy": [
                self.small_copy_triggered,
                self.small_copy_recovered,
                self.small_copy_error,
            ],
        }

    @classmethod
    def from_json(cls, value: dict) -> TextReading:
        """A reading from :meth:`to_json`. Raises ``ValueError`` for anything else."""
        try:
            if value["version"] != READING_VERSION:
                raise ValueError(f"reading version {value['version']!r} is not known")
            width, height = (int(n) for n in value["size"])
            boxes: list[_DetectedBox] = []
            passes: list[str] = []
            for text, confidence, polygon, geometry_valid, pass_name in value["boxes"]:
                boxes.append(
                    _DetectedBox(
                        text=str(text),
                        confidence=float(confidence),
                        bbox=tuple((float(x), float(y)) for x, y in polygon),  # type: ignore[arg-type]
                        geometry_valid=bool(geometry_valid),
                    )
                )
                passes.append(str(pass_name))
            recovery = value["title_recovery"]
            small = value["small_copy"]
            return cls(
                image_width=width,
                image_height=height,
                boxes=boxes,
                passes=passes,
                passes_run=[str(p) for p in value["passes_run"]],
                retry_triggered=bool(value["retry"]),
                title_recovery_triggered=bool(recovery[0]),
                title_recovery_recovered=bool(recovery[1]),
                title_recovery_error=recovery[2],
                small_copy_triggered=bool(small[0]),
                small_copy_recovered=bool(small[1]),
                small_copy_error=small[2],
            )
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError(f"the reading is malformed: {exc}") from exc


@dataclass
class _TextState:
    """The leftover-box state of one set of boxes (see :func:`_text_state`)."""

    season_semantic_evidence: dict[tuple[str, BoundingBox], _SemanticEvidence]
    season_number_ids: set[tuple[str, BoundingBox]]
    season_title_ids: set[tuple[str, BoundingBox]]
    season_edition_ids: set[tuple[str, BoundingBox]]
    title_evidence: dict[int, _TitleEvidence]
    title_box: _DetectedBox | None
    residual: list[OCRTextBox]
    significant_residual: list[OCRTextBox]
    significant_area_fraction: float
    billing_band_ids: set[int]
    short_mark_only: set[tuple[str, BoundingBox]]
    """The significant boxes that count only through a short studio mark they hold."""


def _text_state(
    boxes: list[_DetectedBox],
    context: GateContext,
    *,
    image_width: int,
    image_height: int,
    title_pieces: dict[int, _TitleEvidence] | None = None,
    second_reads: set[int] | frozenset[int] = frozenset(),
    allowed_extra: set[int] | frozenset[int] = frozenset(),
    rules: _DecidingRules = _NO_RULES,
) -> _TextState:
    """Which boxes are the title, which are left over, and which of those are significant.

    ``title_pieces`` (rule B) add title evidence; ``second_reads`` (rule C) and boxes the
    movie's additional allowed text covers (``allowed_extra``) stay leftover boxes but never
    count as significant. The reader calls this with none of them and :func:`_reader_rules`, to
    decide its extra passes on what it read alone; the deciding step with all of them.
    """
    title_tokens = context.title_tokens
    title_text = context.title_text
    season_number = context.season_number
    season_title_text = context.season_title_text
    image_area = float(image_height * image_width)
    min_big_area = pipeline_settings.OCR_RESIDUAL_SIGNIFICANT_AREA_FRACTION * image_area
    min_big_width = pipeline_settings.OCR_RESIDUAL_SIGNIFICANT_WIDTH_FRACTION * image_width
    prox = pipeline_settings.OCR_TITLE_PROXIMITY_PIXELS
    title_pieces = title_pieces or {}

    season_semantic_evidence = _season_semantic_evidence(
        boxes,
        image_width=image_width,
        image_height=image_height,
        season_number=season_number,
        season_title=season_title_text,
    )
    season_number_ids = {
        key for key, value in season_semantic_evidence.items() if value.category == "season"
    }
    season_title_ids = {
        key for key, value in season_semantic_evidence.items() if value.category == "season_title"
    }
    season_edition_ids = {
        key for key, value in season_semantic_evidence.items() if value.category == "season_edition"
    }
    title_evidence = _find_title_evidence(
        boxes,
        title_text=title_text or "",
        title_tokens=title_tokens,
        image_width=image_width,
        image_height=image_height,
        rules=rules,
    )
    for box_id, piece in title_pieces.items():
        title_evidence.setdefault(box_id, piece)
    billing_band_ids = _detect_top_billing_bands(
        boxes,
        image_width=image_width,
        image_height=image_height,
    )
    title_boxes = [box for box in boxes if id(box) in title_evidence]
    title_box = _synthetic_title_box(
        title_boxes,
        fallback_text=title_text or " ".join(sorted(title_tokens)),
    )
    all_tokens = _excused_tokens(context, rules)
    leftover = [box for box in boxes if id(box) not in title_evidence]
    residual = [
        OCRTextBox(
            text=box.text,
            confidence=box.confidence,
            bbox=box.bbox,
            area=_polygon_area(box.bbox),
            geometry_valid=box.geometry_valid,
        )
        for box in leftover
    ]

    # RC-2 + RC-3 + RC-4 fix: evaluate significance at the *word* level, not
    # the box level.  A box that mixes title words with noise fragments (e.g.
    # "1917 ll6l") used to fail the box-level _matches_allowed check entirely,
    # causing the title words inside to trigger significant_residual.  Now:
    #   • title-evidence fragments are removed from residuals first
    #   • each residual word is individually classified against tokens
    #   • pure-digit strings (catalog numbers, scan labels) are not significant
    #   • SMALL boxes whose centre lies within OCR_TITLE_PROXIMITY_PIXELS of
    #     the title bbox are treated as OCR fragments of the title and skipped
    #   • a box past the geometry thresholds (area/width fraction) is
    #     significant no matter what the recognizer read out of it — garbled
    #     reads of big text ("70MM" -> "mm") must not slip the word rule
    # Geometry significance only trusts confident, geometrically valid
    # detections: the low-confidence strip passes (0.50-0.65) routinely
    # hallucinate big boxes on imagery (truck grilles, ferns), and rotated-frame
    # vertical reads shed garbled title-edge fragments at high confidence — both
    # must stay subject to the word rule. Small artifacts within
    # OCR_TITLE_PROXIMITY_PIXELS of the title are discounted as title noise. The
    # rule lives in _residual_significance (shared with the trace builder).
    significant_residual: list[OCRTextBox] = []
    short_mark_only: set[tuple[str, BoundingBox]] = set()
    for detected, box in zip(leftover, residual, strict=True):
        if id(detected) in second_reads or id(detected) in allowed_extra:
            continue
        significant, reason, _ = _residual_significance(
            box,
            title_box=title_box,
            min_big_area=min_big_area,
            min_big_width=min_big_width,
            prox=prox,
            all_tokens=all_tokens,
            rules=rules,
        )
        if significant:
            significant_residual.append(box)
        if reason == "studio_mark":
            short_mark_only.add((_normalise(box.text), box.bbox))
    significant_area_fraction = (
        sum(box.area for box in significant_residual) / image_area if image_area > 0 else 0.0
    )
    return _TextState(
        season_semantic_evidence=season_semantic_evidence,
        season_number_ids=season_number_ids,
        season_title_ids=season_title_ids,
        season_edition_ids=season_edition_ids,
        title_evidence=title_evidence,
        title_box=title_box,
        residual=residual,
        significant_residual=significant_residual,
        significant_area_fraction=significant_area_fraction,
        billing_band_ids=billing_band_ids,
        short_mark_only=short_mark_only,
    )


def _excused_tokens(context: GateContext, rules: _DecidingRules) -> set[str]:
    """The words the word rule lets a leftover box hold: the title's, and the director's
    unless they count (OCR_DIRECTOR_WORDS_COUNT)."""
    if rules.director_words:
        return context.title_tokens
    return context.title_tokens | context.director_tokens


def _format_words(
    text: str,
    title_tokens: set[str] | frozenset[str] = frozenset(),
    rules: _DecidingRules = _NO_RULES,
) -> set[str]:
    """The words of ``text`` (normalised) that are format marks (``FORMAT_BLOCKLIST``). With
    OCR_FORMAT_WHOLE_MARKS "ray" is none by itself, because it filed every Ray Winstone poster
    under format marks (a "Blu-ray" still has its "blu"), and neither is a word of the
    title."""
    found = set(text.split()) & FORMAT_BLOCKLIST
    if rules.whole_format_marks:
        found -= {"ray"} | title_tokens
    return found


def _letters_and_digits(text: str) -> str:
    """``text`` folded and lower-cased with every letter and digit it holds, those of other
    scripts too (:func:`_compact_text` drops them: "KA中国" is "ka" there)."""
    return "".join(ch for ch in _fold_letters(text).lower() if ch.isalnum())


def _title_recovered(
    boxes: list[_DetectedBox], context: GateContext, *, image_width: int, image_height: int
) -> list[_DetectedBox]:
    """The boxes in which a recovery step (the title recovery, the smaller copies) found the
    title; none when it did not.

    With OCR_RECOVERY_SHORT_PIECE_RULE on, evidence that spells fewer than
    ``_RECOVERY_MIN_CHARACTERS`` characters, or than the title has, is the title only when it
    is believable alone: every box of it read at the full pass's confidence, and exactly a
    piece of the title.
    """
    evidence = _find_title_evidence(
        boxes,
        title_text=context.title_text or "",
        title_tokens=context.title_tokens,
        image_width=image_width,
        image_height=image_height,
        rules=_reader_rules(),
    )
    found = [box for box in boxes if id(box) in evidence]
    if not found or not pipeline_settings.OCR_RECOVERY_SHORT_PIECE_RULE:
        return found
    title = _letters_and_digits((context.folded or context).title_text or "")
    spelled = sum(len(_compact_text(_fold_letters(box.text))) for box in found)
    if spelled >= min(_RECOVERY_MIN_CHARACTERS, len(title)):
        return found
    for box in found:
        piece = _letters_and_digits(box.text)
        if box.confidence < pipeline_settings.OCR_CONFIDENCE_THRESHOLD:
            return []
        if not piece or piece not in title:
            return []
    return found


def read_poster(path: Path, context: GateContext) -> TextReading | OCRCandidateResult:
    """Read one poster: the reading step of the text gate (needs the worker's reader).

    The whole poster, then the two strips at twice their size, a contrast-boosted copy when
    nothing was read, the title recovery, and the smaller-copy retry. The two last run on
    what was read alone, never on a text policy: the title recovery when no title was
    found, no leftover box is significant, and no format word was read; the smaller-copy
    retry when no title was found and no format word was read. Under Title only with the
    code's default settings these are exactly the posters the gate used to read again (a
    poster it rejected as ``no_text`` or ``no_title``, or for any reason but a format word
    with no title found). Each keeps its own switch, and each keeps what it read only when it
    found the title (:func:`_title_recovered`). With OCR_SHORT_FIND_RULE on, a character or two
    is no title here either, so both also run for a poster on which nothing longer was found. A
    reader failure answers the gate's ``ocr_error`` result.
    """
    try:
        image = np.asarray(Image.open(path).convert("RGB"))
        height = image.shape[0]
        strip_rows = max(1, int(height * TOP_STRIP_FRACTION))
        full = _detect_boxes(
            _worker_ocr,
            image,
            pipeline_settings.OCR_CONFIDENCE_THRESHOLD,
        )
        top: list[_DetectedBox] = []
        bottom: list[_DetectedBox] = []
        if pipeline_settings.OCR_DETAIL_PASSES:
            # 2x upscale like the bottom strip: small header credits
            # ("CHRISTOPHER NOLAN'S") are routinely invisible at native w500.
            top_image = np.asarray(
                Image.fromarray(image[:strip_rows]).resize(
                    (image.shape[1] * 2, strip_rows * 2),
                    Image.Resampling.LANCZOS,
                )
            )
            top = _detect_boxes(
                _worker_ocr,
                top_image,
                pipeline_settings.OCR_STRIP_CONFIDENCE_THRESHOLD,
                scale=2.0,
            )
            bottom_image = np.asarray(
                Image.fromarray(image[height - strip_rows :]).resize(
                    (image.shape[1] * 2, strip_rows * 2),
                    Image.Resampling.LANCZOS,
                )
            )
            bottom = _detect_boxes(
                _worker_ocr,
                bottom_image,
                pipeline_settings.OCR_BOTTOM_CONFIDENCE_THRESHOLD,
                scale=2.0,
                y_offset=height - strip_rows,
            )
    except Exception as exc:
        logger.warning("OCR failed for %s: %s", path.name, exc)
        return OCRCandidateResult(path, False, "", f"ocr_error: {exc}", None)

    # Track which detection pass each surviving box came from (object identity
    # is preserved through _dedupe_boxes) so the trace can attribute every read.
    image_height, image_width = int(image.shape[0]), int(image.shape[1])
    pass_by_id: dict[int, str] = {}
    for _b in full:
        pass_by_id.setdefault(id(_b), "full")
    for _b in top:
        pass_by_id.setdefault(id(_b), "top")
    for _b in bottom:
        pass_by_id.setdefault(id(_b), "bottom")
    passes_run = ["full"] + (["top", "bottom"] if pipeline_settings.OCR_DETAIL_PASSES else [])
    retry_triggered = False

    boxes = _dedupe_boxes(full + top + bottom)
    detected_text = _normalise(" ".join(box.text for box in boxes))

    # RC-1 fix: before giving up, retry on a contrast-enhanced image.
    # Many stylized title fonts (embossed, low-contrast, metallic) are
    # invisible to the base model but emerge after a 2× contrast boost.
    if not detected_text and pipeline_settings.OCR_ENHANCE_RETRY:
        retry_triggered = True
        passes_run.append("enhance_retry")
        enhanced = _enhance_contrast(image)
        retry_boxes = _detect_boxes(
            _worker_ocr,
            enhanced,
            pipeline_settings.OCR_CONFIDENCE_THRESHOLD,
        )
        if retry_boxes:
            boxes = _dedupe_boxes(retry_boxes)
            for _b in boxes:
                pass_by_id[id(_b)] = "retry"
            detected_text = _normalise(" ".join(box.text for box in boxes))

    title_recovery_triggered = False
    title_recovery_recovered = False
    title_recovery_error: str | None = None
    small_copy_triggered = False
    small_copy_recovered = False
    small_copy_error: str | None = None

    def _state() -> _TextState:
        return _text_state(
            boxes,
            context,
            image_width=image_width,
            image_height=image_height,
            rules=_reader_rules(),
        )

    state = _state()
    if (
        pipeline_settings.OCR_TITLE_RECOVERY_ENABLED
        and state.title_box is None
        and not state.significant_residual
        and not _format_words(detected_text)
    ):
        title_recovery_triggered = True
        passes_run.append("title_recovery")
        try:
            enhanced = _enhance_contrast(image)
            recovery_image = np.asarray(
                Image.fromarray(enhanced).resize(
                    (image_width * 2, image_height * 2),
                    Image.Resampling.LANCZOS,
                )
            )
            recovery_boxes = _dedupe_boxes(
                _detect_boxes(
                    _worker_ocr,
                    recovery_image,
                    pipeline_settings.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD,
                    scale=2.0,
                )
            )
            recovered_title_boxes = _title_recovered(
                recovery_boxes, context, image_width=image_width, image_height=image_height
            )
            if recovered_title_boxes:
                title_recovery_recovered = True
                for box in recovered_title_boxes:
                    pass_by_id[id(box)] = "title_recovery"
                boxes = _dedupe_boxes(boxes + recovered_title_boxes)
                detected_text = _normalise(" ".join(box.text for box in boxes))
                state = _state()
        except Exception as exc:
            title_recovery_error = f"{type(exc).__name__}: {exc}"
            logger.warning("OCR title recovery failed for %s: %s", path.name, exc)

    # Rule A, the smaller-copy retry. Only a poster with no title found and no format word
    # gets these passes. What the copies read is kept only when it holds the title.
    if (
        pipeline_settings.OCR_SMALL_COPY_RETRY
        and state.title_box is None
        and not _format_words(detected_text)
    ):
        small_copy_triggered = True
        try:
            small_boxes: list[_DetectedBox] = []
            small_pass_by_id: dict[int, str] = {}
            for pass_name, fraction in _SMALL_COPY_PASSES:
                passes_run.append(pass_name)
                small_image = np.asarray(
                    Image.fromarray(image).resize(
                        (
                            max(1, round(image_width * fraction)),
                            max(1, round(image_height * fraction)),
                        ),
                        Image.Resampling.LANCZOS,
                    )
                )
                # Read at the title recovery's threshold: on the tuning half it found
                # more titles than the full pass's 0.75, and admitted no more other text.
                read = _detect_boxes(
                    _worker_ocr,
                    small_image,
                    pipeline_settings.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD,
                    scale=fraction,
                )
                for box in read:
                    small_pass_by_id[id(box)] = pass_name
                small_boxes.extend(read)
            merged = _dedupe_boxes(boxes + small_boxes)
            if _title_recovered(
                merged, context, image_width=image_width, image_height=image_height
            ):
                small_copy_recovered = True
                pass_by_id.update(small_pass_by_id)
                boxes = merged
                detected_text = _normalise(" ".join(box.text for box in boxes))
        except Exception as exc:
            small_copy_error = f"{type(exc).__name__}: {exc}"
            logger.warning("OCR smaller-copy retry failed for %s: %s", path.name, exc)

    return TextReading(
        image_width=image_width,
        image_height=image_height,
        boxes=list(boxes),
        passes=[pass_by_id.get(id(box), "full") for box in boxes],
        passes_run=passes_run,
        retry_triggered=retry_triggered,
        title_recovery_triggered=title_recovery_triggered,
        title_recovery_recovered=title_recovery_recovered,
        title_recovery_error=title_recovery_error,
        small_copy_triggered=small_copy_triggered,
        small_copy_recovered=small_copy_recovered,
        small_copy_error=small_copy_error,
    )


def allowed_extra_boxes(
    boxes: list[_DetectedBox], phrases: list[str] | tuple[str, ...]
) -> set[int]:
    """The boxes the movie's additional allowed text covers: every word of the box is a word
    of one allowed phrase, by the gate's own word matching (``_matches_allowed``, with
    ``OCR_FUZZY_CUTOFF``)."""
    token_sets = [set(_normalise(p).split()) for p in phrases]
    token_sets = [tokens for tokens in token_sets if tokens]
    if not token_sets:
        return set()
    return {
        id(box) for box in boxes if any(_matches_allowed(box.text, tokens) for tokens in token_sets)
    }


def decide_reading(
    path: Path,
    reading: TextReading,
    context: GateContext,
    extras: dict | None,
) -> OCRCandidateResult:
    """Decide one poster from its reading: the deciding step of the text gate.

    ``extras`` carries the text policy (the profile's gate payload, its id, name, and scope,
    and the movie's additional allowed text, ``extra_allowed``) as the task's extras do. It
    reads nothing: the live gate calls it on what :func:`read_poster` just read, a re-sort on
    what a run recorded.

    With OCR_TITLE_ALIASES a poster rejected under Title only is decided again with each of the
    movie's other titles, one at a time and never pooled, as if that title were additional
    allowed text: a leftover box counts for nothing when each of its words is a word of it. The
    library title must still be on the poster, whatever OCR_REQUIRE_TITLE says, and a poster
    accepted without the rule keeps its decision and its trace. Another title is refused when a
    box it covers holds a studio, format, or edition word that neither title has, also run
    together with other words, because the word match is loose ("4K" is near "4", and
    "THEATRICALCUT" holds a "the"). The first one that accepts wins.
    That title, not the library's, is then the one a big leftover box may be the lettering of
    (OCR_BIG_TITLE_LETTERING_RULE; ``title_tried`` in the extras of that decision).

    The rule itself moves no title box, but the title box of the poster it accepts can differ
    from the rejected decision's: with OCR_FOLD_RESCUE the look with folded letters may be the
    one that accepts, and with OCR_TITLE_PIECE_RULE a piece may have joined the title.
    """
    result = _decide_by_title(path, reading, context, extras)
    profile = (extras or {}).get("profile") or {}
    if (
        result.accepted
        or not pipeline_settings.OCR_TITLE_ALIASES
        or not context.title_aliases
        or profile.get("mode") != "title_only"
    ):
        return result
    own = [str(phrase) for phrase in (extras or {}).get("extra_allowed") or ()]
    for alias in context.title_aliases:
        again = _decide_by_title(
            path,
            reading,
            context,
            {**(extras or {}), "extra_allowed": [*own, alias.text], "title_tried": alias.text},
        )
        if not again.accepted or not (again.diagnostics or {}).get("title"):
            continue
        covered = _boxes_of_alias(reading.boxes, alias, own)
        if not _alias_covers_a_mark(reading.boxes, covered, alias, context):
            return _admitted_by_alias(again, reading.boxes, covered, alias)
    return result


def _boxes_of_alias(boxes: list[_DetectedBox], alias: TitleAlias, own: list[str]) -> set[int]:
    """The boxes one of the movie's other titles covers, in either look at the letters. A box
    the movie's own additional allowed text covers is the owner's word, not the alias's."""
    covered = allowed_extra_boxes(boxes, [alias.text]) - allowed_extra_boxes(boxes, own)
    with _folding_letters():
        return covered | (
            allowed_extra_boxes(boxes, [alias.text]) - allowed_extra_boxes(boxes, own)
        )


def _alias_covers_a_mark(
    boxes: list[_DetectedBox], covered: set[int], alias: TitleAlias, context: GateContext
) -> bool:
    """Whether a covered box holds a studio, format, or edition word of neither title, alone or
    run together with other words, or is surely a mark of the movie's own companies
    (OCR_STUDIO_MARK_NEVER_TITLE)."""
    titles = {*(context.folded or context).title_text.split(), *alias.text.split()}
    marks = (FORMAT_BLOCKLIST | STUDIO_KEYWORDS | SHORT_STUDIO_MARKS | EDITION_WORDS) - titles
    with _folding_letters():
        own = (
            _studio_marks(_folded_context(context))
            if pipeline_settings.OCR_STUDIO_MARK_NEVER_TITLE
            else frozenset()
        )
        return any(
            _is_studio_mark(box, own)
            or any(_holds_a_mark(word, marks, titles) for word in _normalise(box.text).split())
            for box in boxes
            if id(box) in covered
        )


def _holds_a_mark(word: str, marks: frozenset[str], titles: set[str]) -> bool:
    """Whether a word is one of ``marks`` or holds one ("HBOMAX"). Letters that belong to the
    words of ``titles`` are no mark: "FOXES" holds a "fox", "3DREAMS" a "3d". A misread title
    word may be taken for a mark, and then the poster stays rejected as it was."""
    if word in marks:
        return True
    ends = {0}  # where a run of whole title words from the start of the word may end
    for start in range(len(word)):
        if start in ends:
            ends |= {start + len(own) for own in titles if word.startswith(own, start)}
    if len(word) in ends:
        return False
    for mark in marks:
        rest = word
        for own in titles:
            if mark in own:
                rest = rest.replace(own, " ")
        if mark in rest:
            return True
    return False


def _admitted_by_alias(
    result: OCRCandidateResult, boxes: list[_DetectedBox], covered: set[int], alias: TitleAlias
) -> OCRCandidateResult:
    """The decision with each leftover box the alias covers naming it, as TMDB writes it."""
    diagnostics = dict(result.diagnostics or {})
    diagnostics["detected_boxes"] = [
        {**traced, "semantic_source": "title_alias", "semantic_span_text": alias.title}
        if id(box) in covered and traced["is_allowed_extra"] and not traced["is_title"]
        else traced
        for box, traced in zip(boxes, diagnostics["detected_boxes"], strict=True)
    ]
    diagnostics["title_alias"] = alias.title
    return replace(result, diagnostics=diagnostics)


def _decide_by_title(
    path: Path,
    reading: TextReading,
    context: GateContext,
    extras: dict | None,
) -> OCRCandidateResult:
    """One decision with the library title: the letters as read, then as OCR_FOLD_RESCUE has
    them.

    With that switch a poster this rejects is decided once more with its letters and the
    movie's folded to a-z, and that answer stands only when it accepts and the title it
    recognised is long enough. Only a rejected poster is looked at again: folding every
    poster lost title-only ones, because a full-width piece of a title ("ＥＮ") that nothing
    saw before began to count as other text.
    """
    result = _decide_as_read(path, reading, context, extras)
    if not pipeline_settings.OCR_FOLD_RESCUE:
        return result
    looked_again = not result.accepted and _folding_matters(reading, context, extras)
    rescued = False
    if looked_again:
        with _folding_letters():
            folded = _decide_as_read(path, reading, _folded_context(context), extras)
            title = (folded.diagnostics or {}).get("title") or {}
            letters = sum(ch.isalpha() for ch in _normalise(str(title.get("text") or "")))
        if folded.accepted and letters >= _FOLD_MIN_TITLE_LETTERS:
            result, rescued = folded, True
    return replace(
        result,
        diagnostics={
            **(result.diagnostics or {}),
            "fold_rescue": {"triggered": looked_again, "accepted": rescued},
        },
    )


def _folded_context(context: GateContext) -> GateContext:
    """The movie's context for a look with folded letters, its other titles included."""
    return replace(context.folded or context, title_aliases=context.title_aliases)


def _folding_matters(reading: TextReading, context: GateContext, extras: dict | None) -> bool:
    """Whether folding letters could change a decision: the movie's words, the text read, or
    the additional allowed text hold a letter outside plain ASCII."""
    return context.folded is not None or not all(
        str(text).isascii()
        for text in (
            *(box.text for box in reading.boxes),
            *((extras or {}).get("extra_allowed") or ()),
        )
    )


def _decide_as_read(
    path: Path,
    reading: TextReading,
    context: GateContext,
    extras: dict | None,
) -> OCRCandidateResult:
    """One decision from a reading, with the letters compared as :func:`_normalise` gives
    them. The title-piece rule (B) and the second-read rule (C) belong here."""
    profile: dict | None = (extras or {}).get("profile") or None
    profile_id = (extras or {}).get("profile_id")
    profile_name = (extras or {}).get("profile_name")
    profile_scope = (extras or {}).get("profile_scope")
    # A custom profile hands its rules; only then does the gate classify format marks,
    # skip the format rule when they are allowed, and check required elements.
    custom_rules = isinstance(profile, dict) and "rules" in profile
    extra_phrases = [str(p) for p in ((extras or {}).get("extra_allowed") or ()) if str(p).strip()]
    knobs = effective_gate_knobs(profile)
    rules = _deciding_rules(knobs, context, title_tried=(extras or {}).get("title_tried"))
    title_tokens = context.title_tokens
    director_tokens = context.director_tokens
    excused_tokens = _excused_tokens(context, rules)
    title_text = context.title_text
    studio_tokens = context.studio_tokens
    tagline_text = context.tagline_text
    season_number = context.season_number
    season_title_text = context.season_title_text
    image_width = reading.image_width
    image_height = reading.image_height
    image_area = float(image_height * image_width)
    min_big_area = pipeline_settings.OCR_RESIDUAL_SIGNIFICANT_AREA_FRACTION * image_area
    min_big_width = pipeline_settings.OCR_RESIDUAL_SIGNIFICANT_WIDTH_FRACTION * image_width
    prox = pipeline_settings.OCR_TITLE_PROXIMITY_PIXELS
    boxes = list(reading.boxes)
    pass_by_id: dict[int, str] = {
        id(box): pass_name for box, pass_name in zip(boxes, reading.passes, strict=True)
    }
    passes_run = list(reading.passes_run)
    retry_triggered = reading.retry_triggered
    detected_text = _normalise(" ".join(box.text for box in boxes))
    title_recovery_triggered = reading.title_recovery_triggered
    title_recovery_recovered = reading.title_recovery_recovered
    title_recovery_error = reading.title_recovery_error
    small_copy_triggered = reading.small_copy_triggered
    small_copy_recovered = reading.small_copy_recovered
    small_copy_error = reading.small_copy_error
    # Boxes the movie's additional allowed text covers: never significant, and their words
    # are left out of the format-word check. With no phrases this is empty and nothing
    # changes.
    allowed_extra = allowed_extra_boxes(boxes, extra_phrases)
    format_text = (
        _normalise(" ".join(box.text for box in boxes if id(box) not in allowed_extra))
        if allowed_extra
        else detected_text
    )

    title_piece_triggered = False
    season_number_ids: set[tuple[str, BoundingBox]] = set()
    season_title_ids: set[tuple[str, BoundingBox]] = set()
    season_edition_ids: set[tuple[str, BoundingBox]] = set()
    season_semantic_evidence: dict[tuple[str, BoundingBox], _SemanticEvidence] = {}
    short_mark_only: set[tuple[str, BoundingBox]] = set()
    rejection_box_keys: set[tuple[str, BoundingBox]] = set()
    # Leftover boxes rule B made title pieces; _build_state adds them to the evidence.
    title_pieces: dict[int, _TitleEvidence] = {}
    # Leftover boxes rule C set aside as second reads of the title; _build_state leaves them
    # out of what counts toward rejection (they stay leftover text, not title evidence).
    second_read_triggered = False
    second_reads: set[int] = set()
    # Those of them set aside as the title read upside down, and as title lettering misread.
    turned_reads: set[int] = set()
    title_size_misreads: set[int] = set()

    def _build_state() -> tuple[
        dict[int, _TitleEvidence],
        _DetectedBox | None,
        list[OCRTextBox],
        list[OCRTextBox],
        float,
        set[int],
    ]:
        nonlocal season_number_ids, season_title_ids, season_edition_ids
        nonlocal season_semantic_evidence, short_mark_only
        state = _text_state(
            boxes,
            context,
            image_width=image_width,
            image_height=image_height,
            title_pieces=title_pieces,
            second_reads=second_reads,
            allowed_extra=allowed_extra,
            rules=rules,
        )
        season_semantic_evidence = state.season_semantic_evidence
        season_number_ids = state.season_number_ids
        season_title_ids = state.season_title_ids
        season_edition_ids = state.season_edition_ids
        short_mark_only = state.short_mark_only
        return (
            state.title_evidence,
            state.title_box,
            state.residual,
            state.significant_residual,
            state.significant_area_fraction,
            state.billing_band_ids,
        )

    def _decide(
        *,
        title_box: _DetectedBox | None,
        significant_residual: list[OCRTextBox],
        significant_area_fraction: float,
        detected_text_current: str,
    ) -> dict:
        nonlocal rejection_box_keys
        text_mode = knobs["mode"]
        allow_title = knobs["allow_map"]["title"]
        max_residual_boxes = knobs["max_residual_boxes"]
        max_residual_area = knobs["max_residual_area_fraction"]
        require_title = knobs["require_title"]
        allowed_count = 0
        denied_count = 0
        allowed_area = 0.0
        denied_area = 0.0
        required: list[str] = list(knobs.get("required") or ())
        missing: list[str] = []
        if not detected_text_current:
            if custom_rules:
                # With nothing read, only a profile that requires nothing accepts.
                accepted = not require_title and not required
            else:
                accepted = text_mode == "textless" or (text_mode == "custom" and not require_title)
            reason = None if accepted else "no_text"
        elif _format_words(format_text, title_tokens, rules) and not (
            custom_rules and knobs["allow_map"]["format"]
        ):
            accepted = False
            reason = "format_blocklist"
        elif text_mode == "textless":
            # Accept only if NO title AND no significant residual.
            has_title = title_box is not None
            has_residual = len(significant_residual) > 0
            accepted = not has_title and not has_residual
            reason = None if accepted else ("has_title" if has_title else "text_heavy")
            rejection_box_keys = {(_normalise(box.text), box.bbox) for box in significant_residual}
            denied_count = len(significant_residual)
            denied_area = significant_area_fraction
        elif text_mode == "custom":
            billing_band_keys = {
                (_normalise(box.text), box.bbox) for box in boxes if id(box) in billing_band_ids
            }
            custom = evaluate_custom_text_profile(
                significant_residual,
                allow_map=knobs["allow_map"],
                max_residual_boxes=max_residual_boxes,
                max_residual_area_fraction=max_residual_area,
                image_width=image_width,
                image_height=image_height,
                image_area=image_area,
                title_box=title_box,
                title_tokens=title_tokens,
                director_tokens=director_tokens,
                studio_tokens=studio_tokens,
                tagline_text=tagline_text,
                billing_band_keys=billing_band_keys,
                season_number=season_number,
                season_number_ids=season_number_ids,
                season_title_ids=season_title_ids,
                season_edition_ids=season_edition_ids,
                classify_format=custom_rules,
                short_mark_only=short_mark_only,
                rules=rules,
            )
            allowed_count = len(custom.allowed_boxes)
            denied_count = len(custom.denied_boxes)
            allowed_area = custom.allowed_area_fraction
            denied_area = custom.denied_area_fraction
            rejection_box_keys = {(_normalise(box.text), box.bbox) for box in custom.denied_boxes}

            accepted = custom.accepted
            reason = None if accepted else "text_heavy"
            # Title gate: if title is denied, require that one is actually present.
            if accepted and not allow_title and title_box is not None:
                accepted = False
                reason = "has_title"
            # Title requirement: if title is required but absent (and no title box).
            if accepted and allow_title and title_box is None and require_title:
                accepted = False
                reason = "no_title"
            if custom_rules and required:
                # ``residual`` is every leftover box of the state this decision is made on
                # (``_build_state`` sets it just before each call).
                missing = _missing_required(
                    required,
                    read=custom.categories,
                    quiet=[
                        box
                        for box in residual
                        if (_normalise(box.text), box.bbox) not in custom.categories
                    ],
                    image_width=image_width,
                    image_height=image_height,
                    title_box=title_box,
                    title_tokens=title_tokens,
                    director_tokens=director_tokens,
                    studio_tokens=studio_tokens,
                    tagline_text=tagline_text,
                    billing_band_keys=billing_band_keys,
                    season_number=season_number,
                    season_number_ids=season_number_ids,
                    season_title_ids=season_title_ids,
                    season_edition_ids=season_edition_ids,
                    rules=rules,
                )
                if accepted and missing:
                    accepted = False
                    reason = "missing_required"
        else:
            # title_only (default): require title; reject significant residual
            # above the count/area thresholds.
            accepted = (
                len(significant_residual) <= max_residual_boxes
                and significant_area_fraction <= max_residual_area
            )
            reason = None if accepted else "text_heavy"
            rejection_box_keys = {(_normalise(box.text), box.bbox) for box in significant_residual}
            denied_count = len(significant_residual)
            denied_area = significant_area_fraction
            # Title-only target: text that never matches the title (logos, taglines
            # read in isolation) does not make a titled poster. The fallback remains
            # opt-in via OCR_ACCEPT_NO_TEXT and is disabled by default.
            if accepted and title_box is None and require_title:
                accepted = False
                reason = "no_title"

        return {
            "mode": text_mode,
            "accepted": accepted,
            "reason": reason,
            "has_text": bool(detected_text_current),
            "has_title": title_box is not None,
            "require_title": require_title,
            "allow_map": knobs["allow_map"],
            "significant_residual_count": len(significant_residual),
            "max_residual_boxes": max_residual_boxes,
            "significant_area_fraction": significant_area_fraction,
            "max_residual_area_fraction": max_residual_area,
            "allowed_significant_count": allowed_count,
            "allowed_area_fraction": allowed_area,
            "denied_significant_count": denied_count,
            "denied_area_fraction": denied_area,
            # Only a custom profile's trace says what it required, so a built-in's trace
            # is exactly what it was before custom profiles.
            **({"required": required, "missing": missing} if custom_rules else {}),
            # Only a movie with additional allowed text says what it allowed.
            **(
                {"extra_allowed": extra_phrases, "allowed_extra_count": len(allowed_extra)}
                if extra_phrases
                else {}
            ),
        }

    def _trace(
        *,
        title_box: _DetectedBox | None,
        title_evidence: dict[int, _TitleEvidence],
        decision: dict,
    ) -> dict:
        """Assemble the JSON-native OCR trace from the current detection state."""
        title_fragments = [
            {
                "text": box.text,
                "bbox": [[float(x), float(y)] for x, y in box.bbox],
                "source": evidence.source,
                "group_text": evidence.group_text,
                "is_fragment": evidence.is_fragment,
            }
            for box in boxes
            if (evidence := title_evidence.get(id(box))) is not None
        ]
        detected_boxes = _build_detected_boxes_trace(
            boxes,
            title_box=title_box,
            title_evidence=title_evidence,
            all_tokens=excused_tokens,
            title_tokens=title_tokens,
            director_tokens=director_tokens,
            studio_tokens=studio_tokens,
            tagline_text=tagline_text,
            billing_band_ids=billing_band_ids,
            season_number=season_number,
            season_number_ids=season_number_ids,
            season_title_ids=season_title_ids,
            season_edition_ids=season_edition_ids,
            season_semantic_evidence=season_semantic_evidence,
            rejection_box_keys=rejection_box_keys,
            image_width=image_width,
            image_height=image_height,
            min_big_area=min_big_area,
            min_big_width=min_big_width,
            prox=prox,
            pass_by_id=pass_by_id,
            classify_format=custom_rules,
            allowed_extra=allowed_extra if extra_phrases else None,
            rules=rules,
        )
        # The added rules report only when switched on, so with all three off the trace
        # is exactly what it was before them.
        extra: dict[str, object] = {}
        if pipeline_settings.OCR_SMALL_COPY_RETRY:
            extra["small_copy_retry"] = {
                "triggered": small_copy_triggered,
                "recovered_title": small_copy_recovered,
                "confidence_threshold": (pipeline_settings.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD),
                "error": small_copy_error,
            }
        if pipeline_settings.OCR_TITLE_PIECE_RULE:
            extra["title_piece_rule"] = {
                "triggered": title_piece_triggered,
                "pieces": sum(
                    1
                    for box in boxes
                    if (evidence := title_evidence.get(id(box))) is not None
                    and evidence.source == "title_piece"
                ),
            }
            for region in detected_boxes:
                region["is_title_piece"] = region["title_match_source"] == "title_piece"
        if pipeline_settings.OCR_SECOND_READ_RULE:
            extra["second_read_rule"] = {
                "triggered": second_read_triggered,
                "second_reads": sum(1 for box in boxes if id(box) in second_reads),
                # How many of those the two rules in the same step set aside; only with one of
                # them on, so every other trace is what it was before them.
                **(
                    {
                        "turned_reads": len(turned_reads),
                        "title_size_misreads": len(title_size_misreads),
                    }
                    if rules.odd_spelling or rules.title_size_misread
                    else {}
                ),
            }
            for box, region in zip(boxes, detected_boxes, strict=True):
                region["is_second_read"] = id(box) in second_reads
        return {
            "profile": {
                "id": profile_id if isinstance(profile_id, str) else None,
                "name": profile_name if isinstance(profile_name, str) else None,
                "scope": profile_scope if isinstance(profile_scope, str) else None,
                "settings_fingerprint": _profile_settings_fingerprint(profile),
            },
            "season_context": {
                "number": season_number,
                "title": season_title_text,
            },
            "image_size": {"width": image_width, "height": image_height},
            "passes_run": passes_run,
            "enhance_retry": {
                "triggered": retry_triggered,
                "recovered_text": bool(detected_text),
            },
            "title_recovery": {
                "enabled": pipeline_settings.OCR_TITLE_RECOVERY_ENABLED,
                "triggered": title_recovery_triggered,
                "recovered_title": title_recovery_recovered,
                "confidence_threshold": (pipeline_settings.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD),
                "error": title_recovery_error,
            },
            **extra,
            "detected_boxes": detected_boxes,
            "title": (
                {
                    "text": title_box.text,
                    "bbox": [[float(x), float(y)] for x, y in title_box.bbox],
                    "match_score": _title_match_score(title_box.text, title_tokens),
                    "fragments": title_fragments,
                }
                if title_box is not None
                else None
            ),
            "decision": decision,
        }

    (
        title_evidence,
        title_box,
        residual,
        significant_residual,
        significant_area_fraction,
        billing_band_ids,
    ) = _build_state()
    decision = _decide(
        title_box=title_box,
        significant_residual=significant_residual,
        significant_area_fraction=significant_area_fraction,
        detected_text_current=detected_text,
    )

    # Rule B, title pieces. Only a poster rejected for other text with a title found is
    # looked at again, so a poster accepted today can never change by this rule.
    if (
        pipeline_settings.OCR_TITLE_PIECE_RULE
        and not decision["accepted"]
        and title_box is not None
        and decision["reason"] == "text_heavy"
    ):
        title_piece_triggered = True
        title_pieces = _title_piece_evidence(
            _may_be_title(
                boxes, title_text=title_text or "", title_tokens=title_tokens, rules=rules
            ),
            title_evidence,
            title_text=title_text or "",
            image_height=image_height,
        )
        if title_pieces:
            (
                title_evidence,
                title_box,
                residual,
                significant_residual,
                significant_area_fraction,
                billing_band_ids,
            ) = _build_state()
            decision = _decide(
                title_box=title_box,
                significant_residual=significant_residual,
                significant_area_fraction=significant_area_fraction,
                detected_text_current=detected_text,
            )

    # Rule C, second reads. Only a poster rejected for other text with a title found is
    # looked at again, so a poster accepted today can never change by this rule. A box it
    # sets aside stops counting toward rejection and adds no title evidence: the title box,
    # and the title geometry measured from it, stay as they were. The title read upside down
    # and title lettering misread at the title's size are looked for in the same step, on the
    # same boxes, and set aside in the same way.
    if (
        pipeline_settings.OCR_SECOND_READ_RULE
        and not decision["accepted"]
        and title_box is not None
        and decision["reason"] == "text_heavy"
    ):
        second_read_triggered = True
        anchors = [box for box in boxes if id(box) in title_evidence and box.geometry_valid]
        found: set[int] = set()
        for box in boxes:
            if id(box) in title_evidence:
                continue
            if (_normalise(box.text), box.bbox) not in rejection_box_keys:
                continue
            if not _residual_significance(
                box,
                title_box=title_box,
                min_big_area=min_big_area,
                min_big_width=min_big_width,
                prox=prox,
                all_tokens=excused_tokens,
                rules=rules,
            )[0]:
                continue
            category = classify_text_box(
                box,
                image_w=image_width,
                image_h=image_height,
                title_box=title_box,
                title_tokens=title_tokens,
                director_tokens=director_tokens,
                studio_tokens=studio_tokens,
                tagline_text=tagline_text,
                billing_band_ids=billing_band_ids,
                season_number=season_number,
                season_number_ids=season_number_ids,
                season_title_ids=season_title_ids,
                season_edition_ids=season_edition_ids,
                rules=rules,
            )
            if _is_second_read(box, anchors, pass_by_id=pass_by_id, category=category):
                found.add(id(box))
            elif category in _SECOND_READ_KEPT_CATEGORIES:
                continue
            elif rules.odd_spelling and _spells_turned(
                box.text, title_text=title_text or "", title_tokens=title_tokens
            ):
                turned_reads.add(id(box))
            elif rules.title_size_misread and _is_title_size_misread(box, anchors):
                title_size_misreads.add(id(box))
        found |= turned_reads | title_size_misreads
        if found:
            second_reads = found
            (
                title_evidence,
                title_box,
                residual,
                significant_residual,
                significant_area_fraction,
                billing_band_ids,
            ) = _build_state()
            decision = _decide(
                title_box=title_box,
                significant_residual=significant_residual,
                significant_area_fraction=significant_area_fraction,
                detected_text_current=detected_text,
            )

    return OCRCandidateResult(
        image_path=path,
        accepted=decision["accepted"],
        detected_text=detected_text,
        reason=decision["reason"],
        title_bbox=title_box.bbox if title_box else None,
        residual_boxes=residual,
        diagnostics=_trace(
            title_box=title_box,
            title_evidence=title_evidence,
            decision=decision,
        ),
        reading=reading.to_json(),
    )


def _process_image(
    path_string: str,
    title_tokens: set[str] | None = None,
    director_tokens: set[str] | None = None,
    *,
    title_text: str | None = None,
    extras: dict | None = None,
) -> OCRCandidateResult:
    """Detect text and decide accept/reject against this image's own title.

    The text gate in two steps: :func:`read_poster` reads the poster, then
    :func:`decide_reading` decides from what it read. Title/director tokens are passed per
    call so a single worker pool can serve many movies in one batch (the expensive PaddleOCR
    model load stays once-per-worker while the cheap title matching varies per task). When
    omitted they fall back to the worker-global tokens (the single-movie / test path).

    ``extras`` carries the optional per-movie text-gate context: a resolved text profile's
    gate payload (``TextProfile.gate_payload()``, a plain dict that survives pickling into
    worker processes), and the movie's additional allowed text. When the profile is absent,
    the decision falls back to the raw ``pipeline_settings`` knobs.
    """
    context = gate_context(title_tokens, director_tokens, title_text, extras)
    path = Path(path_string)
    if _worker_ocr is None:
        return OCRCandidateResult(path, False, "", "ocr_error", None)
    reading = read_poster(path, context)
    if isinstance(reading, OCRCandidateResult):
        return reading
    return decide_reading(path, reading, context, extras)


def apply_no_text_fallback(
    results: list[OCRCandidateResult],
    *,
    among: Collection[Path] | None = None,
) -> list[OCRCandidateResult]:
    """Rescue no_text/no_title posters ONLY when the opt-in fallback is enabled.

    Textless posters must never compete against titled ones (project target:
    title-only text). The default is to keep no_text/no_title rejected; when
    ``OCR_ACCEPT_NO_TEXT`` is manually enabled, apply this over one subject's
    result subset, never over a multi-subject collection.

    ``among`` names the posters it looks at and may rescue, when that is not all of them:
    with GATE_STYLE_AFTER_TEXT the reader also reads posters the style gate will remove,
    and a titled one of those must not stand in the way of the rescue.
    """
    if not pipeline_settings.OCR_ACCEPT_NO_TEXT:
        return results
    looked_at = [r for r in results if among is None or r.image_path in among]
    if any(result.accepted for result in looked_at):
        return results
    rescuable = [result for result in looked_at if result.reason in ("no_text", "no_title")]
    if not rescuable:
        return results
    logger.warning(
        "OCR FALLBACK | zero titled survivors — rescuing %d textless/"
        "no-title poster(s) as last resort",
        len(rescuable),
    )
    rescued_paths = {result.image_path for result in rescuable}
    return [
        replace(result, accepted=True, reason=f"{result.reason}_fallback")
        if result.image_path in rescued_paths
        else result
        for result in results
    ]


def _movie_context(
    title: str,
    *,
    director: str | None,
    studios: Sequence[str] | None,
    tagline: str | None,
    season_number: int | None,
    season_title: str | None,
) -> GateContext:
    """A movie's context from its own words, normalised as the block it runs in compares."""
    title_text = _normalise(title)
    title_tokens = set(title_text.split())
    _add_digit_words(title_tokens)
    return GateContext(
        title_tokens=title_tokens,
        director_tokens=set(_normalise(director or "").split()),
        title_text=title_text,
        studio_tokens={word for studio in studios or () for word in _normalise(studio).split()},
        tagline_text=_normalise(tagline or "") or None,
        season_number=season_number,
        season_title_text=_normalise(season_title or "") or None,
    )


class PosterTextFilter:
    def __init__(
        self,
        title: str,
        *,
        director: str | None = None,
        studios: list[str] | None = None,
        tagline: str | None = None,
        media_type: str = "movie",
        season_number: int | None = None,
        season_title: str | None = None,
        num_workers: int | None = None,
        profile: TextProfile | None = None,
        extra_allowed: list[str] | tuple[str, ...] = (),
        title_aliases: Sequence[TitleAlias] = (),
    ):
        self.title = _normalise(title)
        self.director = _normalise(director) if director else ""
        self.studios = [_normalise(studio) for studio in (studios or []) if _normalise(studio)]
        self.tagline = _normalise(tagline) if tagline else ""
        self.media_type = media_type
        self.profile_scope = {"series": "show", "show": "show", "season": "season"}.get(
            media_type, "movie"
        )
        self.season_number = season_number
        self.season_title = _normalise(season_title) if season_title else ""
        # Explicit argument > OCR_WORKERS env > hardware-profile auto-sizing.
        self.num_workers = num_workers or effective_ocr_workers()
        self.title_tokens = set(self.title.split())
        _add_digit_words(self.title_tokens)
        self.director_tokens = set(self.director.split())
        self.studio_tokens = {token for studio in self.studios for token in studio.split()}
        # Resolved text profile, serialized as a plain dict so it pickles into
        # spawned worker processes. None → _decide uses pipeline_settings.
        self.profile_payload: dict | None = profile.gate_payload() if profile else None
        self.profile_id = profile.id if profile else None
        self.profile_name = profile.name if profile else None
        # The movie's additional allowed text: allowed on its posters under any profile.
        self.extra_allowed = [phrase for phrase in extra_allowed if phrase.strip()]
        # Its other titles that count, whatever the switch says: a run records them.
        self.title_aliases = tuple(title_aliases)

        def context() -> GateContext:
            return _movie_context(
                title,
                director=director,
                studios=studios,
                tagline=tagline,
                season_number=season_number,
                season_title=season_title,
            )

        # The movie's context with its letters folded, when that gives other words.
        with _folding_letters():
            folded = context()
        self.folded = folded if folded != context() else None

    def gate_context(self) -> GateContext:
        """The movie context every task of this filter is decided with."""
        return gate_context(self.title_tokens, self.director_tokens, self.title, self.task_extras())

    def policy_extras(self) -> dict[str, object]:
        """The text policy part of the task extras: the profile's gate payload, id, name,
        and scope, and the movie's additional allowed text."""
        extras = self.task_extras() or {}
        return {
            key: extras[key]
            for key in ("profile", "profile_id", "profile_name", "profile_scope", "extra_allowed")
            if key in extras
        }

    def task_extras(self) -> dict[str, object] | None:
        """Per-task text-gate context for run_ocr_tasks item tuples."""
        extras: dict[str, object] = {}
        if self.profile_payload is not None:
            extras["profile"] = self.profile_payload
        if self.profile_id:
            extras["profile_id"] = self.profile_id
        if self.profile_name:
            extras["profile_name"] = self.profile_name
        extras["profile_scope"] = self.profile_scope
        if self.extra_allowed:
            extras["extra_allowed"] = list(self.extra_allowed)
        if self.studio_tokens:
            extras["studio_tokens"] = self.studio_tokens
        if self.tagline:
            extras["tagline"] = self.tagline
        if self.season_number is not None:
            extras["season_number"] = self.season_number
        if self.season_title:
            extras["season_title"] = self.season_title
        if self.folded is not None:
            extras["folded"] = self.folded
        if self.title_aliases:
            extras["title_aliases"] = self.title_aliases
        return extras or None

    def filter_batch(
        self,
        paths: list[Path],
        *,
        progress: Callable[[int, int], None] | None = None,
        pool: OcrPool | None = None,
        fallback_among: Collection[Path] | None = None,
    ) -> list[OCRCandidateResult]:
        """Single-movie batch: every poster matched against this movie's title.

        ``pool`` is an already-warm pool started earlier (see ``start_ocr_pool``)
        so its PaddleOCR load overlapped the download phase instead of stalling
        this stage. Ownership stays with the caller — running the tasks consumes
        the pool's workers, but releasing the queues is the starter's job. With
        no pool this falls back to starting and stopping a private one.
        ``fallback_among`` is ``apply_no_text_fallback``'s ``among``.
        """
        if not paths:
            return []
        extras = self.task_extras()
        items = [
            (path, self.title, self.title_tokens, self.director_tokens, extras) for path in paths
        ]
        if pool is not None:
            results = self.run_ocr_tasks(pool, items, progress=progress)
        else:
            results = self.run_ocr_batch(items, num_workers=self.num_workers, progress=progress)
        # Safe here because a filter_batch call is by definition one subject:
        # the rescue must never reach across to another subject's posters.
        results = apply_no_text_fallback(results, among=fallback_among)
        logger.info(
            "OCR complete: %d accepted, %d rejected",
            sum(result.accepted for result in results),
            sum(not result.accepted for result in results),
        )
        return results

    # ── Pool lifecycle (for preloading ahead of the OCR stage) ────────────

    @staticmethod
    def start_ocr_pool(num_workers: int | None = None) -> OcrPool:
        """Spawn OCR workers and block until every one has loaded PaddleOCR.

        Call this early — the orchestrator starts it before the download phase
        so the model load overlaps network I/O instead of stalling the OCR
        stage. The returned ``OcrPool`` is **single-use**: pass it to
        ``run_ocr_tasks`` once, then release it with ``stop_ocr_pool``.

        Startup is atomic. If process creation, worker registration, or model
        readiness fails, every process and queue created so far is cleaned up
        before the original exception is re-raised.
        """
        wanted = num_workers or effective_ocr_workers()
        worker_count = max(1, wanted)
        omp_threads = effective_ocr_omp_threads(worker_count)
        paddle_device = active_backend().paddle_device()
        context = multiprocessing.get_context("spawn")
        task_queue = context.Queue()
        result_queue = context.Queue()
        pool = OcrPool(workers=[], task_queue=task_queue, result_queue=result_queue)
        try:
            for index in range(worker_count):
                worker = context.Process(
                    target=_worker_main,
                    args=(
                        task_queue,
                        result_queue,
                        set(),
                        set(),
                        omp_threads,
                        paddle_device,
                        logging.getLogger().level,
                    ),
                    name=f"poster-ocr-{index + 1}",
                )
                pool.workers.append(worker)
            for worker in pool.workers:
                worker.start()
                _register_worker(worker)
            PosterTextFilter._wait_for_workers_ready(result_queue, pool.workers)
        except BaseException as startup_error:
            try:
                PosterTextFilter.stop_ocr_pool(pool)
            except BaseException as cleanup_error:
                raise OcrPoolTeardownError(
                    NOT_STOPPED,
                    "OCR pool startup failed and cleanup could not be certified "
                    f"({type(startup_error).__name__}: {startup_error}; "
                    f"{type(cleanup_error).__name__}: {cleanup_error})",
                ) from cleanup_error
            raise
        logger.info("OCR pool started: %d worker(s)", worker_count)
        return pool

    @staticmethod
    def run_ocr_tasks(
        pool: OcrPool,
        items: Sequence[_OcrTask],
        *,
        progress: Callable[[int, int], None] | None = None,
        on_item: Callable[[int], None] | None = None,
    ) -> list[OCRCandidateResult]:
        """Feed *items* to a ready pool and collect per-item results in order.

        The pool must have been created by ``start_ocr_pool`` and its workers
        must still be alive. This **consumes** the pool: a shutdown sentinel is
        queued per worker and the workers are joined before returning, so it can
        be called once. Release the queues afterwards with ``stop_ocr_pool``.

        ``on_item`` receives the *index* of each item as it completes, which is
        what lets a grouped caller attribute a pooled batch back to the subject
        that contributed the image. It fires before ``progress`` so the counter
        it maintains is already current when the aggregate sample is taken.
        """
        if not items:
            return []

        for index, item in enumerate(items):
            extras: dict[str, object] | None = None
            if len(item) == 5:
                path, title_text, title_tokens, director_tokens, extras = item
            elif len(item) == 4:
                path, title_text, title_tokens, director_tokens = item
            else:
                path, title_tokens, director_tokens = item
                title_text = " ".join(sorted(title_tokens))
            pool.task_queue.put(
                (index, str(path), title_text, title_tokens, director_tokens, extras)
            )
        for _ in pool.workers:
            pool.task_queue.put(None)

        ordered_results: list[OCRCandidateResult | None] = [None] * len(items)
        remaining = len(items)
        while remaining:
            message_type, key, payload = PosterTextFilter._get_worker_message(
                pool.result_queue, pool.workers
            )
            if message_type == _WORKER_RESULT:
                ordered_results[key] = payload
                remaining -= 1
                if on_item is not None:
                    on_item(key)
                if progress is not None:
                    progress(len(items) - remaining, len(items))
            elif message_type == _WORKER_INIT_ERROR:
                raise TextReaderError(
                    NOT_STARTED, f"OCR worker {key} failed to initialize: {payload}"
                )

        PosterTextFilter._join_workers(pool.workers)
        results = [result for result in ordered_results if result is not None]
        logger.info("OCR tasks ran %d image(s) over %d worker(s)", len(results), pool.worker_count)
        return results

    @staticmethod
    def stop_ocr_pool(pool: OcrPool) -> None:
        """Shut down worker processes and release queues.

        Safe to call from any thread and safe to call more than once. All cleanup
        steps are attempted even if an earlier one fails; a teardown failure is
        raised after the remaining resources have been handled.
        """
        failures: list[tuple[str, BaseException]] = []
        cleanup_steps = (
            ("workers", lambda: PosterTextFilter._stop_workers(pool.workers)),
            ("task queue", lambda: PosterTextFilter._close_queue(pool.task_queue)),
            ("result queue", lambda: PosterTextFilter._close_queue(pool.result_queue)),
        )
        for label, cleanup in cleanup_steps:
            try:
                cleanup()
            except BaseException as exc:
                failures.append((label, exc))
        if failures:
            details = "; ".join(f"{label}: {type(exc).__name__}: {exc}" for label, exc in failures)
            raise OcrPoolTeardownError(
                NOT_STOPPED, f"OCR pool teardown failed ({details})"
            ) from failures[0][1]
        logger.info("OCR pool stopped: %d worker(s)", pool.worker_count)

    @staticmethod
    def run_ocr_batch(
        items: Sequence[_OcrTask],
        *,
        num_workers: int | None = None,
        progress: Callable[[int, int], None] | None = None,
        on_item: Callable[[int], None] | None = None,
    ) -> list[OCRCandidateResult]:
        """Run OCR over many OCR task items in one private worker pool.

        Starts and tears down the pool on the spot. Prefer handing
        ``filter_batch`` a pool started earlier when there is useful work to
        overlap with model loading.

        Items may carry different titles. The no-text fallback is deliberately
        not applied here; callers apply it to each subject's own result subset.
        """
        if not items:
            return []

        pool = PosterTextFilter.start_ocr_pool(num_workers)
        try:
            results = PosterTextFilter.run_ocr_tasks(
                pool, items, progress=progress, on_item=on_item
            )
        except BaseException:
            try:
                PosterTextFilter.stop_ocr_pool(pool)
            except BaseException:
                logger.exception("OCR pool teardown failed while preserving OCR failure")
            raise
        else:
            PosterTextFilter.stop_ocr_pool(pool)
            return results

    @staticmethod
    def _apply_no_text_fallback(
        results: list[OCRCandidateResult],
    ) -> list[OCRCandidateResult]:
        """Back-compat shim — see module-level ``apply_no_text_fallback``."""
        return apply_no_text_fallback(results)

    @staticmethod
    def _wait_for_workers_ready(result_queue: Any, workers: list[Any]) -> None:
        ready_workers = 0
        while ready_workers < len(workers):
            message_type, key, payload = PosterTextFilter._get_worker_message(
                result_queue,
                workers,
            )
            if message_type == _WORKER_READY:
                ready_workers += 1
            elif message_type == _WORKER_INIT_ERROR:
                raise TextReaderError(
                    NOT_STARTED, f"OCR worker {key} failed to initialize: {payload}"
                )

    @staticmethod
    def _get_worker_message(result_queue: Any, workers: list[Any]) -> tuple[Any, ...]:
        while True:
            try:
                return result_queue.get(timeout=_WORKER_POLL_SECONDS)
            except queue.Empty:
                failed = [worker for worker in workers if worker.exitcode not in (None, 0)]
                if failed:
                    details = ", ".join(f"{worker.name}={worker.exitcode}" for worker in failed)
                    raise TextReaderError(
                        STOPPED, f"OCR worker exited unexpectedly: {details}"
                    ) from None
                if all(worker.exitcode is not None for worker in workers):
                    raise TextReaderError(
                        STOPPED, "OCR workers exited before returning all results"
                    ) from None

    @staticmethod
    def _join_workers(workers: list[Any]) -> None:
        deadline = time.monotonic() + _WORKER_SHUTDOWN_SECONDS
        for worker in workers:
            worker.join(max(0.0, deadline - time.monotonic()))

        hung = [worker for worker in workers if worker.is_alive()]
        if hung:
            logger.warning(
                "Forcing shutdown of unresponsive OCR workers: %s",
                ", ".join(worker.name for worker in hung),
            )
            for worker in hung:
                worker.terminate()
            for worker in hung:
                worker.join()
            details = ", ".join(
                f"{worker.name}=pid:{worker.pid} exit:{worker.exitcode}" for worker in hung
            )
            raise TextReaderError(NOT_STOPPED, f"OCR worker forced shutdown: {details}")

        failed = [worker for worker in workers if worker not in hung and worker.exitcode != 0]
        if failed:
            details = ", ".join(f"{worker.name}={worker.exitcode}" for worker in failed)
            raise TextReaderError(NOT_STOPPED, f"OCR worker shutdown failed: {details}")
        for worker in workers:
            if worker.pid is not None and _pid_alive(worker.pid):
                raise TextReaderError(
                    NOT_STOPPED, f"OCR worker survived shutdown: {worker.name}=pid:{worker.pid}"
                )
            _unregister_worker(worker)

    @staticmethod
    def _stop_workers(workers: list[Any]) -> None:
        failures: list[str] = []

        for worker in workers:
            try:
                if worker.is_alive():
                    logger.warning(
                        "Terminating live OCR worker during cleanup: name=%s pid=%s",
                        worker.name,
                        worker.pid,
                    )
                    worker.terminate()
            except BaseException as exc:
                failures.append(f"{worker.name} terminate: {type(exc).__name__}: {exc}")

        deadline = time.monotonic() + _WORKER_SHUTDOWN_SECONDS
        for worker in workers:
            if worker.pid is None:
                continue
            try:
                worker.join(max(0.0, deadline - time.monotonic()))
            except BaseException as exc:
                failures.append(f"{worker.name} join: {type(exc).__name__}: {exc}")

        hung: list[Any] = []
        for worker in workers:
            if worker.pid is None:
                continue
            try:
                if worker.is_alive():
                    hung.append(worker)
            except BaseException as exc:
                failures.append(f"{worker.name} liveness check: {type(exc).__name__}: {exc}")
                hung.append(worker)

        if hung:
            logger.warning(
                "Killing OCR workers that survived terminate: %s",
                ", ".join(worker.name for worker in hung),
            )
            for worker in hung:
                try:
                    killer = getattr(worker, "kill", worker.terminate)
                    killer()
                except BaseException as exc:
                    failures.append(f"{worker.name} kill: {type(exc).__name__}: {exc}")
            deadline = time.monotonic() + _WORKER_SHUTDOWN_SECONDS
            for worker in hung:
                try:
                    worker.join(max(0.0, deadline - time.monotonic()))
                except BaseException as exc:
                    failures.append(f"{worker.name} post-kill join: {type(exc).__name__}: {exc}")

        for worker in workers:
            if worker.pid is None:
                continue
            try:
                survived = worker.is_alive() or _pid_alive(worker.pid)
            except BaseException as exc:
                failures.append(f"{worker.name} final liveness check: {type(exc).__name__}: {exc}")
                survived = True
            if survived:
                failures.append(f"{worker.name} survived cleanup (pid:{worker.pid})")
                continue
            _unregister_worker(worker)

        if failures:
            raise TextReaderError(NOT_STOPPED, "OCR worker cleanup failed: " + "; ".join(failures))

    @staticmethod
    def _close_queue(worker_queue: Any) -> None:
        worker_queue.close()
        worker_queue.join_thread()

    def is_acceptable(self, path: Path) -> OCRCandidateResult:
        _init_worker(self.title_tokens, self.director_tokens, self.title)
        return _process_image(
            str(path),
            self.title_tokens,
            self.director_tokens,
            title_text=self.title,
            extras=self.task_extras(),
        )
