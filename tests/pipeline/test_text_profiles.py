"""Text profiles as the gate sees them: the elements and rules, the profile's gate payload,
and the gate's classification of season text."""

import pytest

from marquee.pipeline.ocr_filter import (
    PosterTextFilter,
    _DetectedBox,
    _season_category_evidence,
    classify_text_box,
)
from marquee.pipeline.text_profiles import (
    BUILTINS,
    ELEMENT_RULES,
    ELEMENTS,
    TEXTLESS_PROFILE,
    TITLE_ONLY_PROFILE,
    OcrGateContext,
    TextProfile,
    TextProfileError,
    checked_rules,
)


def _box(
    text: str,
    *,
    left: float = 10,
    top: float = 10,
    right: float = 210,
    bottom: float = 60,
    confidence: float = 0.99,
) -> _DetectedBox:
    return _DetectedBox(
        text=text,
        confidence=confidence,
        bbox=((left, top), (right, top), (right, bottom), (left, bottom)),
    )


# ── Elements, rules, and the gate payload ─────────────────────────────────


def test_the_elements_in_their_order_and_the_rules_each_takes():
    assert ELEMENTS == (
        "title",
        "tagline",
        "billing",
        "director",
        "studio",
        "rating",
        "format",
        "other",
    )
    assert ELEMENT_RULES["other"] == ("optional", "not_allowed")
    assert all(ELEMENT_RULES[e] == ("required", "optional", "not_allowed") for e in ELEMENTS[:-1])


def test_rules_keep_only_what_is_allowed_in_element_order():
    assert checked_rules({"studio": "optional", "title": "required", "rating": "not_allowed"}) == {
        "title": "required",
        "studio": "optional",
    }
    assert list(checked_rules({"other": "optional", "title": "optional"})) == ["title", "other"]


@pytest.mark.parametrize(
    "rules",
    [
        {"logo": "optional"},
        {"title": "maybe"},
        {"other": "required"},
        ["title"],
    ],
)
def test_rules_that_are_not_a_profile_are_refused(rules):
    with pytest.raises(TextProfileError):
        checked_rules(rules)


def test_the_built_ins():
    assert set(BUILTINS) == {"title_only", "textless"}
    assert TITLE_ONLY_PROFILE.full_rules() == {
        "title": "required",
        **dict.fromkeys(ELEMENTS[1:], "not_allowed"),
    }
    assert TEXTLESS_PROFILE.full_rules() == dict.fromkeys(ELEMENTS, "not_allowed")


def test_a_built_in_pins_only_its_mode():
    """The payload a built-in hands the gate is the one it handed before custom profiles."""
    assert TITLE_ONLY_PROFILE.gate_payload() == {"mode": "title_only"}
    assert TEXTLESS_PROFILE.gate_payload() == {"mode": "textless"}


def test_a_custom_profile_hands_its_rules():
    profile = TextProfile(
        "custom-3", "Title and studio", False, {"studio": "optional", "title": "required"}
    )
    assert profile.gate_payload() == {
        "mode": "custom",
        "rules": {"title": "required", "studio": "optional"},
    }
    assert profile.id == "custom-3"


def test_poster_text_filter_carries_profile_payload():
    profile = TextProfile("custom-4", "Strict", False, {"title": "required", "tagline": "optional"})
    filt = PosterTextFilter("Dune", profile=profile)
    assert filt.profile_payload == {
        "mode": "custom",
        "rules": {"title": "required", "tagline": "optional"},
    }
    assert filt.task_extras() == {
        "profile": filt.profile_payload,
        "profile_id": "custom-4",
        "profile_name": "Strict",
        "profile_scope": "movie",
    }


def test_the_gate_context_is_title_only_unless_given_and_carries_no_extra_text():
    assert OcrGateContext.default().profile is TITLE_ONLY_PROFILE
    movie = OcrGateContext.from_movie(object())
    assert movie.profile is TITLE_ONLY_PROFILE and movie.extra_allowed == []
    assert OcrGateContext.from_movie(object(), TEXTLESS_PROFILE).profile is TEXTLESS_PROFILE


def test_season_ocr_classification():
    # Verify season designator patterns classify as "season"
    box_s3 = _box("SEASON 3")
    assert (
        classify_text_box(
            box_s3,
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
        )
        == "season"
    )


@pytest.mark.parametrize("text", ["SEASON FIVE", "SEASONFIVE", "FIVE SEASON", "BOOK V"])
def test_expected_written_season_number_classifies_as_season(text: str):
    assert (
        classify_text_box(
            _box(text),
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=5,
        )
        == "season"
    )


def test_split_expected_season_phrase_marks_both_fragments_as_season():
    designator = _box("SEASON", left=10, right=110)
    number = _box("FIVE", left=120, right=210)
    number_evidence, _title_evidence, _edition_evidence = _season_category_evidence(
        [designator, number],
        image_height=750,
        season_number=5,
        season_title=None,
    )
    for box in (designator, number):
        assert (
            classify_text_box(
                box,
                image_w=500,
                image_h=750,
                title_box=None,
                title_tokens=set(),
                director_tokens=set(),
                season_number=5,
                season_number_ids=number_evidence,
            )
            == "season"
        )


def test_stacked_expected_season_phrase_marks_both_fragments_as_season():
    designator = _box("SEASON", left=80, right=220, top=500, bottom=540)
    number = _box("FIVE", left=105, right=195, top=555, bottom=595)
    number_evidence, _title_evidence, _edition_evidence = _season_category_evidence(
        [designator, number],
        image_width=500,
        image_height=750,
        season_number=5,
        season_title=None,
    )
    assert {("season", designator.bbox), ("five", number.bbox)} <= number_evidence


@pytest.mark.parametrize(
    ("number", "text"),
    [(21, "SEASON TWENTY ONE"), (32, "THIRTY SECOND SEASON"), (25, "BOOK XXV")],
)
def test_written_and_roman_season_numbers_above_twenty(number: int, text: str):
    assert (
        classify_text_box(
            _box(text),
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=number,
        )
        == "season"
    )


@pytest.mark.parametrize("text", ["SEASON", "FIVE", "V"])
def test_isolated_expected_season_fragment_is_not_sufficient(text: str):
    assert (
        classify_text_box(
            _box(text),
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=5,
        )
        != "season"
    )


def test_distant_expected_number_is_not_absorbed_by_another_season_phrase():
    phrase = _box("SEASON FIVE", left=20, right=220, top=80, bottom=120)
    distant = _box("FIVE", left=350, right=430, top=680, bottom=720)
    number_evidence, _title_evidence, _edition_evidence = _season_category_evidence(
        [phrase, distant],
        image_width=500,
        image_height=750,
        season_number=5,
        season_title=None,
    )
    assert ("season five", phrase.bbox) in number_evidence
    assert ("five", distant.bbox) not in number_evidence


def test_wrong_written_season_number_is_not_allowed_as_season_text():
    assert (
        classify_text_box(
            _box("SEASON SIX"),
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=5,
        )
        != "season"
    )


def test_official_season_name_and_complete_edition_evidence():
    named = _box("BOOK ONE: WATER", top=100, bottom=140)
    edition = _box("THE COMPLETE SECOND SEASON", top=200, bottom=240)
    number_evidence, title_evidence, edition_evidence = _season_category_evidence(
        [named, edition],
        image_height=750,
        season_number=2,
        season_title="Book One: Water",
    )
    assert (
        classify_text_box(
            named,
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=2,
            season_number_ids=number_evidence,
            season_title_ids=title_evidence,
            season_edition_ids=edition_evidence,
        )
        == "season_title"
    )
    assert (
        classify_text_box(
            edition,
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
            season_number=2,
            season_number_ids=number_evidence,
            season_title_ids=title_evidence,
            season_edition_ids=edition_evidence,
        )
        == "season_edition"
    )


def test_split_name_and_edition_preserve_profile_category_boundaries():
    book = _box("BOOK ONE", left=10, right=120, top=100, bottom=140)
    water = _box("WATER", left=130, right=220, top=100, bottom=140)
    complete = _box("COMPLETE", left=10, right=110, top=220, bottom=260)
    second_season = _box("SECOND SEASON", left=120, right=280, top=220, bottom=260)
    number_evidence, title_evidence, edition_evidence = _season_category_evidence(
        [book, water, complete, second_season],
        image_width=500,
        image_height=750,
        season_number=1,
        season_title="Book One: Water",
    )
    assert ("book one", book.bbox) in number_evidence
    assert ("book one", book.bbox) not in title_evidence
    assert ("water", water.bbox) in title_evidence

    # Re-evaluate the packaging pair for season two: both pieces are governed by
    # the edition toggle, even though SECOND SEASON is valid numbering by itself.
    number_evidence, _title_evidence, edition_evidence = _season_category_evidence(
        [complete, second_season],
        image_width=500,
        image_height=750,
        season_number=2,
        season_title=None,
    )
    assert not number_evidence
    assert {("complete", complete.bbox), ("second season", second_season.bbox)} <= edition_evidence


def test_generic_official_season_name_stays_under_season_toggle():
    generic = _box("SEASON FIVE")
    number_evidence, title_evidence, _edition_evidence = _season_category_evidence(
        [generic],
        image_width=500,
        image_height=750,
        season_number=5,
        season_title="Season Five",
    )
    assert ("season five", generic.bbox) in number_evidence
    assert not title_evidence


def test_legacy_season_patterns_without_expected_number():

    box_s01 = _box("s01")
    assert (
        classify_text_box(
            box_s01,
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
        )
        == "season"
    )

    box_num = _box("3")
    assert (
        classify_text_box(
            box_num,
            image_w=500,
            image_h=750,
            title_box=None,
            title_tokens=set(),
            director_tokens=set(),
        )
        == "season"
    )


# ── API Routes ────────────────────────────────────────────────────────────
