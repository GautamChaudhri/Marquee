"""Why a run's candidate stands where it does, in plain words, from the run's own record.

A run's archive keeps one ledger row per candidate: the stage it reached, the code of the
reason it was removed, what the reader read on it, and the values it was measured on; the
archive's ``config`` keeps the run's thresholds. This module turns one row into what a page
shows: the section it belongs to, a short tag, one sentence with the run's own numbers,
evidence lines, and the reader's regions.

It explains and never decides. Every number and word comes from the row or the run's
``config``, never from today's settings, and nothing is recomputed: a threshold the record
does not hold is not quoted, and what the record did not keep is listed as missing.

:data:`_CODES` is the one table of the engine's reason codes (``marquee/pipeline/runner.py``,
``gate.py``, ``ocr_filter.py``, ``deduper.py``). A reason may carry a detail after a colon
(``download_error: …``); the code before it picks the section. A code the table does not know
goes to the ``other`` section with the code itself as its tag. Nothing here imports the
engine but the built-in text profiles' names, and nothing here raises on a row of the
wrong shape.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from marquee.pipeline.text_profiles import BUILTINS

RANKED = "ranked"
OTHER = "other"


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    hint: str


SECTIONS: tuple[Section, ...] = (
    Section(
        "duplicate", "Duplicate", "The same poster as another one of this run, which was kept."
    ),
    Section("too_small", "Too small", "Narrower than this run accepts."),
    Section("off_style", "Style mismatch", "Too far from the posters you like."),
    Section("no_text", "No text found", "The reader found no text it was sure of."),
    Section("no_title", "No title found", "Text was read, but none of it matched the title."),
    Section(
        "other_text",
        "Excess text",
        "Text the run does not accept was read: credits, names, taglines, marks.",
    ),
    Section("format_badge", "Format badge", "It carries a format mark such as 4K or IMAX."),
    Section(
        "missing_required",
        "Required text missing",
        "Text the profile requires was not read.",
    ),
    Section("title_excluded", "Title present", "The run accepts only posters with no text."),
    Section(
        "quality_floor",
        "Below the quality floor",
        "Its quality score was under the floor, and its taste match did not make up for it.",
    ),
    Section("not_processed", "Processing failed", "A download or a reading step failed."),
    Section(OTHER, "Other", "A reason this page does not know; the engine's code is shown."),
)
_SECTION = {section.key: section for section in SECTIONS}
RANKED_LABEL = "Ranked"

_CODES: dict[str, tuple[str, str]] = {
    "dedup_sha256": ("duplicate", "Same file"),
    "dedup_phash": ("duplicate", "Same picture"),
    "dedup_min_width": ("too_small", "Too narrow"),
    "resolution_floor": ("too_small", "Too narrow"),
    "off_style_floor": ("off_style", "Far from your taste"),
    "no_text": ("no_text", "No text read"),
    "no_title": ("no_title", "Title not read"),
    "text_heavy": ("other_text", "Other text"),
    "format_blocklist": ("format_badge", "Format badge"),
    "missing_required": ("missing_required", "Required text missing"),
    "has_title": ("title_excluded", "Title present"),
    "aesthetic_floor": ("quality_floor", "Low quality score"),
    "fan_junk_combo": ("quality_floor", "Low on three counts"),
    "download_error": ("not_processed", "Download failed"),
    "feature_error": ("not_processed", "Could not be measured"),
    "ocr_error": ("not_processed", "Could not be read"),
    "ocr_rejected": (OTHER, "Text gate, no reason"),
}
"""Reason code -> (section key, tag). The one place a code is spelled."""

_TOLD_APART = frozenset(
    {OTHER}
    | {key for key, _ in _CODES.values() if len({t for k, t in _CODES.values() if k == key}) > 1}
)
"""Sections whose tag tells two cases apart (Same file or Same picture, say), and Other, whose
tag is the engine's code. Elsewhere the tag adds nothing to the section's name."""

NO_REASON = "No reason recorded"

_KINDS = {
    "title": "Title",
    "tagline": "Tagline",
    "billing": "Billing",
    "studio": "Studio",
    "director": "Director",
    "rating": "Rating",
    "format": "Format mark",
    "season": "Season",
    "other": "Unclassified",
}
_BUILTIN_PROFILES = frozenset({"title_only", "textless"})
"""Text profiles that pin only the mode, so their limits are the run's ``config.ocr``
(``marquee/pipeline/text_profiles.py``)."""
_SAVED_CUSTOM_PREFIX = "custom-"
"""A saved custom profile (``custom-<id>``) takes its limits from ``config.ocr`` too. The
older Engine tab's ``custom`` profile and the old file's profiles carried their own, which
are not recorded."""

OLD_READER_NOTE = "Older reader: text positions unavailable."
"""The older reader turned some posters before reading them, so its boxes are in a turned
frame and are never drawn."""

COUNTING_GROUPS = frozenset({"other_text", RANKED})
"""The groups where whether a piece of text counted against the poster is the point: a poster
removed for other text, and a ranked one (which passed with it). Elsewhere a region's count
is left out: on a poster removed for a format badge, "Not counted" would read as the
opposite of why it was removed."""


# ── Shapes ────────────────────────────────────────────────────────────────

Point = tuple[float, float]


@dataclass(frozen=True)
class Line:
    label: str
    value: str


@dataclass(frozen=True)
class Region:
    """One piece of text the reader found."""

    text: str
    confidence: float | None
    kind: str
    """A plain label: Title, Tagline, Billing, Studio, Director, Rating, Unclassified, …"""
    counted: bool | None
    """It counted against the poster; ``None`` when the record does not say."""
    note: str | None
    polygon: list[Point] | None
    """In the frame of the run's 500 px file; ``None`` when the record has no usable one."""


@dataclass(frozen=True)
class Explanation:
    group: str
    heading: str
    tag: str | None
    sentence: str | None
    lines: list[Line] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    text_summary: list[Line] = field(default_factory=list)
    """What the regions add up to, said under them: for other text, how many counted against
    the poster and how many the run allows."""
    title_area: list[Point] | None = None
    """Where the reader placed the title, in the frame of the 500 px file."""
    drawable: bool = True
    """The polygons can be drawn on the picture; false for a run of the older reader."""
    drawable_note: str | None = None
    missing: list[str] = field(default_factory=list)
    """What the record did not keep that this explanation would have used."""
    same_as: str | None = None
    """For a duplicate: the TMDB file name of the poster that was kept."""


@dataclass(frozen=True)
class GroupCount:
    key: str
    label: str
    hint: str
    count: int


# ── The table ─────────────────────────────────────────────────────────────


def split_reason(reason: str) -> tuple[str, str | None]:
    """``"download_error: timed out"`` -> ``("download_error", "timed out")``."""
    code, _, detail = reason.partition(":")
    detail = detail.strip()
    return code.strip(), detail or None


def classify(reason: str | None, rank: int | None) -> tuple[str, str | None]:
    """A candidate's section key and short tag, from its row alone: ``ranked`` for a ranked
    one, a section of :data:`SECTIONS` for a removed one."""
    if rank is not None:
        return RANKED, None
    if not reason or not reason.strip():
        return OTHER, NO_REASON
    code, _ = split_reason(reason)
    if code in _CODES:
        return _CODES[code]
    return OTHER, code or NO_REASON


def heading(group: str) -> str:
    return RANKED_LABEL if group == RANKED else _SECTION.get(group, _SECTION[OTHER]).label


def group_counts(groups: Iterable[str]) -> list[GroupCount]:
    """The removed candidates' sections present, in :data:`SECTIONS` order, with counts."""
    counts = Counter(group for group in groups if group != RANKED)
    return [
        GroupCount(section.key, section.label, section.hint, counts[section.key])
        for section in SECTIONS
        if counts[section.key]
    ]


# ── Reading a row safely ──────────────────────────────────────────────────


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _polygon(value: Any) -> list[Point] | None:
    if not isinstance(value, list) or len(value) < 3:
        return None
    points: list[Point] = []
    for point in value:
        if not isinstance(point, list | tuple) or len(point) != 2:
            return None
        x, y = _number(point[0]), _number(point[1])
        if x is None or y is None:
            return None
        points.append((x, y))
    return points


def _fmt(value: float, places: int = 2) -> str:
    """A number as the record holds it, to a few places, without trailing zeros."""
    text = f"{value:.{places}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if text not in {"-0", ""} else "0"


def _fixed(value: float, places: int) -> str:
    """A measured value to a fixed number of places, the way a score reads (4.00)."""
    return f"{value:.{places}f}"


def _apart(value: float, limit: float, places: int) -> tuple[str, str]:
    """A value and the limit it fell under, with places enough that they read as different
    (0.4499 under 0.45 is not "0.45 under 0.45")."""
    for more in range(places, 7):
        shown, bound = _fixed(value, more), _fmt(limit, more)
        if float(shown) != float(bound):
            return shown, bound
    return _fixed(value, 6), _fmt(limit, 6)


_LOCAL_PATH = re.compile(r"(?<![\w:/.])/[^\s'\"]+")


def _scrub(detail: str) -> str:
    """An error's text without local paths (a URL keeps its own)."""
    return _LOCAL_PATH.sub("(a local path)", detail)


# ── The reader's regions ──────────────────────────────────────────────────


def _region_key(text: Any, confidence: Any) -> tuple[str, float | None]:
    number = _number(confidence)
    return str(text), None if number is None else round(number, 6)


ALLOWED_FOR_MOVIE = "Allowed for this movie"
"""A region the movie's additional allowed text covers (``is_allowed_extra``)."""


def _kind(region: Mapping[str, Any]) -> str:
    if region.get("is_title") is True:
        return "Title"
    if region.get("is_allowed_extra") is True:
        return ALLOWED_FOR_MOVIE
    category = _text(region.get("category"))
    if category is None:
        return "Unclassified"
    return _KINDS.get(category, category.replace("_", " ").capitalize())


def _note(region: Mapping[str, Any]) -> str | None:
    if region.get("is_second_read") is True:
        return "Duplicate title read (ignored)"
    if region.get("is_title_piece") is True:
        return "Part of the title"
    # Whether it counted is the region's ``counted``, which the page shows as its swatch; no
    # note repeats it.
    return None


def regions_of(
    row: Mapping[str, Any], *, counts: bool = True
) -> tuple[list[Region], list[Point] | None, bool]:
    """The reader's regions of one row, the title's area, and whether the row said how each
    region was classified (``False``: only the leftover boxes were kept). Without ``counts``
    no region says whether it counted against the poster."""
    title_area = _polygon(row.get("ocr_title_bbox"))
    residual = row.get("ocr_residual_boxes")
    polygons: dict[tuple[str, float | None], list[list[Point]]] = {}
    leftovers: list[Mapping[str, Any]] = []
    for box in residual if isinstance(residual, list) else []:
        if not isinstance(box, Mapping):
            continue
        leftovers.append(box)
        polygon = _polygon(box.get("bbox")) if box.get("geometry_valid") is not False else None
        if polygon is not None:
            polygons.setdefault(_region_key(box.get("text"), box.get("confidence")), []).append(
                polygon
            )
    display = row.get("ocr_display_regions")
    if isinstance(display, list):
        regions: list[Region] = []
        for item in display:
            if not isinstance(item, Mapping) or not isinstance(item.get("text"), str):
                continue
            counted = item.get("counts_toward_rejection")
            counted = counted if counts and isinstance(counted, bool) else None
            found = polygons.get(_region_key(item.get("text"), item.get("confidence")))
            regions.append(
                Region(
                    text=item["text"],
                    confidence=_number(item.get("confidence")),
                    kind=_kind(item),
                    counted=counted,
                    note=_note(item),
                    polygon=found.pop(0) if found else None,
                )
            )
        return regions, title_area, True
    regions = []
    for box in leftovers:
        if not isinstance(box.get("text"), str):
            continue
        found = polygons.get(_region_key(box.get("text"), box.get("confidence")))
        regions.append(
            Region(
                text=box["text"],
                confidence=_number(box.get("confidence")),
                kind="Unclassified",
                counted=None,
                note=None,
                polygon=found.pop(0) if found else None,
            )
        )
    return regions, title_area, False


# ── The explanation ───────────────────────────────────────────────────────


def _reached_reader(row: Mapping[str, Any]) -> bool:
    return any(
        row.get(name) is not None
        for name in ("ocr_detected_text", "ocr_residual_boxes", "ocr_display_regions")
    )


def _profile(row: Mapping[str, Any]) -> tuple[str | None, str | None]:
    profile = _mapping(row.get("ocr_text_profile"))
    return _text(profile.get("id")), _text(profile.get("name"))


def explain(
    row: Mapping[str, Any],
    config: Mapping[str, Any] | None,
    *,
    mode: str | None = None,
    title: str | None = None,
) -> Explanation:
    """One ledger row of a run's archive, explained. ``mode`` is the archive's
    ``personalization_mode``; ``title`` the title its text gate looked for, as the archive
    holds it (:func:`gate_title`). Never raises on a row of the wrong shape; what the row
    does not hold is listed in ``missing``."""
    row = _mapping(row)
    config = _mapping(config)
    rank = row.get("rank")
    rank = int(rank) if isinstance(rank, int) and not isinstance(rank, bool) else None
    reason = _text(row.get("rejection_reason"))
    group, tag = classify(reason, rank)
    builder = _Builder(
        row,
        config,
        group,
        tag,
        personalized=mode in (None, "personalized"),
        title=title if isinstance(title, str) and title.strip() else None,
    )
    if group == RANKED and rank is not None:
        builder.ranked(rank)
    else:
        builder.removed(reason)
    return builder.done()


class _Builder:
    def __init__(
        self,
        row: Mapping[str, Any],
        config: Mapping[str, Any],
        group: str,
        tag: str | None,
        *,
        personalized: bool,
        title: str | None,
    ) -> None:
        self.row = row
        self.personalized = personalized
        self.title = title
        self.config = config
        self.group = group
        self.tag = tag
        self.sentence: str | None = None
        self.lines: list[Line] = []
        self.text_summary: list[Line] = []
        self.missing: list[str] = []
        self.same_as: str | None = None
        self.raw = _mapping(row.get("raw_features"))
        self.gates = _mapping(config.get("gates"))
        self.ocr = _mapping(config.get("ocr"))
        self.regions, self.title_area, self.classified = regions_of(
            row, counts=group in COUNTING_GROUPS
        )
        self.read = _reached_reader(row)

    # Values the record holds.

    def gate(self, name: str) -> float | None:
        return _number(self.gates.get(name))

    def feature(self, name: str) -> float | None:
        return _number(self.raw.get(name))

    def line(self, label: str, value: str | None) -> None:
        if value is not None:
            self.lines.append(Line(label, value))

    def lack(self, what: str) -> None:
        if what not in self.missing:
            self.missing.append(what)

    def ocr_limit(self, name: str) -> float | None:
        """A text-gate limit, only when this row's profile takes it from ``config.ocr``."""
        profile_id, _ = _profile(self.row)
        if profile_id not in _BUILTIN_PROFILES and not (
            isinstance(profile_id, str) and profile_id.startswith(_SAVED_CUSTOM_PREFIX)
        ):
            return None
        return _number(self.ocr.get(name))

    # Ranked.

    def ranked(self, rank: int) -> None:
        self.sentence = (
            "It passed every gate and is the run's top pick."
            if rank == 1
            else f"It passed every gate and ranked {rank}."
        )
        # The page shows a ranked poster's score and its parts from the run response and what
        # the reader read from the regions, so a ranked poster has no lines of its own.
        if not self.raw:
            self.lack("Measured values")

    # Removed. The lines are the reason's own values; what the reader read is in the regions,
    # and the run's text profile in the run response (:func:`run_text_profile`).

    def removed(self, reason: str | None) -> None:
        code, detail = split_reason(reason) if reason else ("", None)
        handler = getattr(self, f"_{code}", None) if code in _CODES else None
        if handler is not None:
            handler(detail)
        elif not reason:
            self.sentence = "No reason recorded."
        else:
            self.sentence = "Unknown reason."
            self.line("Engine's code", code)
            if detail:
                self.line("Detail", _scrub(detail))
        if self.group in {"quality_floor", "off_style"} and not self.raw:
            self.lack("Measured values")

    def _dedup_sha256(self, _detail: str | None) -> None:
        self.duplicate("Identical file to another poster")

    def _dedup_phash(self, _detail: str | None) -> None:
        self.duplicate("Visually identical to another poster")

    def duplicate(self, start: str) -> None:
        kept = _text(self.row.get("dedup_kept"))
        if kept:
            self.same_as = kept
            self.sentence = f"{start}, which was kept."
            self.line("Same as", kept)
        else:
            self.sentence = f"{start}."
            self.lack("Kept poster")

    def _dedup_min_width(self, _detail: str | None) -> None:
        width = _number(self.config.get("dedup_min_poster_width"))
        self.sentence = (
            f"Narrower than the minimum width ({_fmt(width, 0)} px)."
            if width is not None
            else "Narrower than the minimum width."
        )
        self.lack("File width")

    def _resolution_floor(self, _detail: str | None) -> None:
        width = self.gate("min_width")
        self.sentence = (
            f"TMDB file narrower than the minimum width ({_fmt(width, 0)} px); not downloaded."
            if width is not None
            else "TMDB file narrower than the minimum width; not downloaded."
        )
        self.lack("File width")

    def _off_style_floor(self, _detail: str | None) -> None:
        knn = self.feature("knn_sim")
        floor = self.gate("min_knn_sim")
        self.sentence = "Taste match below the floor."
        if knn is not None and floor is not None:
            # Both to as many places as tell the value from the floor.
            shown, bound = _apart(knn, floor, 3)
            self.line("Taste match", shown)
            self.line("Taste floor", bound)
        else:
            self.line("Taste match", _fixed(knn, 3) if knn is not None else None)
            self.line("Taste floor", _fmt(floor, 3) if floor is not None else None)

    def _aesthetic_floor(self, _detail: str | None) -> None:
        aesthetic = self.feature("aesthetic")
        floor = self.gate("min_aesthetic")
        rescue_knn = self.gate("aesthetic_rescue_knn")
        rescued_floor = self.gate("min_aesthetic_rescued")
        if self.personalized:
            self.sentence = "Quality score below the floor; taste match too low to pass it."
        else:
            self.sentence = "Quality score below the floor."
        if aesthetic is not None and floor is not None:
            # Both to as many places as tell the score from the floor.
            shown, bound = _apart(aesthetic, floor, 2)
            self.line("Quality score", shown)
            self.line("Quality floor", bound)
        else:
            self.line("Quality score", _fixed(aesthetic, 2) if aesthetic is not None else None)
            self.line("Quality floor", _fmt(floor) if floor is not None else None)
        if self.personalized:
            if rescue_knn is not None and rescued_floor is not None:
                knn = self.feature("knn_sim")
                if knn is not None:
                    shown_knn, bound_knn = _apart(knn, rescue_knn, 3)
                    self.line("Taste match", shown_knn)
                    self.line("Taste rescue", bound_knn)
                else:
                    self.line("Taste rescue", _fmt(rescue_knn, 3))
                self.line("Rescued floor", _fmt(rescued_floor))
            else:
                self.lack("Taste rescue threshold")

    def _fan_junk_combo(self, _detail: str | None) -> None:
        limits = [
            self.gate(name)
            for name in (
                "fan_junk_max_aesthetic",
                "fan_junk_max_provenance",
                "fan_junk_max_resolution_mp",
            )
        ]
        self.sentence = "All three below their limits."
        quality = self.feature("aesthetic")
        if quality is not None:
            self.line(
                "Quality score",
                _fixed(quality, 2)
                + (f" (limit {_fmt(limits[0])})" if limits[0] is not None else ""),
            )
        elif limits[0] is not None:
            self.line("Quality limit", _fmt(limits[0]))
        for label, feature, limit in zip(
            ("Source", "Size (megapixels)"),
            ("provenance", "resolution"),
            limits[1:],
            strict=True,
        ):
            value = self.feature(feature)
            if value is not None:
                self.line(
                    label,
                    _fmt(value) + (f" (limit {_fmt(limit)})" if limit is not None else ""),
                )

    def _no_text(self, _detail: str | None) -> None:
        # The run's text profile is named in the run page's header.
        _, name = _profile(self.row)
        self.sentence = (
            "No confident text detected; the text profile requires a title."
            if name
            else "No confident text detected."
        )

    def _no_title(self, _detail: str | None) -> None:
        self.sentence = "Text was detected, but none matched the title."
        self.line("Expected title", self.title)

    def _text_heavy(self, _detail: str | None) -> None:
        self.sentence = "More text than the profile allows."
        if not self.classified:
            # The pieces read are listed; which of them counted is not recorded.
            self.lack("Counted text")
            return
        counted = sum(1 for region in self.regions if region.counted is True)
        most = self.ocr_limit("max_residual_boxes")
        share = self.ocr_limit("max_residual_area_fraction")
        # Said under the text read, as what it adds up to.
        self.text_summary.append(Line("Counted", str(counted)))
        if most is not None:
            self.text_summary.append(Line("Allowed", _fmt(most, 0)))
        if (most is None or counted <= most) and share is not None:
            # Within the count, so the area the text covers is what the gate refused.
            self.text_summary.append(Line("Coverage limit", f"{_fmt(share * 100, 1)}%"))
            self.lack("Text coverage")

    def _format_blocklist(self, _detail: str | None) -> None:
        self.sentence = "Format mark detected (4K, IMAX, Blu-ray, …)."

    def _missing_required(self, _detail: str | None) -> None:
        self.sentence = "Text the profile requires was not read."

    def _has_title(self, _detail: str | None) -> None:
        self.sentence = "Title detected; the text profile requires none."

    def _download_error(self, detail: str | None) -> None:
        self.sentence = "Download failed."
        self.line("Error", _scrub(detail) if detail else None)

    def _feature_error(self, detail: str | None) -> None:
        self.sentence = "Measurement failed."
        self.line("Error", _scrub(detail) if detail else None)

    def _ocr_error(self, detail: str | None) -> None:
        self.sentence = "Text detection failed."
        self.line("Error", _scrub(detail) if detail else None)

    def _ocr_rejected(self, _detail: str | None) -> None:
        self.sentence = "Removed by the text gate; no reason recorded."

    # The end.

    def done(self) -> Explanation:
        drawable = (
            "document_preprocessor" in self.ocr and self.ocr.get("document_preprocessor") is False
        )
        has_boxes = self.title_area is not None or any(r.polygon for r in self.regions)
        if self.read and not self.classified and self.regions and self.group != RANKED:
            self.lack("Text classification")
        regions, title_area = self.regions, self.title_area
        if not drawable:
            # The older reader's boxes are in a turned frame: never handed out to be drawn.
            regions = [replace(region, polygon=None) for region in regions]
            title_area = None
        return Explanation(
            group=self.group,
            heading=heading(self.group),
            tag=self.tag,
            sentence=self.sentence,
            lines=self.lines,
            regions=regions,
            text_summary=self.text_summary,
            title_area=title_area,
            drawable=drawable,
            drawable_note=None if drawable or not has_boxes else OLD_READER_NOTE,
            missing=self.missing,
            same_as=self.same_as,
        )


def unreadable(reason: str | None, rank: int | None, why: str) -> Explanation:
    """What the row in the database alone says, when the run's record cannot be read.

    With no sentence to say it, the short tag is given as a line where it tells two cases of
    one section apart (a duplicate's same file or same picture, say)."""
    group, tag = classify(reason, rank)
    return Explanation(
        group=group,
        heading=heading(group),
        tag=tag,
        sentence=None,
        lines=[Line("Reason", tag)] if tag and group in _TOLD_APART else [],
        drawable=False,
        missing=[why],
    )


def run_text_profile(payload: Any) -> str | None:
    """The text profile a run's text gate used, by its name, from the run's archive.

    Each candidate the reader saw records the profile it was read with; a run uses one
    profile for its movie, so the most common one is given (the first seen on a tie), and
    nothing when no candidate reached the reader. A built-in is named by its current
    name (``pipeline.text_profiles.BUILTINS``), whatever the archive recorded, so a run
    from before it was renamed ("Title Only") reads as one made now.
    """
    ledger = _mapping(_mapping(payload).get("diagnostic_ledger"))
    rows = ledger.get("candidates")
    names: Counter[str] = Counter()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, Mapping):
            continue
        profile_id, name = _profile(row)
        builtin = BUILTINS.get(profile_id) if isinstance(profile_id, str) else None
        if label := (builtin.name if builtin else name or profile_id):
            names[label] += 1
    return names.most_common(1)[0][0] if names else None


def gate_title(payload: Any) -> str | None:
    """The title a run's text gate looked for, from the run's archive alone.

    The gate matches a movie against the subject's title, which the archive keeps as its
    ``title``; another title (``ocr_title``) is passed only for a season's poster, and the
    archive does not keep it. So the archive's ``title`` is given for a movie's run and for
    no other kind.
    """
    archive = _mapping(payload)
    title = archive.get("title")
    if archive.get("media_type") != "movie" or not isinstance(title, str) or not title.strip():
        return None
    return title


def find_row(payload: Any, source_file: str) -> Mapping[str, Any] | None:
    """The ledger row of the candidate whose TMDB file name is ``source_file``."""
    ledger = _mapping(_mapping(payload).get("diagnostic_ledger"))
    rows = ledger.get("candidates")
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, Mapping) and row.get("orig_filename") == source_file:
            return row
    return None
