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
    """Every number in the sentence, the lines, and the summary under the text is in the row
    or its config (as given, or as a percent), or is a count of the row's own regions that
    counted."""
    known = _numbers(row) + _numbers(config)
    known.append(float(sum(1 for r in found.regions if r.counted is True)))
    said = [found.sentence or ""] + [line.value for line in (*found.lines, *found.text_summary)]
    for text in said:
        for number in re.findall(r"\d+(?:\.\d+)?", text):
            places = len(number.partition(".")[2])
            tolerance = 0.5 * 10**-places + 1e-9
            value = float(number)
            assert any(
                abs(v - value) <= tolerance or abs(v * 100 - value) <= tolerance for v in known
            ), f"{number} in {text!r} is not in the record"


SECTION_ROWS: list[tuple[str, dict[str, Any], str, str]] = [
    (
        "duplicate",
        {"rejection_reason": "dedup_sha256", "dedup_kept": "kept.jpg", "stage_reached": "dedup"},
        "Same file",
        "Identical file to another poster, which was kept",
    ),
    (
        "duplicate",
        {"rejection_reason": "dedup_phash", "stage_reached": "phash"},
        "Same picture",
        "Visually identical to another poster",
    ),
    (
        "too_small",
        {"rejection_reason": "resolution_floor"},
        "Too narrow",
        "minimum width (640 px). Not downloaded",
    ),
    ("too_small", {"rejection_reason": "dedup_min_width"}, "Too narrow", "minimum width (480 px)"),
    (
        "off_style",
        {"rejection_reason": "off_style_floor", "raw_features": {"knn_sim": 0.3125}},
        "Low taste match",
        "Taste match below the minimum",
    ),
    ("no_text", {"rejection_reason": "no_text"}, "No text found", "No confident text detected"),
    ("no_title", {"rejection_reason": "no_title"}, "No title found", "none matched"),
    (
        "other_text",
        {"rejection_reason": "text_heavy"},
        "Excess text",
        "More text than the profile allows",
    ),
    (
        "format_badge",
        {"rejection_reason": "format_blocklist"},
        "Format badge",
        "Format mark detected",
    ),
    (
        "missing_required",
        {"rejection_reason": "missing_required"},
        "Required text missing",
        "Text the profile requires was not read.",
    ),
    (
        "title_excluded",
        {"rejection_reason": "has_title"},
        "Title present",
        "the text profile requires none",
    ),
    (
        "quality_floor",
        {"rejection_reason": "aesthetic_floor", "raw_features": {"aesthetic": 3.875}},
        "Low aesthetic score",
        "Aesthetic score below the minimum",
    ),
    (
        "quality_floor",
        {
            "rejection_reason": "fan_junk_combo",
            "raw_features": {"aesthetic": 4.5, "provenance": 0.25, "resolution": 0.5},
        },
        "Low score, rating, and size",
        "Aesthetic score, TMDB rating, and size are all below their limits",
    ),
    (
        "not_processed",
        {"rejection_reason": "download_error: timed out", "stage_reached": "fetch"},
        "Download failed",
        "Download failed",
    ),
    (
        "not_processed",
        {"rejection_reason": "feature_error: bad tensor"},
        "Measurement failed",
        "Measurement failed",
    ),
    (
        "not_processed",
        {"rejection_reason": "ocr_error"},
        "Text detection failed",
        "Text detection failed",
    ),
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
    assert ("Reason code", "brand_new_gate") in [(x.label, x.value) for x in found.lines]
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
        "Aesthetic score below the minimum, and the taste match is not strong enough for "
        "the lower minimum."
    )
    assert "Measured values" in found.missing


def test_a_threshold_the_record_does_not_hold_is_not_quoted() -> None:
    found = evidence.explain(
        _ocr_row("aesthetic_floor", raw_features={"aesthetic": 3.5}), {"gates": {}}
    )
    assert found.sentence is not None and not re.search(r"\d", found.sentence)
    assert [(line.label, line.value) for line in found.lines] == [("Aesthetic score", "3.50")]


def test_text_heavy_quotes_the_limits_only_for_a_built_in_profile() -> None:
    def summary(found: evidence.Explanation) -> list[tuple[str, str]]:
        return [(line.label, line.value) for line in found.text_summary]

    custom = _ocr_row("text_heavy", ocr_text_profile={"id": "my_custom", "name": "Mine"})
    found = evidence.explain(custom, CONFIG)
    assert found.sentence == "More text than the profile allows."
    assert summary(found) == [("Counted", "1")]

    # One counted region and one allowed: the area was the limit, which the record does not
    # measure; the limit the sentence used to give is kept as a value.
    built_in = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    assert summary(built_in) == [("Counted", "1"), ("Allowed", "1"), ("Coverage limit", "3.5%")]
    assert "Text coverage" in built_in.missing

    over = dict(CONFIG, ocr={**CONFIG["ocr"], "max_residual_boxes": 0})
    found = evidence.explain(_ocr_row("text_heavy"), over)
    assert found.sentence == "More text than the profile allows."
    assert summary(found) == [("Counted", "1"), ("Allowed", "0")]


def test_regions_carry_their_kind_whether_they_counted_and_their_polygon() -> None:
    found = evidence.explain(_ocr_row("text_heavy"), CONFIG)

    title, tagline, second = found.regions
    assert (title.kind, title.counted, title.polygon) == ("Title", False, None)
    assert (tagline.kind, tagline.counted) == ("Tagline", True)
    assert tagline.polygon == [tuple(p) for p in BOX]
    # A box whose geometry the reader called invalid is listed and never drawn.
    assert (second.kind, second.counted, second.polygon) == ("Unclassified", False, None)
    assert second.note == "Repeated title reading · Ignored"
    assert found.title_area == [tuple(p) for p in TITLE]
    assert found.drawable and found.drawable_note is None


def test_without_display_regions_the_leftover_boxes_are_listed_unclassified() -> None:
    row = _ocr_row("text_heavy", ocr_display_regions=None)
    found = evidence.explain(row, CONFIG)

    assert [(r.text, r.kind, r.counted) for r in found.regions] == [
        ("a tale of brass", "Unclassified", None),
        ("mm", "Unclassified", None),
    ]
    assert "Counted text" in found.missing
    assert found.sentence == "More text than the profile allows."
    assert found.text_summary == []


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
    assert found.sentence == "It passed the text check and is the run's top pick."
    # The page takes the score and its parts from the run response and what was read from
    # the regions: a ranked poster has no lines of its own.
    assert found.lines == []
    assert [region.text for region in found.regions] == ["ZEPHYR QUILL", "a tale of brass", "mm"]
    assert found.missing == []
    assert evidence.explain({**row, "rank": 4}, CONFIG).sentence == (
        "It passed the text check and ranked 4."
    )


def test_a_removed_rows_lines_are_its_reasons_own_values() -> None:
    # What was read is in the regions; the quality score and taste match are lines only where
    # they are the reason.
    def lines(reason: str, **values: Any) -> list[tuple[str, str]]:
        found = evidence.explain(_ocr_row(reason, **values), CONFIG)
        return [(line.label, line.value) for line in found.lines]

    assert lines("text_heavy") == []
    assert lines("no_title") == []
    assert lines("no_text") == []
    assert lines("aesthetic_floor", raw_features={"aesthetic": 3.875, "knn_sim": 0.5}) == [
        ("Aesthetic score", "3.88"),
        ("Minimum aesthetic score", "4.25"),
    ]
    assert lines("off_style_floor", raw_features={"aesthetic": 5.5, "knn_sim": 0.25}) == [
        ("Taste match", "0.250"),
        ("Minimum taste match", "0.375"),
    ]
    assert lines(
        "fan_junk_combo",
        raw_features={"aesthetic": 4.5, "provenance": 0.25, "resolution": 0.5, "knn_sim": 0.5},
    ) == [
        ("Aesthetic score", "4.50 (limit 4.75)"),
        ("TMDB rating", "0.25 (limit 0.55)"),
        ("Size (megapixels)", "0.5 (limit 1.25)"),
    ]
    for _section, values, _tag, _words in SECTION_ROWS:
        found = evidence.explain(_ocr_row(**{"reason": None}, **values), CONFIG)
        assert not {"Read", "Quality", "Unsure reads"} & {line.label for line in found.lines}
        if found.group != "other_text":
            assert found.text_summary == []


def test_other_texts_counts_sum_up_the_text_read_under_it() -> None:
    found = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    assert [(line.label, line.value) for line in found.text_summary] == [
        ("Counted", "1"),
        ("Allowed", "1"),
        ("Coverage limit", "3.5%"),
    ]
    # A profile whose limits the record does not hold: the count alone.
    custom = _ocr_row("text_heavy", ocr_text_profile={"id": "custom", "name": "Custom"})
    assert [line.label for line in evidence.explain(custom, CONFIG).text_summary] == ["Counted"]


def test_the_runs_text_profile_is_the_one_its_rows_were_read_with() -> None:
    rows = [
        {"ocr_text_profile": {"id": "title_only", "name": "Title Only"}},
        {"ocr_text_profile": {"id": "title_only", "name": "Title Only"}},
        {"ocr_text_profile": {"id": "mine"}},
        {"rejection_reason": "resolution_floor"},
        "junk",
    ]
    payload = {"diagnostic_ledger": {"candidates": rows}}
    # A built-in is named as it is named now (below).
    assert evidence.run_text_profile(payload) == "Title only"
    assert evidence.run_text_profile({"diagnostic_ledger": {"candidates": rows[3:]}}) is None
    assert evidence.run_text_profile(None) is None
    assert evidence.run_text_profile([]) is None


@pytest.mark.parametrize(
    ("recorded", "shown"),
    [
        ({"id": "title_only", "name": "Title Only"}, "Title only"),
        ({"id": "textless", "name": "Textless"}, "Textless"),
        ({"id": "textless"}, "Textless"),
        ({"id": "custom-4", "name": "Title and studio"}, "Title and studio"),
        ({"id": "custom", "name": "Custom (title, studio)"}, "Custom (title, studio)"),
    ],
)
def test_a_built_in_is_named_by_its_current_name_whatever_the_archive_says(
    recorded: dict[str, str], shown: str
) -> None:
    """A run from before the built-in was renamed recorded "Title Only"; the run page says
    the name it has now. A custom profile keeps the name its run recorded."""
    rows = [{"ocr_text_profile": recorded}]
    assert evidence.run_text_profile({"diagnostic_ledger": {"candidates": rows}}) == shown


def test_a_value_just_under_its_floor_never_reads_as_equal() -> None:
    row = _ocr_row("off_style_floor", raw_features={"knn_sim": 0.37498})
    found = evidence.explain(row, CONFIG)
    assert found.sentence == "Taste match below the minimum."
    assert [(x.label, x.value) for x in found.lines] == [
        ("Taste match", "0.37498"),
        ("Minimum taste match", "0.375"),
    ]


def test_outside_a_personalized_run_the_floor_has_no_taste_rescue() -> None:
    row = _ocr_row("aesthetic_floor", raw_features={"aesthetic": 4.0})
    found = evidence.explain(row, CONFIG, mode="neutral")
    assert found.sentence == "Aesthetic score below the minimum."
    assert [(x.label, x.value) for x in found.lines] == [
        ("Aesthetic score", "4.00"),
        ("Minimum aesthetic score", "4.25"),
    ]
    assert found.missing == []


def test_the_sentences_tell_the_cases_of_one_section_apart() -> None:
    def said(reason: str) -> str | None:
        return evidence.explain(_ocr_row(reason), CONFIG).sentence

    assert said("dedup_sha256") != said("dedup_phash")
    assert said("aesthetic_floor") != said("fan_junk_combo")
    assert len({said("download_error"), said("feature_error"), said("ocr_error")}) == 3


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
        "Excess text",
        None,
        ["gone"],
    )
    # The section's name says it all: no line.
    assert found.lines == []


@pytest.mark.parametrize(
    ("reason", "tag"),
    [
        ("dedup_sha256", "Same file"),
        ("dedup_phash", "Same picture"),
        ("aesthetic_floor", "Low aesthetic score"),
        ("fan_junk_combo", "Low score, rating, and size"),
        ("download_error: timed out", "Download failed"),
        ("feature_error", "Measurement failed"),
        ("ocr_error", "Text detection failed"),
        ("brand_new_gate", "brand_new_gate"),
    ],
)
def test_with_no_sentence_the_tag_that_tells_cases_apart_is_a_line(reason: str, tag: str) -> None:
    found = evidence.unreadable(reason, None, "gone")
    assert found.sentence is None
    assert [(line.label, line.value) for line in found.lines] == [("Reason", tag)]


def test_find_row_by_file_name() -> None:
    payload = {"diagnostic_ledger": {"candidates": [{"orig_filename": "a.jpg"}, "junk"]}}
    assert evidence.find_row(payload, "a.jpg") == {"orig_filename": "a.jpg"}
    assert evidence.find_row(payload, "b.jpg") is None
    assert evidence.find_row(["not", "a", "dict"], "a.jpg") is None


@pytest.mark.parametrize("reason", ["format_blocklist", "no_title", "no_text", "has_title"])
def test_outside_other_text_a_region_never_says_whether_it_counted(reason: str) -> None:
    found = evidence.explain(_ocr_row(reason), CONFIG)

    assert [r.counted for r in found.regions] == [None, None, None]
    assert all(r.note in (None, "Repeated title reading · Ignored") for r in found.regions)
    # A note that says what the reader did with a piece stays.
    assert found.regions[2].note == "Repeated title reading · Ignored"


def test_other_text_and_ranked_posters_keep_whether_each_region_counted() -> None:
    removed = evidence.explain(_ocr_row("text_heavy"), CONFIG)
    assert [r.counted for r in removed.regions] == [False, True, False]

    row = _ocr_row(None, rank=2, stage_reached="ranked")
    row["ocr_display_regions"][1]["counts_toward_rejection"] = False
    ranked = evidence.explain(row, CONFIG)
    assert [r.counted for r in ranked.regions] == [False, False, False]
    # Whether it counted is its `counted` (the page's swatch); no note says it again.
    assert ranked.regions[1].note is None


def test_no_title_names_the_title_the_gate_looked_for_from_the_record() -> None:
    payload = {"title": "Zephyr Quill", "media_type": "movie"}
    found = evidence.explain(_ocr_row("no_title"), CONFIG, title=evidence.gate_title(payload))
    assert ("Expected title", "Zephyr Quill") in [(x.label, x.value) for x in found.lines]

    # No title in the record, or a kind whose gate may look for another title: no line.
    for record in ({"media_type": "movie"}, {"title": "Zephyr Quill", "media_type": "show"}, {}):
        assert evidence.gate_title(record) is None
        found = evidence.explain(_ocr_row("no_title"), CONFIG, title=evidence.gate_title(record))
        assert "Expected title" not in [line.label for line in found.lines]
    # Other sections do not name it.
    other = evidence.explain(_ocr_row("text_heavy"), CONFIG, title="Zephyr Quill")
    assert "Expected title" not in [line.label for line in other.lines]


def test_the_older_readers_note_does_not_point_at_where_the_list_stands() -> None:
    note = evidence.explain(_ocr_row("text_heavy"), OLD_CONFIG).drawable_note
    assert note == evidence.OLD_READER_NOTE
    assert "below" not in note and "above" not in note


def test_aesthetic_floor_uses_recorded_taste_rescue_thresholds() -> None:
    config = {
        "gates": {
            "min_aesthetic": 4.5,
            "aesthetic_rescue_knn": 0.55,
            "min_aesthetic_rescued": 2.0,
        },
        "weights": {"knn_sim": 0.2},
    }
    row = _ocr_row("aesthetic_floor", raw_features={"aesthetic": 4.1, "knn_sim": 0.512})
    found = evidence.explain(row, config)

    assert "Minimum for a strong taste match" not in found.missing
    lines = {line.label: line.value for line in found.lines}
    assert lines["Aesthetic score"] == "4.10"
    assert lines["Minimum aesthetic score"] == "4.5"
    assert lines["Taste match"] == "0.512"
    assert lines["Minimum for a strong taste match"] == "0.55"
    assert lines["Minimum aesthetic score, strong taste match"] == "2"


def test_a_format_mark_is_named_and_a_saved_custom_profile_quotes_the_runs_limits() -> None:
    row = _ocr_row("text_heavy")
    row["ocr_display_regions"][2]["category"] = "format"
    row["ocr_text_profile"] = {"id": "custom-4", "name": "Title and studio"}
    found = evidence.explain(row, CONFIG)
    assert found.regions[2].kind == "Format mark"
    assert any(line.label == "Allowed" for line in found.text_summary)
    # The older custom profile carried its own limits, which no record holds.
    row["ocr_text_profile"] = {"id": "custom", "name": "Custom (title, studio)"}
    older = evidence.explain(row, CONFIG)
    assert not any(line.label == "Allowed" for line in older.text_summary)


def test_a_region_another_title_covers_names_that_title() -> None:
    row = _ocr_row(None, rank=3)
    row["ocr_display_regions"][1] |= {
        "is_allowed_extra": True,
        "semantic_source": "title_alias",
        "semantic_span_text": "2010: The Year We Make Contact",
    }
    found = evidence.explain(row, CONFIG)
    assert found.regions[1].kind == "Additional allowed text"
    assert found.regions[1].note == "2010: The Year We Make Contact"
    assert found.regions[0].note is None


def test_a_region_the_movies_own_text_allowed_says_so() -> None:
    row = _ocr_row(None, rank=3)
    row["ocr_display_regions"][1]["is_allowed_extra"] = True
    found = evidence.explain(row, CONFIG)
    assert found.regions[1].kind == "Additional allowed text"
    assert found.regions[0].kind == "Title"
