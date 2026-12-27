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
    assert record["version"] == engine.RECORD_VERSION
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


def test_a_record_names_the_added_switches_and_keeps_the_ones_it_was_made_with(fake_run, tmp_path):
    _payload, folder = fake_run(tmp_path / "run", TITLE_ONLY)
    record = engine.read_record(folder / engine.RESORT_RECORD)
    assert {name: record["settings"][name] for name in engine.ADDED_SWITCHES} == dict.fromkeys(
        engine.ADDED_SWITCHES, True
    )
    record["settings"]["OCR_FOLD_RESCUE"] = False
    with engine.recorded_settings(record["settings"]):
        assert pipeline_settings.OCR_FOLD_RESCUE is False
        assert pipeline_settings.OCR_COLUMN_TITLE is True


def test_the_movies_folded_words_survive_the_record():
    context = PosterTextFilter(
        "Amélie", director="Jean-Pierre Jeunet", studios=["Canal+"], tagline="Ça", num_workers=1
    ).gate_context()
    kept = json.loads(json.dumps(engine._context(context)))
    assert kept["folded"]["title_text"] == "amelie"
    assert engine._context_from(kept) == context
    plain = engine._context(PosterTextFilter("Dune", num_workers=1).gate_context())
    assert "folded" not in plain
