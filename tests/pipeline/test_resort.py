"""The re-sort: a run's text gate decided again under another policy, from the run's record.

Every test runs whole runs through the engine's own stages with a stand-in reader and feature
extractor (``fake_run`` in tests/conftest.py), so a re-sort can be compared with a real run
under the same policy, poster bytes, and measurements. No model, no GPU.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from marquee.config.pipeline import pipeline_settings
from marquee.pipeline import resort as engine
from marquee.pipeline.ocr_filter import PosterTextFilter
from marquee.pipeline.text_profiles import BUILTINS, TextProfile

TITLE_ONLY = BUILTINS["title_only"]
TEXTLESS = BUILTINS["textless"]
OTHER_OPTIONAL = TextProfile(
    "custom-1", "Title and other text", False, {"title": "required", "other": "optional"}
)
RATING_REQUIRED = TextProfile(
    "custom-2", "Title and a rating", False, {"title": "required", "rating": "required"}
)
DATE = "In theaters December"


def _extras(profile: TextProfile, extra: tuple[str, ...] = ()) -> dict:
    return PosterTextFilter("Dune", profile=profile, extra_allowed=list(extra)).policy_extras()


def _rows(payload: dict) -> dict[str, dict]:
    """Every candidate row, by file name, without the path (each run has its own folder)."""
    return {
        row["orig_filename"]: {k: v for k, v in row.items() if k != "image_path"}
        for row in payload["diagnostic_ledger"]["candidates"]
    }


def _resort(payload: dict, folder: Path, profile: TextProfile, extra=()) -> engine.ResortOutcome:
    record = engine.read_record(folder / engine.RESORT_RECORD)
    return engine.resort(
        payload, record, _extras(profile, extra), folder=folder, residual_dir=folder / "none"
    )


def test_a_run_keeps_a_compact_record_of_every_poster_the_gate_read(fake_run, tmp_path):
    _payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    raw = (folder / engine.RESORT_RECORD).read_bytes()
    record = json.loads(gzip.decompress(raw))
    assert record["version"] == engine.STYLE_AFTER_TEXT_VERSION
    assert set(record["readings"]) == {
        "a_title.png",
        "b_date.png",
        "c_imax.png",
        "d_textless.png",
        "e_rating.png",
        "f_title.png",
    }
    # The text-rejected posters were measured too, apart from the survivors.
    assert set(record["measured"]) == set(record["readings"])
    assert record["policy"]["profile"] == {"mode": "title_only"}
    assert record["scored_text_rejected"] is True
    assert len(raw) < 20_000


def test_resorting_a_run_with_its_own_policy_changes_nothing(fake_run, tmp_path):
    payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    outcome = _resort(payload, folder, TITLE_ONLY)
    assert outcome.payload["diagnostic_ledger"] == payload["diagnostic_ledger"]
    for key in ("review", "review_evidence", "recommendation", "status", "config"):
        assert outcome.payload[key] == payload[key], key
    assert outcome.ranked == ["a_title.png", "f_title.png"] or set(outcome.ranked) == {
        "a_title.png",
        "f_title.png",
    }


@pytest.mark.parametrize(
    ("profile", "extra"),
    [
        (TEXTLESS, ()),
        (OTHER_OPTIONAL, ()),
        (RATING_REQUIRED, ()),
        (TITLE_ONLY, (DATE,)),
        (TITLE_ONLY, ("IMAX",)),
    ],
    ids=["textless", "other-optional", "rating-required", "title-only+date", "title-only+imax"],
)
def test_a_resort_equals_a_real_run_under_the_same_policy(fake_run, tmp_path, profile, extra):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    real, _ = fake_run(tmp_path / "real", profile, extra)
    outcome = _resort(base, folder, profile, extra)
    assert _rows(outcome.payload) == _rows(real)
    assert outcome.payload["review"]["survivors"] == [
        {**s, "candidate_id": s["candidate_id"]} for s in real["review"]["survivors"]
    ]
    assert outcome.payload["recommendation"] == real["recommendation"]
    assert outcome.status == real["status"]


def test_the_policies_do_move_posters(fake_run, tmp_path):
    """The comparisons above are not empty: each policy ranks or rejects differently."""
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    ranked = {
        name: _resort(base, folder, profile, extra).ranked
        for name, profile, extra in (
            ("title_only", TITLE_ONLY, ()),
            ("textless", TEXTLESS, ()),
            ("other", OTHER_OPTIONAL, ()),
            ("rating", RATING_REQUIRED, ()),
            ("date", TITLE_ONLY, (DATE,)),
        )
    }
    assert set(ranked["title_only"]) == {"a_title.png", "f_title.png"}
    assert ranked["textless"] == ["d_textless.png"]
    assert "b_date.png" in ranked["other"] and "b_date.png" in ranked["date"]
    assert ranked["rating"] == ["e_rating.png"]


def test_a_resort_keeps_where_each_poster_came_from(fake_run, tmp_path):
    """The archive's rows name each poster's source, and the run its sources' parts; a
    re-sort moves posters between ranked and rejected and leaves both as the run wrote them."""
    payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    creator = {"creator_username": "someone", "width": 1000}
    for row in payload["diagnostic_ledger"]["candidates"]:
        mediux = row["orig_filename"] == "d_textless.png"
        row["provider"] = "mediux" if mediux else "tmdb"
        row["provider_ref"] = "0b0e5b0e-0000-4000-8000-000000000000" if mediux else None
        row["provider_meta"] = dict(creator) if mediux else {}
    payload["providers"] = {"tmdb": {"state": "asked", "found": 5}, "mediux": {"found": 1}}

    outcome = _resort(payload, folder, TEXTLESS)

    assert outcome.ranked == ["d_textless.png"]
    rows = _rows(outcome.payload)
    assert rows["d_textless.png"]["provider"] == "mediux"
    assert rows["d_textless.png"]["provider_ref"] == "0b0e5b0e-0000-4000-8000-000000000000"
    assert rows["d_textless.png"]["provider_meta"] == creator
    assert {row["provider"] for name, row in rows.items() if name != "d_textless.png"} == {"tmdb"}
    assert outcome.payload["providers"] == payload["providers"]


def test_a_rejected_poster_says_why_under_the_new_policy(fake_run, tmp_path):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    rows = _rows(_resort(base, folder, RATING_REQUIRED).payload)
    assert rows["a_title.png"]["rejection_reason"] == "missing_required"
    assert rows["c_imax.png"]["rejection_reason"] == "format_blocklist"
    assert rows["a_title.png"]["rank"] is None
    # Named in its stage folder, as a run names it.
    outcome = _resort(base, folder, RATING_REQUIRED)
    path = next(
        row["image_path"]
        for row in outcome.payload["diagnostic_ledger"]["candidates"]
        if row["orig_filename"] == "a_title.png"
    )
    assert path.endswith("2-ocr-rejected/missing_required__a_title.png")


def test_a_run_that_kept_no_measurements_of_rejected_posters_cannot_be_resorted(fake_run, tmp_path):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    record["scored_text_rejected"] = False
    engine.write_record(path, record)
    with pytest.raises(
        engine.RerunRequiredError,
        match="^Posters rejected by the text check were not measured in this run",
    ):
        _resort(base, folder, TEXTLESS)


def test_a_title_box_other_than_the_measured_one_requires_a_rerun(fake_run, tmp_path):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    record["measured"]["b_date.png"]["title_bbox"] = [[0, 0], [1, 0], [1, 1], [0, 1]]
    engine.write_record(path, record)
    with pytest.raises(engine.RerunRequiredError, match="title"):
        _resort(base, folder, OTHER_OPTIONAL)


def test_no_record_means_a_rerun(tmp_path):
    with pytest.raises(
        engine.RerunRequiredError, match="^The run was made by an earlier version. Rerun required.$"
    ) as missing:
        engine.read_record(tmp_path / engine.RESORT_RECORD)
    # Alone, for a line that says "Rerun required" itself.
    assert missing.value.reason == "The run was made by an earlier version"
    (tmp_path / engine.RESORT_RECORD).write_bytes(b"not gzip")
    with pytest.raises(engine.RerunRequiredError, match="^Run record unreadable. Rerun required."):
        engine.read_record(tmp_path / engine.RESORT_RECORD)


def test_the_runs_recorded_settings_apply_and_are_put_back(fake_run, tmp_path):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY)
    before = pipeline_settings.WEIGHT_FACE_AREA
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    record["settings"]["WEIGHT_FACE_AREA"] = 0.4
    engine.write_record(path, record)
    seen = []
    with engine.recorded_settings(record["settings"]):
        seen.append(pipeline_settings.WEIGHT_FACE_AREA)
    assert seen == [0.4]
    assert before == pipeline_settings.WEIGHT_FACE_AREA
    # The re-sort scores with the run's weights, not the process's.
    outcome = _resort(base, folder, TITLE_ONLY)
    scores = {
        row["orig_filename"]: row["final_score"]
        for row in outcome.payload["diagnostic_ledger"]["candidates"]
        if row["rank"] is not None
    }
    original = {
        row["orig_filename"]: row["final_score"]
        for row in base["diagnostic_ledger"]["candidates"]
        if row["rank"] is not None
    }
    assert scores != original
    assert before == pipeline_settings.WEIGHT_FACE_AREA


# The style gate after the reader (GATE_STYLE_AFTER_TEXT): posters under its floor are read.

UNDER = {"a_title.png": 1.0, "b_date.png": 1.0, "d_textless.png": 1.0}
"""One the text gate accepts, one with other text, and one with none, all under the floor."""


def _reasons(payload: dict) -> dict[str, str | None]:
    return {name: row["rejection_reason"] for name, row in _rows(payload).items()}


def _style_first(monkeypatch: pytest.MonkeyPatch, on: bool = True) -> None:
    monkeypatch.setattr(pipeline_settings, "GATE_STYLE_AFTER_TEXT", not on)


def test_the_order_of_the_style_gate_changes_reasons_and_not_the_ranking(
    fake_run, tmp_path, monkeypatch
):
    _style_first(monkeypatch)
    first, first_folder = fake_run(tmp_path / "first", TITLE_ONLY, aesthetics=UNDER)
    _style_first(monkeypatch, on=False)
    after, after_folder = fake_run(tmp_path / "after", TITLE_ONLY, aesthetics=UNDER)

    ranked = [
        [
            {k: v for k, v in row.items() if k != "image_path"}
            for row in payload["diagnostic_ledger"]["candidates"]
            if row["rank"] is not None
        ]
        for payload in (first, after)
    ]
    assert ranked[0] == ranked[1] and [r["orig_filename"] for r in ranked[0]] == ["f_title.png"]
    assert first["recommendation"] == after["recommendation"]
    assert {name: _reasons(first)[name] for name in UNDER} == dict.fromkeys(
        UNDER, "aesthetic_floor"
    )
    assert _reasons(after) == {
        **_reasons(first),
        "b_date.png": "text_heavy",
        "d_textless.png": "no_text",
    }
    # The poster under the floor that the reader accepts keeps what was read on it.
    row = _rows(after)["a_title.png"]
    assert (row["stage_reached"], row["gate_reason"]) == ("gate", "aesthetic_floor")
    assert row["ocr_detected_text"] == "dune" and row["ocr_title_bbox"]
    before, now = (
        engine.read_record(folder / engine.RESORT_RECORD) for folder in (first_folder, after_folder)
    )
    assert set(before["readings"]) == set(_rows(after)) - set(UNDER)
    assert set(now["readings"]) == set(now["measured"]) == set(_rows(after))


def test_the_stages_of_a_run_that_reads_first_add_up(fake_run, tmp_path, monkeypatch):
    seen: dict[str, tuple[list, dict]] = {}
    for name, first in (("style first", True), ("text first", False)):
        _style_first(monkeypatch, on=first)
        events: list = []
        outcomes: list = []
        fake_run(
            tmp_path / name,
            TITLE_ONLY,
            aesthetics=UNDER,
            progress=events.append,
            outcomes=outcomes,
        )
        ends = [(e.stage, e.survivors) for e in events if e.state == "end"]
        starts = {e.stage: e.total for e in events if e.state == "start"}
        seen[name] = (ends, starts, outcomes[0].counts)

    ends, starts, counts = seen["style first"]
    assert ends[2:] == [
        ("style-features", 6),
        ("gate-style", 3),
        ("ocr", 1),
        ("detail-features", 1),
        ("rank", 1),
    ]
    assert starts["ocr"] == 3
    assert (counts["style_gated"], counts["ocr_survivors"], counts["gated"]) == (3, 1, 3)
    # The reader gets every poster; what the style gate then removes shows in the next stage.
    ends, starts, counts = seen["text first"]
    assert ends[2:] == [("style-features", 6), ("ocr", 2), ("detail-features", 1), ("rank", 1)]
    assert (starts["ocr"], starts["detail-features"]) == (6, 1)
    assert (counts["style_gated"], counts["ocr_survivors"], counts["gated"]) == (1, 2, 1)


@pytest.mark.parametrize(
    ("profile", "extra"),
    [(TITLE_ONLY, ()), (TEXTLESS, ()), (OTHER_OPTIONAL, ()), (TITLE_ONLY, (DATE,))],
    ids=["title-only", "textless", "other-optional", "title-only+date"],
)
def test_a_resort_applies_the_style_gate_where_the_run_did(fake_run, tmp_path, profile, extra):
    outcomes: list = []
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY, aesthetics=UNDER)
    real, _ = fake_run(tmp_path / "real", profile, extra, aesthetics=UNDER, outcomes=outcomes)
    outcome = _resort(base, folder, profile, extra)
    assert _rows(outcome.payload) == _rows(real)
    assert outcome.payload["recommendation"] == real["recommendation"]
    assert outcome.status == real["status"]
    for key, value in outcome.counts.items():
        assert outcomes[0].counts.get(key, 0) == value, key
    if profile is TITLE_ONLY and not extra:
        assert outcome.payload["diagnostic_ledger"] == base["diagnostic_ledger"]


def test_a_resort_follows_the_floor_in_the_record(fake_run, tmp_path):
    base, folder = fake_run(tmp_path / "base", TITLE_ONLY, aesthetics=UNDER)
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)

    record["settings"]["GATE_MIN_AESTHETIC"] = 0.5
    engine.write_record(path, record)
    lowered = _resort(base, folder, TITLE_ONLY)
    assert set(lowered.ranked) == {"a_title.png", "f_title.png"}
    assert lowered.counts["style_gated"] == 0
    assert _reasons(lowered.payload)["b_date.png"] == "text_heavy"

    record["settings"] |= {"GATE_MIN_AESTHETIC": 9.0, "GATE_AESTHETIC_RESCUE_KNN": 0.99}
    engine.write_record(path, record)
    raised = _resort(base, folder, TITLE_ONLY)
    assert raised.ranked == [] and raised.status == "flagged_manual"
    assert _reasons(raised.payload)["f_title.png"] == "aesthetic_floor"


def test_the_no_text_fallback_sees_the_posters_past_the_style_gate(fake_run, tmp_path, monkeypatch):
    """A titled poster under the floor is read now; it must not stand in the way."""
    monkeypatch.setattr(pipeline_settings, "OCR_ACCEPT_NO_TEXT", True)
    under = dict.fromkeys(("a_title.png", "f_title.png"), 1.0)
    ranked = {}
    for first in (True, False):
        _style_first(monkeypatch, on=first)
        payload, folder = fake_run(tmp_path / str(first), TITLE_ONLY, aesthetics=under)
        ranked[first] = payload["recommendation"]
        assert (
            _resort(payload, folder, TITLE_ONLY).payload["diagnostic_ledger"]
            == (payload["diagnostic_ledger"])
        )
    assert ranked[True] == ranked[False]
    assert ranked[False]["orig_filename"] == "d_textless.png"
    # One under the floor itself is not rescued.
    under["d_textless.png"] = 1.0
    payload, _ = fake_run(tmp_path / "none", TITLE_ONLY, aesthetics=under)
    assert payload["recommendation"] is None
    assert _reasons(payload)["d_textless.png"] == "no_text"


def _older(folder: Path) -> dict:
    """The run's record as a run made before the added switches wrote it."""
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    for name in engine.ADDED_SWITCHES:
        del record["settings"][name]
    record["context"].pop("folded", None)
    record["context"].pop("title_aliases", None)
    engine.write_record(path, record)
    return record


def test_a_record_without_the_added_switches_is_replayed_with_them_off(
    fake_run, tmp_path, monkeypatch
):
    for name in engine.ADDED_SWITCHES:
        monkeypatch.setattr(pipeline_settings, name, False)
    before, folder = fake_run(tmp_path / "old", TITLE_ONLY, aesthetics=UNDER)
    textless = _resort(before, folder, TEXTLESS).payload["diagnostic_ledger"]
    record = _older(folder)
    # This process has them on, as an installation that was updated does.
    for name in engine.ADDED_SWITCHES:
        monkeypatch.setattr(pipeline_settings, name, True)
    with engine.recorded_settings(record["settings"]):
        assert not any(getattr(pipeline_settings, name) for name in engine.ADDED_SWITCHES)
    assert all(getattr(pipeline_settings, name) for name in engine.ADDED_SWITCHES)

    outcome = _resort(before, folder, TITLE_ONLY)
    assert outcome.payload["diagnostic_ledger"] == before["diagnostic_ledger"]
    assert "style_gated" not in outcome.counts
    assert _resort(before, folder, TEXTLESS).payload["diagnostic_ledger"] == textless


def test_a_record_names_the_recognition_model_it_was_read_with(fake_run, tmp_path, monkeypatch):
    newer = "PP-OCRv6_medium_rec"
    with monkeypatch.context() as patch:
        patch.setattr(pipeline_settings, "OCR_RECOGNITION_MODEL", newer)
        _payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    assert record["settings"]["OCR_RECOGNITION_MODEL"] == newer
    with engine.recorded_settings(record["settings"]):
        assert newer == pipeline_settings.OCR_RECOGNITION_MODEL
    assert pipeline_settings.OCR_RECOGNITION_MODEL == "PP-OCRv5_server_rec"


@pytest.mark.parametrize("profile", [TITLE_ONLY, TEXTLESS], ids=["title only", "textless"])
def test_a_record_without_a_recognition_model_is_resorted_as_before(
    fake_run, tmp_path, monkeypatch, profile
):
    """A reader setting, not a rule: no switch, and nothing a re-sort decides asks it."""
    assert "OCR_RECOGNITION_MODEL" not in engine.ADDED_SWITCHES
    payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    before = _resort(payload, folder, profile).payload
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    del record["settings"]["OCR_RECOGNITION_MODEL"]
    engine.write_record(path, record)
    for model in ("PP-OCRv5_server_rec", "PP-OCRv6_medium_rec"):
        monkeypatch.setattr(pipeline_settings, "OCR_RECOGNITION_MODEL", model)
        with engine.recorded_settings(record["settings"]):
            assert model == pipeline_settings.OCR_RECOGNITION_MODEL
        after = _resort(payload, folder, profile).payload
        assert after["diagnostic_ledger"] == before["diagnostic_ledger"]


NEWER_MODEL_RULES = (
    "OCR_SHORT_FIND_RULE",
    "OCR_BAND_GLYPH_ONCE",
    "OCR_ODD_SPELLING_RULE",
    "OCR_TITLE_SIZE_MISREAD_RULE",
    "OCR_BIG_TITLE_LETTERING_RULE",
)


def test_a_record_names_the_added_switches_and_keeps_the_ones_it_was_made_with(fake_run, tmp_path):
    _payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    assert {name: record["settings"][name] for name in engine.ADDED_SWITCHES} == {
        **dict.fromkeys(engine.ADDED_SWITCHES, True),
        "OCR_TITLE_ALIASES": False,
        **dict.fromkeys(NEWER_MODEL_RULES, False),
    }
    record["settings"]["OCR_FOLD_RESCUE"] = False
    with engine.recorded_settings(record["settings"]):
        assert pipeline_settings.OCR_FOLD_RESCUE is False
        assert pipeline_settings.OCR_COLUMN_TITLE is True


def test_a_record_without_the_studio_mark_switch_is_replayed_with_it_off(
    fake_run, tmp_path, monkeypatch
):
    """The mark lies within the letters of the title, so the measured title box is the same
    whether it is a piece of it or not."""
    letters = [("D", 60, 140), ("U", 160, 240), ("N", 260, 340), ("E", 360, 440)]
    boxes = [
        *((letter, x0, 500, x1, 620) for letter, x0, x1 in letters),
        ("A24", 230, 590, 270, 618),
    ]
    monkeypatch.setitem(fake_run.__globals__["FAKE_POSTERS"], "a_title.png", boxes)
    name = "OCR_STUDIO_MARK_NEVER_TITLE"
    payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    assert _reasons(payload)["a_title.png"] == "text_heavy"
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    assert record["settings"].pop(name) is True
    engine.write_record(path, record)
    older = _resort(payload, folder, TITLE_ONLY)
    assert _reasons(older.payload)["a_title.png"] is None and "a_title.png" in older.ranked
    assert getattr(pipeline_settings, name) is True


@pytest.mark.parametrize(
    ("name", "boxes", "off", "on"),
    [
        ("OCR_SHORT_FIND_RULE", [("DU", 60, 500, 90, 515)], None, "no_title"),
        (
            "OCR_BAND_GLYPH_ONCE",
            [("D U", 100, 500, 340, 620), ("D", 100, 500, 200, 620), ("U", 240, 500, 340, 620)],
            None,
            "text_heavy",
        ),
        (
            "OCR_ODD_SPELLING_RULE",
            [("DUNE", 60, 500, 440, 620), ("ENUD", 60, 100, 440, 220)],
            "text_heavy",
            None,
        ),
        (
            "OCR_TITLE_SIZE_MISREAD_RULE",
            [("DUNE", 60, 500, 440, 620), ("HI", 60, 100, 300, 220)],
            "text_heavy",
            None,
        ),
        (
            "OCR_BIG_TITLE_LETTERING_RULE",
            [("DUNE", 60, 500, 440, 620), ("D.U", 60, 100, 300, 220)],
            "text_heavy",
            None,
        ),
    ],
)
def test_a_rule_for_the_newer_model_is_replayed_as_the_record_has_it(
    fake_run, tmp_path, monkeypatch, name, boxes, off, on
):
    """Recorded on it replays on although it is off here, and a record from before it replays
    with it off although it is on here."""
    monkeypatch.setitem(fake_run.__globals__["FAKE_POSTERS"], "a_title.png", boxes)
    with monkeypatch.context() as patch:
        patch.setattr(pipeline_settings, name, True)
        payload, folder = fake_run(tmp_path / "on", TITLE_ONLY)
    assert _reasons(payload)["a_title.png"] == on
    assert getattr(pipeline_settings, name) is False
    replayed = _resort(payload, folder, TITLE_ONLY).payload
    assert replayed["diagnostic_ledger"] == payload["diagnostic_ledger"]

    payload, folder = fake_run(tmp_path / "before", TITLE_ONLY)
    assert _reasons(payload)["a_title.png"] == off
    path = folder / engine.RESORT_RECORD
    record = engine.read_record(path)
    assert record["settings"].pop(name) is False
    engine.write_record(path, record)
    monkeypatch.setattr(pipeline_settings, name, True)
    replayed = _resort(payload, folder, TITLE_ONLY).payload
    assert replayed["diagnostic_ledger"] == payload["diagnostic_ledger"]


def test_only_a_record_of_a_run_that_read_first_has_the_higher_version(
    fake_run, tmp_path, monkeypatch
):
    """Code from before the switch re-sorts without a style gate, so it must refuse a record
    that holds readings of posters under the floor. It knows version 1 alone."""
    for on, version in ((True, 2), (False, 1)):
        _style_first(monkeypatch, on=not on)
        payload, folder = fake_run(tmp_path / str(on), TITLE_ONLY, aesthetics=UNDER)
        assert engine.read_record(folder / engine.RESORT_RECORD)["version"] == version
        outcome = _resort(payload, folder, TITLE_ONLY)
        assert outcome.payload["diagnostic_ledger"] == payload["diagnostic_ledger"]
    path = folder / engine.RESORT_RECORD
    record = {**engine.read_record(path), "version": 3}
    engine.write_record(path, record)
    with pytest.raises(engine.RerunRequiredError, match="another version"):
        engine.read_record(path)


def test_the_movies_folded_words_survive_the_record():
    context = PosterTextFilter(
        "Amélie", director="Jean-Pierre Jeunet", studios=["Canal+"], tagline="Ça", num_workers=1
    ).gate_context()
    kept = json.loads(json.dumps(engine._context(context)))
    assert kept["folded"]["title_text"] == "amelie"
    assert engine._context_from(kept) == context
    plain = engine._context(PosterTextFilter("Dune", num_workers=1).gate_context())
    assert "folded" not in plain


# The movie's other titles (OCR_TITLE_ALIASES).

DUNE_TITLES = {
    "original_title": "Dune",
    "origin_country": ["US"],
    "alternative_titles": [
        {"iso_3166_1": "US", "title": "Dune: In Theaters December", "type": ""},
        {"iso_3166_1": "DE", "title": "Der Wüstenplanet", "type": ""},
    ],
}
"""A title that covers the other text of ``b_date.png``."""


def test_a_run_records_the_movies_other_titles_and_is_resorted_with_them(
    fake_run, tmp_path, monkeypatch
):
    monkeypatch.setattr(pipeline_settings, "OCR_TITLE_ALIASES", True)
    payload, folder = fake_run(tmp_path / "on", TITLE_ONLY, tmdb_titles=DUNE_TITLES)
    assert _reasons(payload)["b_date.png"] is None
    kept = {"title": "Dune: In Theaters December", "text": "dune in theaters december"}
    record = engine.read_record(folder / engine.RESORT_RECORD)
    assert record["context"]["title_aliases"] == [kept]
    assert payload["config"]["ocr"]["title_aliases"] is True
    # The run's switch and titles count, not this process's.
    monkeypatch.setattr(pipeline_settings, "OCR_TITLE_ALIASES", False)
    outcome = _resort(payload, folder, TITLE_ONLY)
    assert outcome.payload["diagnostic_ledger"] == payload["diagnostic_ledger"]
    # A custom profile knows none of them, and going back to Title only brings the poster back.
    custom = _resort(payload, folder, RATING_REQUIRED).payload
    assert _reasons(custom)["b_date.png"] is not None
    again = _resort(custom, folder, TITLE_ONLY).payload
    assert again["diagnostic_ledger"] == payload["diagnostic_ledger"]


def test_a_run_keeps_the_titles_while_the_rule_is_off_and_does_not_use_them(fake_run, tmp_path):
    with_titles, folder = fake_run(tmp_path / "with", TITLE_ONLY, tmdb_titles=DUNE_TITLES)
    without, other = fake_run(tmp_path / "without", TITLE_ONLY)
    assert _rows(with_titles) == _rows(without)
    record, plain = (engine.read_record(f / engine.RESORT_RECORD) for f in (folder, other))
    assert len(record["context"].pop("title_aliases")) == 1
    assert record["context"] == plain["context"] and record["readings"] == plain["readings"]


def test_a_recorded_title_with_a_field_nobody_knows_is_read_without_it(
    fake_run, tmp_path, monkeypatch
):
    monkeypatch.setattr(pipeline_settings, "OCR_TITLE_ALIASES", True)
    payload, folder = fake_run(tmp_path / "later", TITLE_ONLY, tmdb_titles=DUNE_TITLES)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    record["context"]["title_aliases"][0]["country"] = "US"
    engine.write_record(folder / engine.RESORT_RECORD, record)
    outcome = _resort(payload, folder, TITLE_ONLY)
    assert outcome.payload["diagnostic_ledger"] == payload["diagnostic_ledger"]


@pytest.mark.parametrize("stored", [[{"title": "Dune: Part One"}], ["Dune: Part One"], [None], 1])
def test_a_recorded_title_that_does_not_fit_needs_a_rerun(fake_run, tmp_path, stored):
    payload, folder = fake_run(tmp_path / "other", TITLE_ONLY, tmdb_titles=DUNE_TITLES)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    record["context"]["title_aliases"] = stored
    engine.write_record(folder / engine.RESORT_RECORD, record)
    with pytest.raises(engine.RerunRequiredError) as refused:
        _resort(payload, folder, TITLE_ONLY)
    assert refused.value.reason == engine.OTHER_VERSION


def test_a_record_without_other_titles_is_decided_without_them(fake_run, tmp_path, monkeypatch):
    payload, folder = fake_run(tmp_path / "old", TITLE_ONLY)
    monkeypatch.setattr(pipeline_settings, "OCR_TITLE_ALIASES", True)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    assert "title_aliases" not in record["context"]
    assert engine._context_from(record["context"]).title_aliases == ()
    record["settings"]["OCR_TITLE_ALIASES"] = True
    engine.write_record(folder / engine.RESORT_RECORD, record)
    outcome = _resort(payload, folder, TITLE_ONLY)
    assert outcome.payload["diagnostic_ledger"] == payload["diagnostic_ledger"]
