"""Explaining a run's candidate from made-up ledger rows: every section, details after a colon,
unknown codes, rows that hold little, the older reader, and ranked rows."""

from __future__ import annotations

import re
from typing import Any

import pytest

from marquee.artwork import evidence

CONFIG: dict[str, Any] = {
    "gates": {
        "min_width": 640,
        "min_aesthetic": 4.25,
        "min_knn_sim": 0.375,
        "fan_junk_max_aesthetic": 4.75,
        "fan_junk_max_provenance": 0.55,
        "fan_junk_max_resolution_mp": 1.25,
    },
    "ocr": {
        "max_residual_boxes": 1,
        "max_residual_area_fraction": 0.035,
        "document_preprocessor": False,
    },
    "dedup_min_poster_width": 480,
}
OLD_CONFIG: dict[str, Any] = {**CONFIG, "ocr": {"max_residual_boxes": 1}}
PROFILE = {"id": "title_only", "name": "Title Only"}

BOX = [[10.0, 20.0], [110.0, 20.0], [110.0, 44.0], [10.0, 44.0]]
TITLE = [[0.0, 300.0], [400.0, 300.0], [400.0, 380.0], [0.0, 380.0]]


def _ocr_row(reason: str | None, **values: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "orig_filename": "made-up.jpg",
        "stage_reached": "ocr",
        "rejection_reason": reason,
        "rank": None,
        "ocr_detected_text": "zephyr quill a tale of brass",
        "ocr_title_bbox": TITLE,
        "ocr_residual_boxes": [
            {"text": "a tale of brass", "confidence": 0.91, "bbox": BOX, "geometry_valid": True},
            {"text": "mm", "confidence": 0.71, "bbox": BOX, "geometry_valid": False},
        ],
        "ocr_display_regions": [
            {
                "text": "ZEPHYR QUILL",
                "confidence": 0.97,
                "category": "title",
                "is_title": True,
                "counts_toward_rejection": False,
            },
            {
                "text": "a tale of brass",
                "confidence": 0.91,
                "category": "tagline",
                "is_title": False,
                "counts_toward_rejection": True,
            },
            {
                "text": "mm",
                "confidence": 0.71,
                "category": "other",
                "is_title": False,
                "counts_toward_rejection": False,
                "is_second_read": True,
            },
        ],
        "ocr_text_profile": PROFILE,
        "raw_features": {"aesthetic": 5.125, "knn_sim": 0.6125},
    }
    row.update(values)
    return row


def _numbers(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        return [n for item in value.values() for n in _numbers(item)]
    if isinstance(value, list):
        return [float(len(value))] + [n for item in value for n in _numbers(item)]
    return []


def _assert_numbers_from(found: evidence.Explanation, row: dict, config: dict) -> None:
    """Every number in the sentence is in the row or its config (as given, or as a percent),
    or is a count of the row's own regions that counted."""
    known = _numbers(row) + _numbers(config)
    known.append(float(sum(1 for r in found.regions if r.counted is True)))
    for number in re.findall(r"\d+(?:\.\d+)?", found.sentence or ""):
        places = len(number.partition(".")[2])
        tolerance = 0.5 * 10**-places + 1e-9
        value = float(number)
        assert any(
            abs(v - value) <= tolerance or abs(v * 100 - value) <= tolerance for v in known
        ), f"{number} in {found.sentence!r} is not in the record"


SECTION_ROWS: list[tuple[str, dict[str, Any], str, str]] = [
    (
        "duplicate",
        {"rejection_reason": "dedup_sha256", "dedup_kept": "kept.jpg", "stage_reached": "dedup"},
        "Same file",
        "byte for byte the same file as another poster of this run, which was kept",
    ),
    (
        "duplicate",
        {"rejection_reason": "dedup_phash", "stage_reached": "phash"},
        "Same picture",
        "looks the same as another poster",
    ),
    ("too_small", {"rejection_reason": "resolution_floor"}, "Too narrow", "minimum of 640 px"),
    ("too_small", {"rejection_reason": "dedup_min_width"}, "Too narrow", "minimum of 480 px"),
    (
        "off_style",
        {"rejection_reason": "off_style_floor", "raw_features": {"knn_sim": 0.3125}},
        "Far from your taste",
        "taste match is 0.312, under this run's floor of 0.375",
    ),
    ("no_text", {"rejection_reason": "no_text"}, "No text read", "no text it was sure of"),
    ("no_title", {"rejection_reason": "no_title"}, "Title not read", "none of it matched"),
    ("other_text", {"rejection_reason": "text_heavy"}, "Other text", "counts against it"),
    ("format_badge", {"rejection_reason": "format_blocklist"}, "Format badge", "format mark"),
    ("title_excluded", {"rejection_reason": "has_title"}, "Has a title", "wants no title"),
    (
        "quality_floor",
        {"rejection_reason": "aesthetic_floor", "raw_features": {"aesthetic": 3.875}},
        "Low quality score",
        "quality score is 3.88, under this run's floor of 4.25",
    ),
    (
        "quality_floor",
        {
            "rejection_reason": "fan_junk_combo",
            "raw_features": {"aesthetic": 4.5, "provenance": 0.25, "resolution": 0.5},
        },
        "Low on three counts",
        "all under this run's limits",
    ),
    (
        "not_processed",
        {"rejection_reason": "download_error: timed out", "stage_reached": "fetch"},
        "Download failed",
        "download from TMDB failed",
    ),
    (
        "not_processed",
        {"rejection_reason": "feature_error: bad tensor"},
        "Could not be measured",
        "measures the poster failed",
    ),
    ("not_processed", {"rejection_reason": "ocr_error"}, "Could not be read", "reader failed"),
]


@pytest.mark.parametrize(("section", "values", "tag", "words"), SECTION_ROWS)
def test_every_section_is_explained_with_the_runs_own_numbers(
    section: str, values: dict[str, Any], tag: str, words: str
) -> None:
    row = _ocr_row(**{"reason": None}, **values)
    found = evidence.explain(row, CONFIG)

    assert (found.group, found.tag) == (section, tag)
    assert found.heading == next(s.label for s in evidence.SECTIONS if s.key == section)
    assert found.sentence is not None and words in found.sentence
    _assert_numbers_from(found, row, CONFIG)
    assert evidence.classify(values["rejection_reason"], None) == (section, tag)


def test_a_detail_after_the_colon_is_evidence_and_never_a_local_path() -> None:
    row = _ocr_row(
        "download_error: cannot write /data/runs/00000001-x/a.jpg from https://image.tmdb.org/t/p/a"
    )
    found = evidence.explain(row, CONFIG)

    assert found.group == "not_processed"
    error = next(line.value for line in found.lines if line.label == "Error")
    assert "/data/runs" not in error
    assert "https://image.tmdb.org/t/p/a" in error


def test_an_unknown_code_goes_to_other_with_the_code_itself_and_never_raises() -> None:
    found = evidence.explain(_ocr_row("brand_new_gate: 3 sparkles"), CONFIG)

    assert (found.group, found.tag) == ("other", "brand_new_gate")
    assert found.heading == "Other"
    assert ("Engine's code", "brand_new_gate") in [(x.label, x.value) for x in found.lines]
    assert ("Detail", "3 sparkles") in [(x.label, x.value) for x in found.lines]
    assert evidence.classify("", None) == ("other", evidence.NO_REASON)
    assert evidence.classify(None, None) == ("other", evidence.NO_REASON)


@pytest.mark.parametrize(
    "row",
    [
        {},
        {"rejection_reason": 7, "rank": "1", "raw_features": [], "ocr_display_regions": "x"},
        {"rejection_reason": "text_heavy", "ocr_residual_boxes": [None, {"text": 3}]},
        {"rejection_reason": "aesthetic_floor", "raw_features": {"aesthetic": float("nan")}},
        {"rejection_reason": "text_heavy", "ocr_title_bbox": [[1, 2], [3]]},
    ],
)
def test_a_row_of_the_wrong_shape_never_raises(row: dict[str, Any]) -> None:
    found = evidence.explain(row, {"gates": "nope"})
    assert found.group in {s.key for s in evidence.SECTIONS} | {evidence.RANKED}


def test_a_row_with_no_ocr_fields_lists_no_text_and_says_what_is_missing() -> None:
    row = {"rejection_reason": "aesthetic_floor", "stage_reached": "gate"}
    found = evidence.explain(row, CONFIG)

    assert found.regions == [] and found.title_area is None
    assert "Read" not in [line.label for line in found.lines]
    assert found.sentence == (
        "Its quality score is under this run's floor, and its taste match was not close "
        "enough to let it through."
    )
    assert "The values it was measured on" in found.missing


def test_a_threshold_the_record_does_not_hold_is_not_quoted() -> None:
    found = evidence.explain(
        _ocr_row("aesthetic_floor", raw_features={"aesthetic": 3.5}), {"gates": {}}
    )
    assert found.sentence is not None and "floor of" not in found.sentence
    assert "Quality floor" not in [line.label for line in found.lines]


def test_text_heavy_quotes_the_limits_only_for_a_built_in_profile() -> None:
    custom = _ocr_row("text_heavy", ocr_text_profile={"id": "my_custom", "name": "Mine"})
    found = evidence.explain(custom, CONFIG)
    assert found.sentence == "1 piece of text besides the title counts against it."

    # One counted region and one allowed: the area was the limit, which the record does not
    # measure.
    built_in = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    assert built_in.sentence is not None and "3.5%" in built_in.sentence
    assert "How much of the poster that text covers" in built_in.missing

    over = dict(CONFIG, ocr={**CONFIG["ocr"], "max_residual_boxes": 0})
    found = evidence.explain(_ocr_row("text_heavy"), over)
    assert found.sentence == (
        "1 piece of text besides the title counts against it; this run allows 0."
    )


def test_regions_carry_their_kind_whether_they_counted_and_their_polygon() -> None:
    found = evidence.explain(_ocr_row("text_heavy"), CONFIG)

    title, tagline, second = found.regions
    assert (title.kind, title.counted, title.polygon) == ("Title", False, None)
    assert (tagline.kind, tagline.counted) == ("Tagline", True)
    assert tagline.polygon == [tuple(p) for p in BOX]
    # A box whose geometry the reader called invalid is listed and never drawn.
    assert (second.kind, second.counted, second.polygon) == ("Other text", False, None)
    assert second.note == "A second read of the title, set aside"
    assert found.title_area == [tuple(p) for p in TITLE]
    assert found.drawable and found.drawable_note is None


def test_without_display_regions_the_leftover_boxes_are_listed_unclassified() -> None:
    row = _ocr_row("text_heavy", ocr_display_regions=None)
    found = evidence.explain(row, CONFIG)

    assert [(r.text, r.kind, r.counted) for r in found.regions] == [
        ("a tale of brass", "Other text", None),
        ("mm", "Other text", None),
    ]
    assert "Which pieces of text counted against it" in found.missing
    assert found.sentence == "Text besides the title was read on it: 2 pieces."


def test_an_old_reader_run_lists_its_text_but_hands_out_no_polygon() -> None:
    found = evidence.explain(_ocr_row("text_heavy"), OLD_CONFIG)

    assert not found.drawable
    assert found.drawable_note == evidence.OLD_READER_NOTE
    assert found.title_area is None
    assert all(region.polygon is None for region in found.regions)
    assert [region.text for region in found.regions] == ["ZEPHYR QUILL", "a tale of brass", "mm"]


def test_a_ranked_row_says_where_it_ranked_and_what_it_was_measured_on() -> None:
    row = _ocr_row(
        None,
        rank=1,
        stage_reached="ranked",
        final_score=0.8125,
        stack_rank=2,
        stack_label="B",
        stack_size=3,
    )
    found = evidence.explain(row, CONFIG)

    assert (found.group, found.heading, found.tag) == ("ranked", "Ranked", None)
    assert found.sentence == "It passed every gate and is the run's top pick."
    # The page takes the score and the design from the run response and what was read from
    # the regions: the one line is what the record measured.
    assert [(line.label, line.value) for line in found.lines] == [
        ("Quality", "5.12 · Taste match 0.613")
    ]
    assert [region.text for region in found.regions] == ["ZEPHYR QUILL", "a tale of brass", "mm"]
    assert found.missing == []
    assert evidence.explain({**row, "rank": 4}, CONFIG).sentence == (
        "It passed every gate and ranked 4."
    )


def test_a_removed_row_ends_with_what_was_read_and_its_quality_line() -> None:
    found = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    labels = [line.label for line in found.lines]
    assert labels[-2:] == ["Read", "Quality"]
    assert "Text profile" not in labels
    floor = evidence.explain(
        _ocr_row("aesthetic_floor", raw_features={"aesthetic": 3.875, "knn_sim": 0.5}), CONFIG
    )
    assert [(x.label, x.value) for x in floor.lines] == [
        ("Quality floor", "4.25"),
        ("Read", "zephyr quill a tale of brass"),
        ("Quality", "3.88 · Taste match 0.500"),
    ]


def test_the_runs_text_profile_is_the_one_its_rows_were_read_with() -> None:
    rows = [
        {"ocr_text_profile": {"id": "title_only", "name": "Title Only"}},
        {"ocr_text_profile": {"id": "title_only", "name": "Title Only"}},
        {"ocr_text_profile": {"id": "mine"}},
        {"rejection_reason": "resolution_floor"},
        "junk",
    ]
    payload = {"diagnostic_ledger": {"candidates": rows}}
    assert evidence.run_text_profile(payload) == "Title Only"
    assert evidence.run_text_profile({"diagnostic_ledger": {"candidates": rows[3:]}}) is None
    assert evidence.run_text_profile(None) is None
    assert evidence.run_text_profile([]) is None


def test_a_value_just_under_its_floor_never_reads_as_equal() -> None:
    row = _ocr_row("off_style_floor", raw_features={"knn_sim": 0.37498})
    found = evidence.explain(row, CONFIG)
    assert found.sentence == "Its taste match is 0.37498, under this run's floor of 0.375."
    assert ("Taste match", "0.37498") in [(x.label, x.value) for x in found.lines]


def test_outside_a_personalized_run_the_floor_has_no_taste_rescue() -> None:
    row = _ocr_row("aesthetic_floor", raw_features={"aesthetic": 4.0})
    found = evidence.explain(row, CONFIG, mode="neutral")
    assert found.sentence == "Its quality score is 4.00, under this run's floor of 4.25."
    assert found.missing == []


def test_group_counts_follow_the_section_order_and_leave_ranked_out() -> None:
    counts = evidence.group_counts(
        ["ranked", "other", "other_text", "duplicate", "other_text", "ranked"]
    )
    assert [(g.key, g.count) for g in counts] == [
        ("duplicate", 1),
        ("other_text", 2),
        ("other", 1),
    ]


def test_a_record_that_cannot_be_read_gives_the_rows_reason_alone() -> None:
    found = evidence.unreadable("text_heavy", None, "gone")
    assert (found.group, found.tag, found.sentence, found.missing) == (
        "other_text",
        "Other text",
        None,
        ["gone"],
    )


def test_find_row_by_file_name() -> None:
    payload = {"diagnostic_ledger": {"candidates": [{"orig_filename": "a.jpg"}, "junk"]}}
    assert evidence.find_row(payload, "a.jpg") == {"orig_filename": "a.jpg"}
    assert evidence.find_row(payload, "b.jpg") is None
    assert evidence.find_row(["not", "a", "dict"], "a.jpg") is None


@pytest.mark.parametrize("reason", ["format_blocklist", "no_title", "no_text", "has_title"])
def test_outside_other_text_a_region_never_says_whether_it_counted(reason: str) -> None:
    found = evidence.explain(_ocr_row(reason), CONFIG)

    assert [r.counted for r in found.regions] == [None, None, None]
    assert all(r.note != "Did not count" for r in found.regions)
    # A note that says what the reader did with a piece stays.
    assert found.regions[2].note == "A second read of the title, set aside"


def test_other_text_and_ranked_posters_keep_whether_each_region_counted() -> None:
    removed = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    assert [r.counted for r in removed.regions] == [False, True, False]

    row = _ocr_row(None, rank=2, stage_reached="ranked")
    row["ocr_display_regions"][1]["counts_toward_rejection"] = False
    ranked = evidence.explain(row, CONFIG)
    assert [r.counted for r in ranked.regions] == [False, False, False]
    assert ranked.regions[1].note == "Did not count"


def test_no_title_names_the_title_the_gate_looked_for_from_the_record() -> None:
    payload = {"title": "Zephyr Quill", "media_type": "movie"}
    found = evidence.explain(_ocr_row("no_title"), CONFIG, title=evidence.gate_title(payload))
    assert ("Title it looked for", "Zephyr Quill") in [(x.label, x.value) for x in found.lines]

    # No title in the record, or a kind whose gate may look for another title: no line.
    for record in ({"media_type": "movie"}, {"title": "Zephyr Quill", "media_type": "show"}, {}):
        assert evidence.gate_title(record) is None
        found = evidence.explain(_ocr_row("no_title"), CONFIG, title=evidence.gate_title(record))
        assert "Title it looked for" not in [line.label for line in found.lines]
    # Other sections do not name it.
    other = evidence.explain(_ocr_row("text_heavy"), CONFIG, title="Zephyr Quill")
    assert "Title it looked for" not in [line.label for line in other.lines]


def test_the_older_readers_note_does_not_point_at_where_the_list_stands() -> None:
    note = evidence.explain(_ocr_row("text_heavy"), OLD_CONFIG).drawable_note
    assert note == evidence.OLD_READER_NOTE
    assert "below" not in note and "above" not in note
