"""The text gate's two added rules, from recorded reader output of real posters.

Each fixture in ``ocr_reads/`` holds the reader's own answers for one poster of the
labelled set (text, confidence, polygon, and the shape of the image each call read),
the movie's gate context as the run job builds it, and what the gate decided from those
answers before the two rules existed ("today"). There is no image: the gate reads a
blank image of the poster's size and the recorded answers come back in call order.

The fixtures in ``ocr_reads/`` were recorded with the reader as it was before session E6
(PaddleOCR's document preprocessor on, so some boxes are in a turned frame); they are
inputs to the rules' logic and still test it. ``ocr_reads_fixed_reader/`` holds answers
recorded with the reader as ``_load_ocr`` builds it now, for the tests of that reader.
``readings/`` holds whole readings (:class:`TextReading`) of posters covered in text.
"""

from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
import types
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from marquee.config.pipeline import PipelineSettings
from marquee.pipeline import ocr_filter
from marquee.pipeline.title_aliases import TitleAlias
from marquee.pipeline.types import OCRCandidateResult

FIXTURES = Path(__file__).parent / "ocr_reads"
FIXED_FIXTURES = Path(__file__).parent / "ocr_reads_fixed_reader"
READINGS = Path(__file__).parent / "readings"
DECIDING_RULES = (
    "OCR_CONFIDENT_NEAR_TITLE_COUNTS",
    "OCR_DIRECTOR_WORDS_COUNT",
    "OCR_SHORT_STUDIO_MARKS",
    "OCR_FORMAT_WHOLE_MARKS",
    "OCR_COLUMN_TITLE",
    "OCR_FOLD_RESCUE",
    "OCR_IGNORE_BRACKET_TOKENS",
)


@pytest.mark.parametrize("recognition", [None, "PP-OCRv6_medium_rec"])
def test_load_ocr_reads_the_poster_as_it_is(
    monkeypatch: pytest.MonkeyPatch, recognition: str | None
):
    """No document preprocessor: nothing turns the poster or bends it before it is read, so
    boxes come back in the poster's own frame. All three models are named, so another release
    of the library cannot change one; the setting names the recognition model and nothing else.
    Every other argument is as it was."""
    if recognition is not None:
        monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_RECOGNITION_MODEL", recognition)
    created: dict[str, object] = {}

    class FakePaddleOCR:
        def __init__(self, **kwargs):
            created.update(kwargs)

    monkeypatch.setitem(sys.modules, "paddleocr", types.SimpleNamespace(PaddleOCR=FakePaddleOCR))
    monkeypatch.setattr(ocr_filter, "_paddle_cuda_probe", lambda **_: (False, "not in tests"))

    ocr_filter._load_ocr("cpu")

    assert created == {
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": True,
        "lang": "en",
        "device": "cpu",
        "engine": "paddle_dynamic",
        "text_detection_model_name": "PP-OCRv5_mobile_det",
        "text_recognition_model_name": recognition or "PP-OCRv5_server_rec",
        "textline_orientation_model_name": "PP-LCNet_x1_0_textline_ori",
        "text_det_box_thresh": 0.3,
        "text_det_unclip_ratio": 2.0,
    }


def test_a_line_in_the_env_file_reaches_a_reader_in_a_process_of_its_own(tmp_path: Path):
    """An OCR worker is spawned: it reads the settings afresh and builds its own reader."""
    env_file = tmp_path / "marquee.env"
    env_file.write_text("OCR_RECOGNITION_MODEL=PP-OCRv6_medium_rec\n")
    code = (
        "import sys, types\n"
        "class Reader:\n"
        "    def __init__(self, **kwargs): print(kwargs['text_recognition_model_name'])\n"
        "sys.modules['paddleocr'] = types.SimpleNamespace(PaddleOCR=Reader)\n"
        "from marquee.pipeline import ocr_filter\n"
        "ocr_filter._load_ocr('cpu')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "OCR_RECOGNITION_MODEL"}
    env |= {"MARQUEE_ENV_FILE": str(env_file), "DATA_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.stdout.split() == ["PP-OCRv6_medium_rec"], done.stderr


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


class _RecordedReader:
    """Gives back one poster's recorded answers in call order."""

    def __init__(self, calls: list[dict]):
        self.recorded = calls
        self.shapes: list[list[int]] = []

    def predict(self, image: np.ndarray):
        index = len(self.shapes)
        assert index < len(self.recorded), f"the gate made a call the recording has not: {index}"
        call = self.recorded[index]
        shape = [int(image.shape[0]), int(image.shape[1])]
        assert shape == call["shape"], f"call {index + 1} read {shape}, recorded {call['shape']}"
        self.shapes.append(shape)
        if not call["texts"]:
            return []
        return [
            {
                "rec_texts": call["texts"],
                "rec_scores": call["scores"],
                "rec_polys": [np.asarray(p, dtype=np.float32) for p in call["polys"]],
            }
        ]


def _defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every OCR knob at its default, as when the readings were recorded."""
    for name, field in PipelineSettings.model_fields.items():
        if name.startswith("OCR_"):
            monkeypatch.setattr(ocr_filter.pipeline_settings, name, field.default)


def _run(
    fixture: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    small_copy: bool,
    title_piece: bool,
    second_read: bool = False,
) -> tuple[OCRCandidateResult, _RecordedReader]:
    """The second-read rule is off unless a test turns it on, and so are the rules added after
    it: the tests written before them compare against what the gate decided and traced without
    them."""
    _defaults(monkeypatch)
    for name in (*DECIDING_RULES, NEVER_TITLE, SHORT_PIECE):
        monkeypatch.setattr(ocr_filter.pipeline_settings, name, False)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_SMALL_COPY_RETRY", small_copy)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_TITLE_PIECE_RULE", title_piece)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_SECOND_READ_RULE", second_read)
    reader = _RecordedReader(fixture["calls"])
    monkeypatch.setattr(ocr_filter, "_worker_ocr", reader)
    path = tmp_path / "poster.png"
    Image.new("RGB", tuple(fixture["image_size"]), "black").save(path)
    extras = dict(fixture["extras"])
    if "studio_tokens" in extras:
        extras["studio_tokens"] = set(extras["studio_tokens"])
    result = ocr_filter._process_image(
        str(path),
        set(fixture["title_tokens"]),
        set(fixture["director_tokens"]),
        title_text=fixture["title_text"],
        extras=extras,
    )
    return result, reader


def _outcome(result: OCRCandidateResult) -> str:
    return "accepted" if result.accepted else str(result.reason)


def _boxes(result: OCRCandidateResult) -> list[dict]:
    assert result.diagnostics is not None
    return result.diagnostics["detected_boxes"]


ALL_FIXTURES = sorted(path.stem for path in FIXTURES.glob("*.json"))
MISREAD_PIECES = ["zathura-a-space-adventure-619", "the-place-beyond-the-pines-554"]
OTHER_TEXT = [
    "hokum-467",  # "A FILM BY DAMIAN MCCARTHY" under the title
    "how-to-train-your-dragon-2-469",  # the DREAMWORKS mark above the title
    "black-panther-414",  # the MARVEL STUDIOS mark above the title
    "conclave-430",  # actor names above the title
    "mission-impossible-235",  # TOM CRUISE above the title
    "zathura-a-space-adventure-620",  # COMING SOON
    "sonic-the-hedgehog-2-587",  # "IN THEATRES, ON DIGITAL" under the subtitle
    "no-time-to-die-14",  # the 007 mark beside the title (the owner's poster)
    "no-time-to-die-538",  # the 007 mark beside the title
]
MISSED_AT_FULL_SIZE = ["late-night-with-the-devil-4", "kill-bill-vol-1-87"]


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_both_switches_off_decide_exactly_as_before(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """With both switches off the gate gives today's decision and today's trace."""
    fixture = _fixture(name)
    today = fixture["today"]
    result, reader = _run(fixture, tmp_path, monkeypatch, small_copy=False, title_piece=False)

    assert len(reader.shapes) == today["calls_used"]
    assert result.accepted is today["accepted"]
    assert result.reason == today["reason"]
    assert result.detected_text == today["detected_text"]
    title_bbox = [list(point) for point in result.title_bbox] if result.title_bbox else None
    assert title_bbox == today["title_bbox"]
    assert [box.text for box in result.residual_boxes] == today["residual_texts"]
    assert json.loads(json.dumps(result.diagnostics)) == today["diagnostics"]


@pytest.mark.parametrize("name", MISREAD_PIECES)
def test_title_piece_rule_accepts_a_misread_piece_of_the_title(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixture(name)
    assert fixture["today"]["reason"] == "text_heavy"
    assert fixture["label"] == "title_only"

    result, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert result.accepted
    pieces = [box for box in _boxes(result) if box["is_title_piece"]]
    assert pieces
    assert all(box["is_title"] and box["title_match_source"] == "title_piece" for box in pieces)
    assert result.diagnostics["title_piece_rule"] == {"triggered": True, "pieces": len(pieces)}
    assert result.residual_boxes == [] or all(
        box.text not in {piece["text"] for piece in pieces} for box in result.residual_boxes
    )


@pytest.mark.parametrize("name", OTHER_TEXT)
def test_title_piece_rule_keeps_posters_with_other_text_out(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixture(name)
    assert fixture["label"] == "other_text"

    result, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert not result.accepted


def test_title_piece_rule_alone_changes_nothing_for_the_007(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The owner's No Time to Die: the "007" has no letters, so it is never a piece."""
    fixture = _fixture("no-time-to-die-14")
    result, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=False, title_piece=True)

    assert _outcome(result) == "text_heavy"
    marks = [box for box in _boxes(result) if "007" in box["text"]]
    assert marks
    assert not any(box["is_title"] for box in marks)


@pytest.mark.parametrize("name", MISSED_AT_FULL_SIZE)
def test_small_copy_retry_reads_a_title_missed_at_full_size(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixture(name)
    assert fixture["today"]["reason"] in {"no_text", "no_title"}
    assert fixture["label"] == "title_only"

    result, reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert result.accepted
    assert len(reader.shapes) == fixture["today"]["calls_used"] + 2
    width, height = fixture["image_size"]
    assert reader.shapes[-2:] == [
        [round(height * 0.6), round(width * 0.6)],
        [round(height * 0.4), round(width * 0.4)],
    ]
    assert result.diagnostics["passes_run"][-2:] == ["small_60", "small_40"]
    assert result.diagnostics["small_copy_retry"]["triggered"] is True
    assert result.diagnostics["small_copy_retry"]["recovered_title"] is True
    title_boxes = [box for box in _boxes(result) if box["is_title"]]
    assert any(box["pass"] in {"small_60", "small_40"} for box in title_boxes)
    # Every box is in the poster's own coordinates, not the copy's.
    for box in _boxes(result):
        if box["geometry_valid"]:
            xs = [x for x, _y in box["bbox"]]
            ys = [y for _x, y in box["bbox"]]
            assert min(xs) >= -3 and max(xs) <= width + 3
            assert min(ys) >= -3 and max(ys) <= height + 3


def test_both_rules_together_read_a_spaced_title_and_its_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Signs: at 500 px only "si" is read, no title. The 60% copy reads "siqns"; the two
    pieces read beside it at full size and 40% ("si", "ns") are pieces of the title."""
    fixture = _fixture("signs-583")
    assert fixture["today"]["reason"] == "text_heavy"
    assert fixture["label"] == "title_only"

    with_a_only, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    assert _outcome(with_a_only) == "text_heavy"

    result, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert result.accepted
    assert result.diagnostics["small_copy_retry"]["recovered_title"] is True
    assert {box["text"] for box in _boxes(result) if box["is_title_piece"]} == {"si", "ns"}


def test_small_copy_boxes_come_back_in_the_posters_coordinates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A known box on the 60% copy maps back to the poster: (60, 300)-(240, 360) on a
    300x450 copy is (100, 500)-(400, 600) on the 500x750 poster."""
    _defaults(monkeypatch)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_DETAIL_PASSES", False)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_ENHANCE_RETRY", False)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_TITLE_RECOVERY_ENABLED", False)

    class SmallCopyReader:
        def __init__(self):
            self.shapes: list[tuple[int, int]] = []

        def predict(self, image: np.ndarray):
            self.shapes.append((image.shape[0], image.shape[1]))
            if image.shape[:2] != (450, 300):
                return []
            poly = [[60, 300], [240, 300], [240, 360], [60, 360]]
            return [{"rec_texts": ["DUNE"], "rec_scores": [0.95], "rec_polys": [poly]}]

    reader = SmallCopyReader()
    monkeypatch.setattr(ocr_filter, "_worker_ocr", reader)
    path = tmp_path / "poster.png"
    Image.new("RGB", (500, 750), "black").save(path)

    result = ocr_filter._process_image(str(path), {"dune"}, set(), title_text="dune")

    assert reader.shapes == [(750, 500), (450, 300), (300, 200)]
    assert result.accepted
    assert result.title_bbox is not None
    corners = [coordinate for point in result.title_bbox for coordinate in point]
    assert corners == pytest.approx([100, 500, 400, 500, 400, 600, 100, 600], abs=1e-3)
    assert [box["pass"] for box in _boxes(result)] == ["small_60"]


def test_small_copy_retry_never_runs_when_a_title_was_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixture("black-panther-282")
    assert fixture["today"]["accepted"]

    result, reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert len(reader.shapes) == fixture["today"]["calls_used"]
    assert "small_60" not in result.diagnostics["passes_run"]
    assert result.diagnostics["small_copy_retry"]["triggered"] is False
    assert result.diagnostics["title_piece_rule"]["triggered"] is False
    assert result.accepted


def test_small_copy_retry_keeps_the_reason_when_the_copies_find_no_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A poster with no title on it keeps today's reason and today's reads."""
    fixture = _fixture("f1-1")
    assert fixture["label"] == "no_title"

    result, reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)

    assert len(reader.shapes) == fixture["today"]["calls_used"] + 2
    assert result.diagnostics["passes_run"][-2:] == ["small_60", "small_40"]
    assert result.diagnostics["small_copy_retry"]["recovered_title"] is False
    assert _outcome(result) == fixture["today"]["reason"]
    assert result.detected_text == fixture["today"]["detected_text"]
    assert [box["text"] for box in _boxes(result)] == [
        box["text"] for box in fixture["today"]["diagnostics"]["detected_boxes"]
    ]


# The fixed reader (no document preprocessor): every box is in the poster's own frame.


def _fixed_fixture(name: str) -> dict:
    return json.loads((FIXED_FIXTURES / f"{name}.json").read_text())


def _counted(result: OCRCandidateResult) -> list[str]:
    return [box["text"] for box in _boxes(result) if box["counts_toward_rejection"]]


def test_fixed_reader_finds_a_title_at_the_top_in_the_top_third_of_the_poster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Late Night with the Devil: the title is set across the top. The old reader turned the
    poster a quarter round and found only "night", outside the poster (x 660 to 750 of 500),
    and only on a smaller copy; the fixed reader reads the title where it is, in one pass."""
    fixture = _fixed_fixture("late-night-with-the-devil-4")
    width, height = fixture["image_size"]

    result, reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)

    assert result.accepted
    assert result.diagnostics["passes_run"] == ["full", "top", "bottom"]
    assert len(reader.shapes) == 3
    titles = {box["text"] for box in _boxes(result) if box["is_title"]}
    assert {"LATE NIGHT", "with", "the", "DEVIL"} <= titles
    assert result.title_bbox is not None
    xs = [x for x, _y in result.title_bbox]
    ys = [y for _x, y in result.title_bbox]
    assert max(ys) < height / 3
    assert min(xs) >= 0 and max(xs) <= width and min(ys) >= 0


@pytest.mark.parametrize("title_piece", [False, True])
def test_fixed_reader_still_rejects_text_that_is_part_of_the_artwork(
    title_piece: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Monsters (the owner's own poster): the fixed reader reads the INFECTED ZONE sign in the
    picture, which the old reader never did. It is not the title, so the poster is rejected,
    with the piece rule or without it."""
    fixture = _fixed_fixture("monsters-seed")
    assert fixture["old_reader"]["outcome"] == "accepted"

    result, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=title_piece)

    assert _outcome(result) == "text_heavy"
    assert _counted(result) == ["INFECTEBZONE"]
    assert any(box["is_title"] and box["text"] == "MONSTERS" for box in _boxes(result))


def test_fixed_reader_misread_title_piece_rejects_unless_the_piece_rule_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Berserk II (the owner's own poster): the full pass reads BERSERK, and the bottom strip,
    read at twice its size, reads the same title again as "DEKSEKK". With the piece rule off
    (the default) that misread piece is other text; with it on it is a piece of the title."""
    fixture = _fixed_fixture("berserk-the-golden-age-arc-ii-the-battle-for-doldrey-seed")
    assert fixture["old_reader"]["outcome"] == "accepted"

    off, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    assert _outcome(off) == "text_heavy"
    assert _counted(off) == ["DEKSEKK"]

    on, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=True)
    assert on.accepted
    assert {box["text"] for box in _boxes(on) if box["is_title_piece"]} == {"DEKSEKK"}


# Title matching under any hash seed. Python orders a set of strings by their hashes, which
# change with PYTHONHASHSEED from one process to the next, so each run is a fresh process.

_GATE_IN_A_FRESH_PROCESS = """
import json, sys
import numpy as np
from PIL import Image
from marquee.config.pipeline import PipelineSettings
from marquee.pipeline import ocr_filter

fixture = json.loads(open(sys.argv[1]).read())
for name, field in PipelineSettings.model_fields.items():
    if name.startswith("OCR_"):
        setattr(ocr_filter.pipeline_settings, name, field.default)
ocr_filter.pipeline_settings.OCR_SMALL_COPY_RETRY = True
ocr_filter.pipeline_settings.OCR_TITLE_PIECE_RULE = False

class Reader:
    def __init__(self):
        self.calls = iter(fixture["calls"])
    def predict(self, image):
        call = next(self.calls)
        if not call["texts"]:
            return []
        polys = [np.asarray(p, dtype=np.float32) for p in call["polys"]]
        return [{"rec_texts": call["texts"], "rec_scores": call["scores"], "rec_polys": polys}]

ocr_filter._worker_ocr = Reader()
Image.new("RGB", tuple(fixture["image_size"]), "black").save(sys.argv[2])
extras = dict(fixture["extras"])
extras["studio_tokens"] = set(extras.get("studio_tokens", ()))
result = ocr_filter._process_image(
    sys.argv[2], set(fixture["title_tokens"]), set(fixture["director_tokens"]),
    title_text=fixture["title_text"], extras=extras)
print(json.dumps({"accepted": result.accepted, "reason": result.reason,
                  "trace": result.diagnostics}, sort_keys=True))
"""


def test_title_matching_gives_the_same_answer_under_any_hash_seed(tmp_path: Path):
    """No Time to Die with the 007 mark (labelled poster #341). A smaller copy reads MO, TIAE,
    and 007, and the letter band made of them covers two title words fully, "time" and "to".
    Which of the two the band was measured against used to follow the order Python iterated a
    set of title words: measured against "time" most of its letters are the title's and the
    band is title; measured against "to" it is not, and MO counts as other text. The same
    reader answers were accepted under some hash seeds and rejected under others. The words
    are now taken in sorted order, so "time" comes first under every seed."""
    fixture_path = FIXED_FIXTURES / "no-time-to-die-341.json"
    answers = []
    for seed in ("0", "1", "2", "4", "7"):
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                _GATE_IN_A_FRESH_PROCESS,
                str(fixture_path),
                str(tmp_path / f"poster-{seed}.png"),
            ],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        answers.append(completed.stdout.strip().splitlines()[-1])

    assert len(set(answers)) == 1, "the decision or the trace changed with the hash seed"
    answer = json.loads(answers[0])
    assert answer["accepted"]
    titles = {box["text"] for box in answer["trace"]["detected_boxes"] if box["is_title"]}
    assert titles == {"MO", "TIAE", "007", "00"}


# Rule C, second reads: a leftover box that is a second read of title glyphs, read by another
# pass, is set aside and stops counting as other text.


def _slanted(cx: float, cy: float, length: float, height: float, degrees: float):
    """A reader's polygon for a line of text centred on (cx, cy), turned by *degrees*
    (negative rises to the right, as on a slanted title), corners in reading order."""
    a = math.radians(degrees)
    ux, uy = math.cos(a), math.sin(a)
    vx, vy = -uy, ux
    corners = [
        (-length / 2, -height / 2),
        (length / 2, -height / 2),
        (length / 2, height / 2),
        (-length / 2, height / 2),
    ]
    return tuple((cx + s * ux + t * vx, cy + s * uy + t * vy) for s, t in corners)


def _rectangle(polygon) -> tuple:
    xs = [x for x, _y in polygon]
    ys = [y for _x, y in polygon]
    return ((min(xs), min(ys)), (max(xs), min(ys)), (max(xs), max(ys)), (min(xs), max(ys)))


SLANTED_TITLE = _slanted(250, 330, 400, 70, -20)
# A credit line set level above the title's left end: inside the title's bounding rectangle,
# outside its polygon.
CREDIT_ABOVE = ((70, 262), (200, 262), (200, 282), (70, 282))
# The title's right half read again, turned with it.
MISREAD_ON_TITLE = _slanted(340, 297, 180, 60, -20)
# A box centred on the title's right end, turned with it: half on the title, half off it.
_END = math.radians(-20)
HALF_OFF_THE_END = _slanted(250 + 200 * math.cos(_END), 330 + 200 * math.sin(_END), 100, 70, -20)


def test_second_read_overlap_is_measured_on_polygons_not_rectangles():
    """Rectangles lie: the bounding rectangle of a slanted title covers the credit above it."""
    assert ocr_filter._polygon_share_inside(CREDIT_ABOVE, _rectangle(SLANTED_TITLE)) == 1.0
    assert ocr_filter._polygon_share_inside(CREDIT_ABOVE, SLANTED_TITLE) == 0.0
    assert ocr_filter._polygon_share_inside(MISREAD_ON_TITLE, SLANTED_TITLE) == pytest.approx(1.0)
    # Half of a box hanging over the title's end is half inside, whichever way the corners run.
    assert ocr_filter._polygon_share_inside(HALF_OFF_THE_END, SLANTED_TITLE) == pytest.approx(0.5)
    assert ocr_filter._polygon_share_inside(
        HALF_OFF_THE_END[::-1], SLANTED_TITLE[::-1]
    ) == pytest.approx(0.5)
    assert ocr_filter._glyph_height(SLANTED_TITLE) == pytest.approx(70)


def _second_read(
    box_bbox, *, box_pass="bottom", anchor_pass="full", category="other", valid=True
) -> bool:
    anchor = ocr_filter._DetectedBox("KILL BILL", 0.95, SLANTED_TITLE)
    box = ocr_filter._DetectedBox("NILL", 0.8, box_bbox, geometry_valid=valid)
    return ocr_filter._is_second_read(
        box, [anchor], pass_by_id={id(anchor): anchor_pass, id(box): box_pass}, category=category
    )


def test_a_second_read_is_another_pass_on_the_title_with_glyphs_of_its_size():
    assert _second_read(MISREAD_ON_TITLE)
    assert _second_read(MISREAD_ON_TITLE, box_pass="small_60")
    # The same pass reading two boxes there is two pieces of text, not one read twice.
    assert not _second_read(MISREAD_ON_TITLE, box_pass="full")
    # The credit above the slanted title, read by the top strip, is not on the title, and a box
    # half off the title's end is not on it enough.
    assert not _second_read(CREDIT_ABOVE, box_pass="top")
    assert not _second_read(HALF_OFF_THE_END)
    # Small type inside the title box (a mark in its slack): a tenth of the title's height.
    assert not _second_read(_slanted(340, 297, 120, 7, -20))
    # The gate's classifier keeps studio marks and director's credits, wherever they lie.
    assert not _second_read(MISREAD_ON_TITLE, category="studio")
    assert not _second_read(MISREAD_ON_TITLE, category="director")
    assert _second_read(MISREAD_ON_TITLE, category="billing")
    # A box whose polygon is in a turned frame takes no part.
    assert not _second_read(MISREAD_ON_TITLE, valid=False)


# Rule C on recorded reader output of real posters (the fixed reader, the smaller-copy retry
# on, the title-piece rule off, as on this machine). The eval3 fixtures are candidates the third
# blind evaluation rejected as text_heavy with a title found, labelled by looking in session E7.

SECOND_READS = {
    # NATT: the bottom strip, read at twice its size, on the RIVER of WIND RIVER.
    "wind-river-eval3-1": {"NATT"},
    # "si" and "ns": the bottom strip on "signs", read whole by the full pass.
    "signs-eval3-1": {"si", "ns"},
    # DEKSEKK: the bottom strip on BERSERK (the owner's poster).
    "berserk-the-golden-age-arc-ii-the-battle-for-doldrey-seed": {"DEKSEKK"},
    # EINTHSNOS: the full pass on the SUNSHINE the 40% copy read.
    "sunshine-eval3-1": {"EINTHSNOS"},
}


@pytest.mark.parametrize("name", sorted(SECOND_READS))
def test_second_read_rule_sets_aside_a_second_read_of_the_title(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixed_fixture(name)
    expected = SECOND_READS[name]
    off, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    assert _outcome(off) == "text_heavy"
    assert set(_counted(off)) == expected

    on, _reader = _run(
        fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False, second_read=True
    )

    assert on.accepted
    set_aside = [box for box in _boxes(on) if box["is_second_read"]]
    assert {box["text"] for box in set_aside} == expected
    assert on.diagnostics["second_read_rule"] == {
        "triggered": True,
        "second_reads": len(set_aside),
    }
    assert not any(box["counts_toward_rejection"] or box["is_title"] for box in set_aside)
    # Set aside, not made title: the title evidence and the title box are what they were, and
    # the box stays a leftover box (the ranking's text_residual feature still counts it).
    assert [box["is_title"] for box in _boxes(on)] == [box["is_title"] for box in _boxes(off)]
    assert on.title_bbox == off.title_bbox
    assert [box.text for box in on.residual_boxes] == [box.text for box in off.residual_boxes]


def _counted_on(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> dict:
    """Runs a poster with other text with the rule on; it stays rejected and *text* counts."""
    fixture = _fixed_fixture(name)
    assert fixture["label"] == "other_text"
    off, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    on, _reader = _run(
        fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False, second_read=True
    )
    assert _outcome(off) == _outcome(on) == "text_heavy"
    assert on.diagnostics["second_read_rule"]["triggered"] is True
    boxes = [box for box in _boxes(on) if box["text"] == text]
    assert boxes
    assert all(box["counts_toward_rejection"] and not box["is_second_read"] for box in boxes)
    return {"on": on, "boxes": boxes}


def _title_box(result: OCRCandidateResult, text: str) -> dict:
    return next(box for box in _boxes(result) if box["is_title"] and box["text"] == text)


def test_second_read_rule_keeps_a_studio_mark_inside_the_title_box(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The Incredibles: the top strip reads the Disney Pixar mark, which lies almost whole
    inside the full pass's THE INCREDIBLES box and is set large enough for the height bound.
    The gate's classifier calls it a studio mark, and a studio mark is never set aside."""
    run = _counted_on("the-incredibles-eval3-1", tmp_path, monkeypatch, "DisNEp·PIXAR")
    (mark,) = run["boxes"]
    title = _title_box(run["on"], "THE INCREDIBLES")
    assert (mark["pass"], mark["category"], title["pass"]) == ("top", "studio", "full")
    assert ocr_filter._polygon_share_inside(_polygon(mark), _polygon(title)) > 0.9


def _polygon(box: dict) -> tuple:
    return tuple(tuple(point) for point in box["bbox"])


def test_second_read_rule_keeps_a_credit_line_over_a_slanted_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Death Proof: QUENTIN TARANTINO'S over the slanted DEATH. The title's bounding rectangle
    takes in most of the credit; its polygon takes in a third."""
    run = _counted_on("death-proof-eval3-1", tmp_path, monkeypatch, "QUENTIN TARA")
    (credit,) = run["boxes"]
    title = _title_box(run["on"], "DEATH")
    inside = ocr_filter._polygon_share_inside(_polygon(credit), _polygon(title))
    rectangle = ocr_filter._polygon_share_inside(_polygon(credit), _rectangle(_polygon(title)))
    assert rectangle > 0.75 > 0.4 > inside


def test_second_read_rule_keeps_actor_names_under_the_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The Girl with the Dragon Tattoo: DANIEL CRAIG ROONEY MARA, read by the same pass as the
    title and partly inside its box: two pieces of text, not one read twice."""
    run = _counted_on(
        "the-girl-with-the-dragon-tattoo-eval3-1", tmp_path, monkeypatch, "DANIEL CRAIG ROONEY MARA"
    )
    (names,) = run["boxes"]
    assert names["pass"] == _title_box(run["on"], "DRAGON TATTOO")["pass"] == "full"


def test_second_read_rule_keeps_a_tagline_inside_a_large_title_box(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Abigail: the title is read only on the smaller copies, and its box there takes in the
    tagline DADDY'S LITTLE GIRL IS GETTING HUNGRY, read by the full pass and the top strip.
    The tagline is set at a twentieth of the title's height: the height bound keeps it."""
    run = _counted_on(
        "abigail-eval3-1", tmp_path, monkeypatch, "DADDY'S LITTLE GIRL IS GETTING HUNGRY"
    )
    (tagline,) = run["boxes"]
    title = _title_box(run["on"], "ABIGAL")
    assert (tagline["pass"], title["pass"]) == ("full", "small_60")
    assert ocr_filter._polygon_share_inside(_polygon(tagline), _polygon(title)) > 0.75
    assert ocr_filter._glyph_height(_polygon(tagline)) < 0.1 * ocr_filter._glyph_height(
        _polygon(title)
    )


def test_second_read_rule_keeps_artwork_text_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Monsters (the owner's poster): the INFECTED ZONE sign in the picture is not on the title."""
    fixture = _fixed_fixture("monsters-seed")
    on, _reader = _run(
        fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False, second_read=True
    )
    assert _outcome(on) == "text_heavy"
    assert _counted(on) == ["INFECTEBZONE"]
    assert on.diagnostics["second_read_rule"] == {"triggered": True, "second_reads": 0}


ACCEPTED_WITHOUT_THE_RULE = ["late-night-with-the-devil-4", "no-time-to-die-341"]


@pytest.mark.parametrize("name", ACCEPTED_WITHOUT_THE_RULE)
def test_second_read_rule_never_looks_at_a_poster_accepted_without_it(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    fixture = _fixed_fixture(name)
    off, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    on, reader = _run(
        fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False, second_read=True
    )

    assert off.accepted and on.accepted
    assert on.diagnostics["second_read_rule"] == {"triggered": False, "second_reads": 0}
    assert not any(box["is_second_read"] for box in _boxes(on))
    trace = json.loads(json.dumps(on.diagnostics))
    del trace["second_read_rule"]
    for box in trace["detected_boxes"]:
        del box["is_second_read"]
    assert trace == json.loads(json.dumps(off.diagnostics))
    assert len(reader.shapes) == len(fixture["calls"])


@pytest.mark.parametrize("name", sorted(SECOND_READS))
def test_second_read_switch_off_adds_nothing_to_the_trace(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """With the switch off the poster is rejected as before and the trace has no block or mark
    of the rule's (the earlier tests compare such traces with the stored ones exactly)."""
    fixture = _fixed_fixture(name)
    off, _reader = _run(fixture, tmp_path, monkeypatch, small_copy=True, title_piece=False)
    assert _outcome(off) == "text_heavy"
    assert "second_read_rule" not in off.diagnostics
    assert not any("is_second_read" in box for box in _boxes(off))


# A worker as _worker_main runs it, with PaddlePaddle imported (as loading OCR imports it) and
# no model: it says it is ready, then waits for a task until it is stopped.
_WORKER_UNTIL_STOPPED = """
import sys, time
from marquee.pipeline import ocr_filter

def init(*args, **kwargs):
    import paddle  # noqa: F401 - installs Paddle's C++ signal handlers

ocr_filter._init_worker = init
if sys.argv[1] == "without-the-fix":
    ocr_filter._stop_quietly_on_sigterm = lambda: None

class Tasks:
    def get(self):
        time.sleep(120)

    def cancel_join_thread(self):
        pass

class Results:
    def put(self, item):
        print("ready", flush=True)

ocr_filter._worker_main(Tasks(), Results(), set(), set())
"""


def _stop_a_worker(mode: str) -> tuple[int, str]:
    import signal
    import time

    process = subprocess.Popen(
        [sys.executable, "-c", _WORKER_UNTIL_STOPPED, mode],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert process.stdout is not None
    lines = []
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        line = process.stdout.readline()
        if not line:
            break
        lines.append(line)
        if line.strip() == "ready":
            break
    assert lines and lines[-1].strip() == "ready", "".join(lines)
    process.send_signal(signal.SIGTERM)
    rest, _ = process.communicate(timeout=60)
    return process.returncode, rest


def test_an_ocr_worker_stopped_with_sigterm_prints_no_paddle_traceback() -> None:
    code, output = _stop_a_worker("with-the-fix")
    assert code == -15
    assert "Termination signal" not in output
    assert "C++ Traceback" not in output
    # Without it, Paddle's handler prints its traceback: the check above can see one.
    code, output = _stop_a_worker("without-the-fix")
    assert "Termination signal" in output


# Text profiles. A built-in hands the gate only its mode, exactly as before custom profiles;
# a custom profile hands its rules. The knobs below were written out from ``main`` at
# 6924322, before ``effective_gate_knobs`` learned the rules.

_MAIN_ALLOW_MAP = {
    "title": True,
    "director": False,
    "studio": False,
    "rating": False,
    "tagline": False,
    "billing": False,
    "season": False,
    "season_title": False,
    "season_edition": False,
}
_MAIN_KNOBS = {
    "allow_map": _MAIN_ALLOW_MAP,
    "max_residual_boxes": 0,
    "max_residual_area_fraction": 0.04,
    "require_title": True,
}
OLD_CUSTOM_WITH_STUDIO = {
    "mode": "custom",
    "allow_title": True,
    "allow_director": False,
    "allow_studio": True,
    "allow_rating": False,
    "allow_tagline": False,
    "allow_billing": False,
    "allow_season": False,
    "allow_season_title": False,
    "allow_season_edition": False,
    "max_residual_boxes": 0,
    "max_residual_area_fraction": 0.04,
    "require_title": True,
}
"""The payload the Engine tab's old ``custom`` mode with Studio handed the gate."""
TITLE_AND_STUDIO = {"mode": "custom", "rules": {"title": "required", "studio": "optional"}}


@pytest.mark.parametrize(
    ("payload", "mode"),
    [
        (None, "title_only"),
        ({"mode": "title_only"}, "title_only"),
        ({"mode": "textless"}, "textless"),
    ],
)
def test_the_built_ins_and_no_profile_resolve_as_main_did(
    monkeypatch: pytest.MonkeyPatch, payload: dict | None, mode: str
) -> None:
    _defaults(monkeypatch)
    assert ocr_filter.effective_gate_knobs(payload) == {"mode": mode, **_MAIN_KNOBS}


def test_title_and_studio_resolves_to_the_old_custom_with_studio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _defaults(monkeypatch)
    old = ocr_filter.effective_gate_knobs(OLD_CUSTOM_WITH_STUDIO)
    new = ocr_filter.effective_gate_knobs(TITLE_AND_STUDIO)
    assert old == {
        "mode": "custom",
        **_MAIN_KNOBS,
        "allow_map": {**_MAIN_ALLOW_MAP, "studio": True},
    }
    assert new["required"] == []
    assert {
        key: value for key, value in new["allow_map"].items() if key not in {"format", "other"}
    } == (old["allow_map"])
    assert (new["allow_map"]["format"], new["allow_map"]["other"]) == (False, False)
    assert {key: new[key] for key in old if key != "allow_map"} == {
        key: old[key] for key in old if key != "allow_map"
    }


class _LenientReader(_RecordedReader):
    """The recorded answers while the calls match them; no text for a call the recording
    has not (a profile can ask for a pass the recording's own profile did not)."""

    def predict(self, image: np.ndarray):
        index = len(self.shapes)
        shape = [int(image.shape[0]), int(image.shape[1])]
        self.shapes.append(shape)
        if index >= len(self.recorded) or self.recorded[index]["shape"] != shape:
            return []
        self.shapes.pop()
        return super().predict(image)


def _replay(fixture: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: dict):
    _defaults(monkeypatch)
    monkeypatch.setattr(ocr_filter, "_worker_ocr", _LenientReader(fixture["calls"]))
    path = tmp_path / "poster.png"
    Image.new("RGB", tuple(fixture["image_size"]), "black").save(path)
    extras = {**fixture["extras"], "profile": profile}
    extras["studio_tokens"] = set(extras.get("studio_tokens", ()))
    return ocr_filter._process_image(
        str(path),
        set(fixture.get("title_tokens") or fixture["movie_title"].lower().split()),
        set(fixture["director_tokens"]),
        title_text=fixture["title_text"],
        extras=extras,
    )


_RECORDED = sorted([*FIXTURES.glob("*.json"), *FIXED_FIXTURES.glob("*.json")])


@pytest.mark.parametrize("path", _RECORDED, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_title_and_studio_decides_as_the_old_custom_on_the_recorded_reads(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = json.loads(path.read_text())
    old = _replay(fixture, tmp_path, monkeypatch, OLD_CUSTOM_WITH_STUDIO)
    new = _replay(fixture, tmp_path, monkeypatch, TITLE_AND_STUDIO)
    assert (new.accepted, new.reason) == (old.accepted, old.reason)
    assert new.detected_text == old.detected_text
    old_decision = old.diagnostics["decision"]
    new_decision = dict(new.diagnostics["decision"])
    assert (new_decision.pop("required"), new_decision.pop("missing")) == ([], [])
    new_decision["allow_map"] = {
        key: value
        for key, value in new_decision["allow_map"].items()
        if key not in {"format", "other"}
    }
    assert new_decision == old_decision


def test_most_recorded_reads_reach_the_custom_rules() -> None:
    """The equivalence above is not empty: most recordings read text and no format word."""
    reached = 0
    for path in _RECORDED:
        fixture = json.loads(path.read_text())
        texts = " ".join(" ".join(call["texts"]) for call in fixture["calls"]).lower()
        if (
            texts.strip()
            and not set(ocr_filter._normalise(texts).split()) & ocr_filter.FORMAT_BLOCKLIST
        ):
            reached += 1
    assert reached >= 20


# New behaviour under custom profiles, on made-up reads of a 500 x 750 poster of "Dune".

_DUNE = ("DUNE", 60, 500, 440, 620)


class _OnePass:
    """The full pass reads ``boxes``; every other pass reads nothing."""

    def __init__(self, boxes: list[tuple[str, float, float, float, float]]):
        self.boxes = boxes
        self.calls = 0

    def predict(self, image: np.ndarray):
        self.calls += 1
        if self.calls > 1 or not self.boxes:
            return []
        return [
            {
                "rec_texts": [text for text, *_ in self.boxes],
                "rec_scores": [0.99] * len(self.boxes),
                "rec_polys": [
                    np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float32)
                    for _, x0, y0, x1, y1 in self.boxes
                ],
            }
        ]


def _gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boxes: list[tuple[str, float, float, float, float]],
    rules: dict[str, str] | None,
    *,
    tagline: str = "fear is the mind killer",
    profile: dict | None = None,
    extra_allowed: list[str] | None = None,
) -> OCRCandidateResult:
    _defaults(monkeypatch)
    monkeypatch.setattr(ocr_filter, "_worker_ocr", _OnePass(boxes))
    path = tmp_path / "dune.png"
    Image.new("RGB", (500, 750), "black").save(path)
    if profile is None:
        profile = {"mode": "title_only"} if rules is None else {"mode": "custom", "rules": rules}
    extras: dict = {"profile": profile, "tagline": tagline}
    if extra_allowed:
        extras["extra_allowed"] = extra_allowed
    return ocr_filter._process_image(
        str(path),
        {"dune"},
        {"villeneuve"},
        title_text="dune",
        extras=extras,
    )


def _categories(result: OCRCandidateResult) -> dict[str, str]:
    return {box["text"]: box["category"] for box in _boxes(result)}


IMAX = ("IMAX", 150, 650, 350, 700)
DATE = ("IN THEATERS DECEMBER", 20, 300, 160, 330)
RATING_QUIET = ("PG-13", 20, 730, 50, 740)
YEAR_CENTRED = ("2021", 230, 200, 270, 210)
TITLE = {"title": "required"}


def test_format_not_allowed_rejects_as_before_and_built_ins_never_say_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built_in = _gate(tmp_path, monkeypatch, [_DUNE, IMAX], None)
    assert built_in.reason == "format_blocklist"
    assert "format" not in _categories(built_in).values()
    assert "required" not in built_in.diagnostics["decision"]
    custom = _gate(tmp_path, monkeypatch, [_DUNE, IMAX], TITLE)
    assert custom.reason == "format_blocklist"
    assert _categories(custom)["IMAX"] == "format"


@pytest.mark.parametrize("rule", ["optional", "required"])
def test_format_allowed_lets_a_format_mark_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rule: str
) -> None:
    result = _gate(tmp_path, monkeypatch, [_DUNE, IMAX], {**TITLE, "format": rule})
    assert result.accepted
    decision = result.diagnostics["decision"]
    assert decision["allow_map"]["format"] is True
    assert decision["missing"] == []


def test_format_required_and_not_read_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _gate(tmp_path, monkeypatch, [_DUNE], {**TITLE, "format": "required"})
    assert result.reason == "missing_required"
    assert result.diagnostics["decision"]["required"] == ["format"]
    assert result.diagnostics["decision"]["missing"] == ["format"]


def test_other_text_optional_lets_other_text_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _gate(tmp_path, monkeypatch, [_DUNE, DATE], None).reason == "text_heavy"
    assert _gate(tmp_path, monkeypatch, [_DUNE, DATE], TITLE).reason == "text_heavy"
    result = _gate(tmp_path, monkeypatch, [_DUNE, DATE], {**TITLE, "other": "optional"})
    assert result.accepted
    assert _categories(result)[DATE[0]] == "other"


def test_a_required_element_present_and_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_rating = ("PG-13", 150, 650, 350, 700)
    present = _gate(tmp_path, monkeypatch, [_DUNE, big_rating], {**TITLE, "rating": "required"})
    assert present.accepted
    missing = _gate(tmp_path, monkeypatch, [_DUNE], {**TITLE, "rating": "required"})
    assert missing.reason == "missing_required"
    assert missing.diagnostics["decision"]["missing"] == ["rating"]


def test_a_required_element_present_only_under_the_significance_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A small rating mark is not significant, so it never rejects a poster; it still shows
    the rating is there, because a rating rests on a pattern."""
    result = _gate(tmp_path, monkeypatch, [_DUNE, RATING_QUIET], {**TITLE, "rating": "required"})
    assert result.accepted
    region = next(box for box in _boxes(result) if box["text"] == "PG-13")
    assert region["is_significant"] is False


def test_a_position_guess_under_the_significance_filter_does_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A centred short box is a tagline only by its place: under the filter that is not
    enough. TMDB's tagline read under the filter is."""
    rules = {**TITLE, "tagline": "required"}
    guessed = _gate(tmp_path, monkeypatch, [_DUNE, YEAR_CENTRED], rules)
    region = next(box for box in _boxes(guessed) if box["text"] == "2021")
    assert region["is_significant"] is False and region["category"] == "tagline"
    assert guessed.reason == "missing_required"
    matched = _gate(tmp_path, monkeypatch, [_DUNE, YEAR_CENTRED], rules, tagline="2021")
    assert matched.accepted


def test_nothing_read_is_accepted_only_when_nothing_is_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _gate(tmp_path, monkeypatch, [], {"title": "optional"}).accepted
    assert _gate(tmp_path, monkeypatch, [], {}).accepted
    assert _gate(tmp_path, monkeypatch, [], {"title": "optional", "rating": "required"}).reason == (
        "no_text"
    )
    assert _gate(tmp_path, monkeypatch, [], TITLE).reason == "no_text"


def test_a_custom_trace_is_finite_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _gate(tmp_path, monkeypatch, [_DUNE, IMAX], {**TITLE, "format": "required"})
    text = json.dumps(result.diagnostics, allow_nan=False)
    assert '"required": ["format"]' in text


# Reading and deciding (the gate split in two). The live gate reads, then decides; a re-sort
# decides again from what a run recorded.


def _decide_again(result: OCRCandidateResult, extras: dict, context) -> OCRCandidateResult:
    reading = ocr_filter.TextReading.from_json(json.loads(json.dumps(result.reading)))
    return ocr_filter.decide_reading(result.image_path, reading, context, extras)


def _same_result(a: OCRCandidateResult, b: OCRCandidateResult) -> None:
    assert (a.accepted, a.reason, a.detected_text) == (b.accepted, b.reason, b.detected_text)
    assert a.title_bbox == b.title_bbox
    assert a.residual_boxes == b.residual_boxes
    assert a.diagnostics == b.diagnostics


POLICIES = {
    "title_only": {"profile": {"mode": "title_only"}},
    "textless": {"profile": {"mode": "textless"}},
    "custom": {"profile": {"mode": "custom", "rules": {"title": "required", "other": "optional"}}},
}


@pytest.mark.parametrize("policy", list(POLICIES))
@pytest.mark.parametrize("path", _RECORDED, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_a_recorded_reading_decides_exactly_as_the_live_gate(
    path: Path, policy: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through JSON and back, a poster's reading gives the live gate's decision and trace."""
    fixture = json.loads(path.read_text())
    live = _replay(fixture, tmp_path, monkeypatch, POLICIES[policy]["profile"])
    assert live.reading is not None
    extras = {**fixture["extras"], **POLICIES[policy]}
    extras["studio_tokens"] = set(extras.get("studio_tokens", ()))
    context = ocr_filter.gate_context(
        set(fixture.get("title_tokens") or fixture["movie_title"].lower().split()),
        set(fixture["director_tokens"]),
        fixture["title_text"],
        extras,
    )
    _same_result(live, _decide_again(live, extras, context))


def test_the_reading_does_not_depend_on_the_profile(tmp_path: Path, monkeypatch) -> None:
    """A poster with no title and nothing significant gets the title recovery and the
    smaller copies under Textless too (Textless accepted it unread before the split)."""
    year = ("2021", 230, 200, 270, 210)
    title_only = _gate(tmp_path, monkeypatch, [year], None)
    textless = _gate(tmp_path, monkeypatch, [year], None, profile={"mode": "textless"})
    assert title_only.reading == textless.reading
    passes = title_only.diagnostics["passes_run"]
    assert "title_recovery" in passes and "small_60" in passes
    assert title_only.reason == "no_title" and textless.accepted


def test_a_format_word_stops_the_extra_passes_as_it_did(tmp_path: Path, monkeypatch) -> None:
    result = _gate(tmp_path, monkeypatch, [IMAX], None, profile={"mode": "textless"})
    assert "title_recovery" not in result.diagnostics["passes_run"]
    assert "small_60" not in result.diagnostics["passes_run"]


def test_a_reading_of_another_version_is_refused() -> None:
    with pytest.raises(ValueError):
        ocr_filter.TextReading.from_json({"version": 99})
    with pytest.raises(ValueError):
        ocr_filter.TextReading.from_json({"version": ocr_filter.READING_VERSION})


# Additional allowed text: a movie's own phrases, allowed under any profile, never required.

DATE_PHRASE = "In theaters December"


def test_a_box_of_the_phrase_is_allowed_and_marked(tmp_path: Path, monkeypatch) -> None:
    assert _gate(tmp_path, monkeypatch, [_DUNE, DATE], None).reason == "text_heavy"
    result = _gate(tmp_path, monkeypatch, [_DUNE, DATE], None, extra_allowed=[DATE_PHRASE])
    assert result.accepted
    region = next(box for box in _boxes(result) if box["text"] == DATE[0])
    assert region["is_allowed_extra"] is True and region["is_significant"] is True
    assert region["counts_toward_rejection"] is False
    decision = result.diagnostics["decision"]
    assert decision["extra_allowed"] == [DATE_PHRASE] and decision["allowed_extra_count"] == 1
    # It stays a leftover box, so the ranking's text_residual still counts it.
    assert [box.text for box in result.residual_boxes] == [DATE[0]]


def test_a_piece_of_the_phrase_is_allowed(tmp_path: Path, monkeypatch) -> None:
    piece = ("IN THEATERS", 20, 300, 160, 330)
    result = _gate(
        tmp_path, monkeypatch, [_DUNE, piece], None, extra_allowed=["In theaters December 2021"]
    )
    assert result.accepted


def test_a_box_with_one_word_outside_the_phrase_is_not(tmp_path: Path, monkeypatch) -> None:
    result = _gate(tmp_path, monkeypatch, [_DUNE, DATE], None, extra_allowed=["In theaters"])
    assert result.reason == "text_heavy"


def test_no_phrases_leave_the_trace_as_it_was(tmp_path: Path, monkeypatch) -> None:
    result = _gate(tmp_path, monkeypatch, [_DUNE, DATE], None)
    assert all("is_allowed_extra" not in box for box in _boxes(result))
    assert "extra_allowed" not in result.diagnostics["decision"]


@pytest.mark.parametrize("profile", [{"mode": "title_only"}, {"mode": "textless"}])
def test_an_allowed_format_word_skips_the_format_rule_under_each_built_in(
    tmp_path: Path, monkeypatch, profile: dict
) -> None:
    boxes = [_DUNE, IMAX] if profile["mode"] == "title_only" else [IMAX]
    assert _gate(tmp_path, monkeypatch, boxes, None, profile=profile).reason == "format_blocklist"
    allowed = _gate(tmp_path, monkeypatch, boxes, None, profile=profile, extra_allowed=["IMAX"])
    assert allowed.accepted


def test_textless_allows_a_phrase_but_never_requires_it(tmp_path: Path, monkeypatch) -> None:
    textless = {"mode": "textless"}
    assert _gate(tmp_path, monkeypatch, [DATE], None, profile=textless).reason == "text_heavy"
    assert _gate(
        tmp_path, monkeypatch, [DATE], None, profile=textless, extra_allowed=[DATE_PHRASE]
    ).accepted
    # Nothing read, a phrase listed: still accepted (the phrase is never required).
    assert _gate(
        tmp_path, monkeypatch, [], None, profile=textless, extra_allowed=[DATE_PHRASE]
    ).accepted


def test_the_text_reader_writes_no_log_of_its_own(caplog: pytest.LogCaptureFixture) -> None:
    """The library writes to the error stream itself, in colour, and describes every weight it
    loads; only its warnings belong in the worker's log, in the log's own form."""
    import logging

    own = logging.getLogger("paddlex")
    before = (list(own.handlers), own.propagate, own.level)
    own.addHandler(logging.StreamHandler())
    own.propagate = False
    try:
        ocr_filter._quiet_text_reader()
        own.info("If your task is similar to the task of the checkpoint")
        own.warning("a font is missing")
        assert own.handlers == []
        assert [record.message for record in caplog.records] == ["a font is missing"]
    finally:
        own.handlers[:], own.propagate = before[0], before[1]
        own.setLevel(before[2])


# The deciding rules: what a kept reading decides with each of them on and off. A box is its
# text, its place, and how surely it was read (0.99 when not given); the poster is 500 by 750.

_TITLE_ONLY = {"mode": "title_only"}
_TEXTLESS = {"mode": "textless"}


def _custom(**rules: str) -> dict:
    return {"mode": "custom", "rules": {"title": "required", **rules}}


def _decide(
    monkeypatch: pytest.MonkeyPatch,
    boxes: list[tuple],
    *on: str,
    title: str = "Dune",
    director: str | None = None,
    studios: tuple[str, ...] = (),
    tagline: str | None = None,
    profile: dict | None = None,
    extra_allowed: tuple[str, ...] = (),
    aliases: tuple[str, ...] = (),
    require_title: bool = True,
) -> OCRCandidateResult:
    """Decide a reading of ``boxes`` with only the rules ``on`` switched on. ``aliases`` are
    the movie's other titles, in plain words."""
    _defaults(monkeypatch)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_REQUIRE_TITLE", require_title)
    for name in (*DECIDING_RULES, NEVER_TITLE, ALIASES, *NEWER_MODEL_RULES, BIG_LETTERING):
        monkeypatch.setattr(ocr_filter.pipeline_settings, name, name in on)
    movie = ocr_filter.PosterTextFilter(
        title,
        director=director,
        studios=list(studios),
        tagline=tagline,
        num_workers=1,
        extra_allowed=list(extra_allowed),
        title_aliases=[TitleAlias(alias, alias.lower()) for alias in aliases],
    )
    reading = ocr_filter.TextReading(
        image_width=500,
        image_height=750,
        boxes=[
            ocr_filter._DetectedBox(
                text=text,
                confidence=confidence[0] if confidence else 0.99,
                bbox=((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
            )
            for text, x0, y0, x1, y1, *confidence in boxes
        ],
        passes=["full"] * len(boxes),
        passes_run=["full"],
    )
    extras = {**movie.policy_extras(), "profile": profile or _TITLE_ONLY}
    return ocr_filter.decide_reading(Path("poster.png"), reading, movie.gate_context(), extras)


DUNE_LINE = ("DUNE", 60, 500, 440, 620)
OVER_TITLE = (210, 570, 290, 585)
"""A small box whose centre is within OCR_TITLE_PROXIMITY_PIXELS of the title's."""
NEAR = "OCR_CONFIDENT_NEAR_TITLE_COUNTS"
DIRECTOR = "OCR_DIRECTOR_WORDS_COUNT"
MARKS = "OCR_SHORT_STUDIO_MARKS"
FORMATS = "OCR_FORMAT_WHOLE_MARKS"
COLUMN = "OCR_COLUMN_TITLE"
FOLD = "OCR_FOLD_RESCUE"
BRACKETS = "OCR_IGNORE_BRACKET_TOKENS"
NEVER_TITLE = "OCR_STUDIO_MARK_NEVER_TITLE"
ALIASES = "OCR_TITLE_ALIASES"
SHORT_PIECE = "OCR_RECOVERY_SHORT_PIECE_RULE"
SHORT_FIND = "OCR_SHORT_FIND_RULE"
GLYPH_ONCE = "OCR_BAND_GLYPH_ONCE"
ODD_SPELLING = "OCR_ODD_SPELLING_RULE"
TITLE_SIZE = "OCR_TITLE_SIZE_MISREAD_RULE"
NEWER_MODEL_RULES = (SHORT_FIND, GLYPH_ONCE, ODD_SPELLING, TITLE_SIZE)
BIG_LETTERING = "OCR_BIG_TITLE_LETTERING_RULE"


def test_confident_text_near_the_title_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A mark over the title was excused as garble because of where it stood."""
    boxes = [DUNE_LINE, ("PICTURES", *OVER_TITLE, 0.83)]
    assert _decide(monkeypatch, boxes).accepted
    counted = _decide(monkeypatch, boxes, NEAR)
    assert counted.reason == "text_heavy"
    region = _boxes(counted)[1]
    assert region["is_significant"] and region["significant_reason"] == "word_level"
    assert region["proximity_discounted"] is False


def test_garble_near_the_title_is_still_excused(monkeypatch: pytest.MonkeyPatch) -> None:
    for text, confidence in (("PICTVRES", 0.79), ("15", 0.95), ("NE", 0.99)):
        boxes = [DUNE_LINE, (text, *OVER_TITLE, confidence)]
        assert _decide(monkeypatch, boxes, NEAR).accepted, text
    at_the_bound = [DUNE_LINE, ("PICTURES", *OVER_TITLE, 0.80)]
    assert not _decide(monkeypatch, at_the_bound, NEAR).accepted


def test_the_directors_words_count(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [DUNE_LINE, ("DENIS VILLENEUVE", 180, 100, 300, 115)]
    movie = {"director": "Denis Villeneuve"}
    assert _decide(monkeypatch, boxes, **movie).accepted
    assert _decide(monkeypatch, boxes, DIRECTOR, **movie).reason == "text_heavy"
    # A word the title holds as well stays excused.
    title_word = [("DENIS THE MENACE", 60, 500, 440, 620), ("DENIS", 180, 100, 300, 115)]
    assert _decide(
        monkeypatch, title_word, DIRECTOR, title="Denis the Menace", director="Denis Villeneuve"
    ).accepted


def test_a_custom_profile_that_allows_the_director_still_allows_one_word_of_the_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [DUNE_LINE, ("VILLENEUVE", 180, 100, 300, 115)]
    for rule in ("optional", "required"):
        profile = _custom(director=rule)
        before = _decide(monkeypatch, boxes, director="Denis Villeneuve", profile=profile)
        after = _decide(monkeypatch, boxes, DIRECTOR, director="Denis Villeneuve", profile=profile)
        assert after.accepted is before.accepted and after.reason == before.reason
    other = _custom(rating="optional")
    assert _decide(monkeypatch, boxes, director="Denis Villeneuve", profile=other).accepted
    assert not _decide(
        monkeypatch, boxes, DIRECTOR, director="Denis Villeneuve", profile=other
    ).accepted


@pytest.mark.parametrize("mark", ["A24", "MGM", "FOX", "HBO", "WB"])
def test_a_short_studio_mark_counts(mark: str, monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [DUNE_LINE, (mark, 220, 40, 280, 60)]
    assert _decide(monkeypatch, boxes).accepted
    counted = _decide(monkeypatch, boxes, MARKS)
    assert counted.reason == "text_heavy"
    assert _boxes(counted)[1]["significant_reason"] == "studio_mark"
    assert _boxes(counted)[1]["category"] == "studio"
    # Near the title too: the mark is the reason, not the place.
    assert not _decide(monkeypatch, [DUNE_LINE, (mark, *OVER_TITLE)], MARKS).accepted


def test_a_short_mark_is_a_whole_word_read_surely_and_not_the_titles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for text, confidence in (("A24", 0.79), ("FOXY", 0.79), ("WBX", 0.99), ("A 24", 0.99)):
        boxes = [DUNE_LINE, (text, *OVER_TITLE, confidence)]
        assert _decide(monkeypatch, boxes, MARKS).accepted, text
    fox = [("FANTASTIC MR FOX", 60, 500, 440, 620), ("FOX", 220, 40, 280, 60)]
    assert _decide(monkeypatch, fox, MARKS, title="Fantastic Mr. Fox").accepted


def test_a_custom_profile_that_allows_the_studio_allows_a_short_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [DUNE_LINE, ("WB", 220, 40, 280, 60)]
    assert _decide(monkeypatch, boxes, MARKS, profile=_custom(studio="optional")).accepted
    assert not _decide(monkeypatch, boxes, MARKS, profile=_custom(rating="optional")).accepted
    # FOX in an actor's name counts, and is not the studio's.
    name = _decide(monkeypatch, [DUNE_LINE, ("A. FOX", 220, 40, 280, 60)], MARKS)
    assert name.reason == "text_heavy" and _boxes(name)[1]["category"] != "studio"


HIGH, LOW = (220, 200, 280, 220), (220, 700, 280, 715)
"""Where a short box is read as a tagline, and where as part of a billing block."""


@pytest.mark.parametrize("text", ["HBO MAX", "FOX 2000", "A. FOX"])
def test_a_mark_among_other_words_is_allowed_where_the_studio_is(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With words beside the mark the box's class is a guess from its place, and none of those
    words counts by itself. A profile that allows the studio accepted it before the rule."""
    for place, guess in ((HIGH, "tagline"), (LOW, "billing")):
        boxes = [DUNE_LINE, (text, *place)]
        assert _decide(monkeypatch, boxes, MARKS).reason == "text_heavy"
        for profile in (_custom(studio="optional"), _custom(**{guess: "optional"})):
            assert _decide(monkeypatch, boxes, profile=profile).accepted
            allowed = _decide(monkeypatch, boxes, MARKS, profile=profile)
            region = _boxes(allowed)[1]
            assert allowed.accepted and region["category"] == guess
            assert region["is_significant"] and not region["counts_toward_rejection"]
        other = _decide(monkeypatch, boxes, MARKS, profile=_custom(rating="optional"))
        assert other.reason == "text_heavy" and _boxes(other)[1]["counts_toward_rejection"]


def test_a_mark_among_other_words_is_no_studio_a_profile_requires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An actor called Fox does not make a poster one that shows its studio."""
    boxes = [DUNE_LINE, ("A. FOX", *HIGH)]
    profile = _custom(studio="required")
    for on in ((), (MARKS,)):
        assert _decide(monkeypatch, boxes, *on, profile=profile).reason == "missing_required"
    alone = [DUNE_LINE, ("FOX", *HIGH)]
    assert _decide(monkeypatch, alone, MARKS, profile=profile).accepted


def test_the_studio_allows_a_mark_and_not_the_words_that_count_beside_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _custom(studio="optional")
    credited = [DUNE_LINE, ("FOX PRESENTS TIMOTHEE", *HIGH)]
    large = [DUNE_LINE, ("HBO MAX", 40, 150, 460, 300)]
    for boxes in (credited, large):
        for on in ((), (MARKS,)):
            assert _decide(monkeypatch, boxes, *on, profile=profile).reason == "text_heavy"


def test_ray_alone_is_not_a_format_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every Ray Winstone poster was filed under format marks. It stays rejected, for its
    other text."""
    boxes = [DUNE_LINE, ("RAY WINSTONE", 180, 100, 300, 115)]
    assert _decide(monkeypatch, boxes).reason == "format_blocklist"
    assert _decide(monkeypatch, boxes, FORMATS).reason == "text_heavy"
    blu_ray = [DUNE_LINE, ("BLU-RAY", 180, 100, 300, 115)]
    assert _decide(monkeypatch, blu_ray, FORMATS).reason == "format_blocklist"


def test_a_word_of_the_title_is_not_a_format_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("ULTRA VIOLET", 60, 500, 440, 620)]
    assert _decide(monkeypatch, boxes, title="Ultra Violet").reason == "format_blocklist"
    assert _decide(monkeypatch, boxes, FORMATS, title="Ultra Violet").accepted
    assert _decide(monkeypatch, boxes, FORMATS).reason == "format_blocklist"


MADS_COLUMN = [
    (letter, 230 + shift, 150 + 120 * place, 290 + shift, 230 + 120 * place)
    for place, (letter, shift) in enumerate((("M", 0), ("A", 12), ("D", -10), ("S", 0)))
]


def test_letters_set_down_the_poster_are_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    before = _decide(monkeypatch, MADS_COLUMN, title="MadS")
    assert before.reason == "no_title"
    found = _decide(monkeypatch, MADS_COLUMN, COLUMN, title="MadS")
    assert found.accepted and found.residual_boxes == []
    assert {box["title_match_source"] for box in _boxes(found)} == {"letter_column"}
    # One letter in four missed is still most of the title.
    assert _decide(monkeypatch, MADS_COLUMN[:3], COLUMN, title="MadS").accepted


def test_a_column_that_does_not_spell_most_of_the_title_is_not_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_of_order = [MADS_COLUMN[i][:1] + MADS_COLUMN[j][1:] for i, j in enumerate((3, 2, 1, 0))]
    # Far enough apart that they are not one band of letters either.
    apart = [("M", 230, 60, 290, 120), ("A", 230, 300, 290, 360), ("D", 230, 560, 290, 620)]
    assert _decide(monkeypatch, apart, COLUMN, title="MadS").accepted
    aside = [apart[0], ("A", 280, 300, 340, 360), apart[2]]
    small = [(text, x0, y0, x1, y0 + 20) for text, x0, y0, x1, _y1 in MADS_COLUMN]
    unsure = [(*box, 0.69) for box in MADS_COLUMN]
    for boxes in (MADS_COLUMN[:2], out_of_order, aside, small, unsure):
        assert _decide(monkeypatch, boxes, COLUMN, title="MadS").reason == "no_title"
    long_title = _decide(monkeypatch, MADS_COLUMN, COLUMN, title="Mad Scientists")
    assert long_title.reason == "no_title"


@pytest.mark.parametrize(("title", "glyphs"), [("Se7en", "SE7EN"), ("M3GAN", "M3GAN")])
def test_a_digit_in_a_column_stands_where_the_title_has_it(
    title: str, glyphs: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def column(text: str) -> list[tuple]:
        return [(ch, 230, 40 + 130 * i, 290, 130 + 130 * i) for i, ch in enumerate(text)]

    assert _decide(monkeypatch, column(glyphs), title=title).reason == "no_title"
    found = _decide(monkeypatch, column(glyphs), COLUMN, title=title)
    assert found.accepted
    assert {box["title_match_source"] for box in _boxes(found)} == {"letter_column"}
    # Another digit, or the same one elsewhere, is no title.
    moved = "".join(ch for ch in glyphs if ch.isalpha()) + next(filter(str.isdigit, glyphs))
    for wrong in (glyphs.replace("7", "9").replace("3", "9"), moved):
        assert not _decide(monkeypatch, column(wrong), COLUMN, title=title).accepted


def test_a_column_of_digits_alone_is_no_title(monkeypatch: pytest.MonkeyPatch) -> None:
    year = [(ch, 230, 60 + 150 * i, 290, 150 + 150 * i) for i, ch in enumerate("2010")]
    assert not _decide(monkeypatch, year, COLUMN, title="2010: Odyssey").accepted


def test_a_column_is_looked_for_only_when_nothing_else_is_the_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [("MADS", 60, 30, 440, 120), *MADS_COLUMN]
    result = _decide(monkeypatch, boxes, COLUMN, title="MadS")
    sources = {box["title_match_source"] for box in _boxes(result) if box["is_title"]}
    assert "letter_column" not in sources


def test_a_title_in_full_width_letters_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("ＡＢＩＧＡＩＬ", 60, 500, 440, 560)]
    before = _decide(monkeypatch, boxes, title="Abigail")
    assert before.reason == "no_text" and "fold_rescue" not in before.diagnostics
    found = _decide(monkeypatch, boxes, FOLD, title="Abigail")
    assert found.accepted and found.title_bbox is not None
    assert found.diagnostics["fold_rescue"] == {"triggered": True, "accepted": True}
    # The trace keeps the letters the reader gave.
    assert _boxes(found)[0]["text"] == "ＡＢＩＧＡＩＬ"


@pytest.mark.parametrize(
    ("text", "title"),
    [("AD ΛSTRΛ", "Ad Astra"), ("AMÉLIE", "Amelie"), ("ΛMELIE", "Amélie"), ("ＲＯＭＡ", "Roma")],
)
def test_accented_and_look_alike_letters_are_read_as_plain_ones(
    text: str, title: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _decide(monkeypatch, [(text, 60, 500, 440, 560)], FOLD, title=title).accepted


def test_folding_never_rejects_a_poster(monkeypatch: pytest.MonkeyPatch) -> None:
    """A full-width piece of a title nothing saw before would count as other text."""
    boxes = [DUNE_LINE, ("ＳＣＩＥＮＣＥ", 60, 100, 440, 200)]
    result = _decide(monkeypatch, boxes, FOLD)
    assert result.accepted
    assert result.diagnostics["fold_rescue"] == {"triggered": False, "accepted": False}


def test_folding_keeps_the_first_reason_when_it_does_not_accept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [("ＡＢＩＧＡＩＬ", 60, 500, 440, 560), ("ＣＯＭＩＮＧ ＳＯＯＮ", 60, 100, 440, 200)]
    result = _decide(monkeypatch, boxes, FOLD, title="Abigail")
    assert result.reason == "no_text"
    assert result.diagnostics["fold_rescue"] == {"triggered": True, "accepted": False}


def test_a_title_found_by_folding_needs_three_letters(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 2 on a street sign, read as "②", made a textless poster a titled one."""
    assert not _decide(monkeypatch, [("②", 200, 500, 300, 600)], FOLD, title="Zootopia 2").accepted
    assert _decide(monkeypatch, [("ＡＳＨ", 200, 500, 300, 600)], FOLD, title="Ash").accepted
    assert not _decide(monkeypatch, [("ＩＴ", 200, 500, 300, 600)], FOLD, title="It").accepted


def test_folding_is_put_back_and_leaves_the_movies_own_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = ocr_filter.PosterTextFilter("Amélie", num_workers=1)
    context = movie.gate_context()
    assert context.title_text == "am lie"
    assert context.folded is not None and context.folded.title_text == "amelie"
    assert context.folded.folded is None
    assert ocr_filter.PosterTextFilter("Dune", num_workers=1).gate_context().folded is None
    _decide(monkeypatch, [("ＡＢＩＧＡＩＬ", 60, 500, 440, 560)], FOLD, title="Abigail")
    assert ocr_filter._normalise("Amélie") == "am lie"


def test_a_token_in_square_brackets_is_never_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reader made "[Table]" up on a textless poster; it matched ALIEN loosely."""
    boxes = [("[Table]", 200, 300, 300, 318)]
    before = _decide(monkeypatch, boxes, title="Alien: Romulus")
    assert before.accepted
    assert _decide(monkeypatch, boxes, BRACKETS, title="Alien: Romulus").reason == "no_title"
    # Beside a real title it is a leftover box like any other.
    both = [("ALIEN ROMULUS", 60, 500, 440, 620), ("[Ta]", 20, 40, 40, 50)]
    beside = _decide(monkeypatch, both, BRACKETS, title="Alien: Romulus")
    assert beside.accepted and [box.text for box in beside.residual_boxes] == ["[Ta]"]


def test_a_title_that_is_in_brackets_is_still_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = [("[REC]", 100, 300, 400, 420)]
    assert _decide(monkeypatch, rec, BRACKETS, title="[REC]").accepted
    assert _decide(monkeypatch, rec, BRACKETS, title="[REC] 2").accepted
    # Only a whole token: a bracket inside a misread title changes nothing.
    assert _decide(monkeypatch, [("[DUNE", 60, 500, 440, 620)], BRACKETS).accepted


def test_the_deciding_rules_under_textless(monkeypatch: pytest.MonkeyPatch) -> None:
    def textless(boxes: list[tuple], *on: str, **movie) -> OCRCandidateResult:
        return _decide(monkeypatch, boxes, *on, profile=_TEXTLESS, **movie)

    mark = [("A24", 220, 40, 280, 60)]
    assert textless(mark).accepted and textless(mark, MARKS).reason == "text_heavy"
    name = [("VILLENEUVE", 180, 100, 300, 115)]
    assert textless(name, director="Denis Villeneuve").accepted
    assert textless(name, DIRECTOR, director="Denis Villeneuve").reason == "text_heavy"
    assert textless(MADS_COLUMN, title="MadS").accepted
    assert textless(MADS_COLUMN, COLUMN, title="MadS").reason == "has_title"
    # Folding only ever looks for an acceptance, so it finds no title on a textless poster.
    full_width = [("ＡＢＩＧＡＩＬ", 200, 500, 300, 520)]
    assert textless(full_width, FOLD, title="Abigail").accepted


def test_the_reader_does_not_ask_the_deciding_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is read is the same whatever is switched on, so a run's record can be decided
    again with other switches."""
    for boxes in (
        [("A24", 220, 40, 280, 60)],
        [("RAY WINSTONE", 180, 100, 300, 115)],
        [("[Dune]", 100, 300, 400, 420)],
        [("ＤＵＮＥ", 60, 500, 440, 560)],
        [(letter, 230, 150 + 120 * at, 290, 230 + 120 * at) for at, letter in enumerate("DUNE")],
    ):
        readings = []
        for on in (True, False):
            _defaults(monkeypatch)
            for name in DECIDING_RULES:
                monkeypatch.setattr(ocr_filter.pipeline_settings, name, on)
            monkeypatch.setattr(ocr_filter, "_worker_ocr", _OnePass(boxes))
            path = tmp_path / "dune.png"
            Image.new("RGB", (500, 750), "black").save(path)
            context = ocr_filter.PosterTextFilter("Dune", num_workers=1).gate_context()
            readings.append(ocr_filter.read_poster(path, context).to_json())
        assert readings[0] == readings[1], boxes


def _bare(name: str, *, accepted: bool = False, reason: str | None = None) -> OCRCandidateResult:
    return OCRCandidateResult(
        image_path=Path(name),
        accepted=accepted,
        reason=reason,
        detected_text="",
        title_bbox=None,
        residual_boxes=[],
        diagnostics={"decision": {}},
    )


def test_the_no_text_fallback_looks_only_among_the_posters_it_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_ACCEPT_NO_TEXT", True)
    results = [
        _bare("titled.jpg", accepted=True),
        _bare("plain.jpg", reason="no_text"),
        _bare("outside.jpg", reason="no_text"),
    ]
    everywhere = ocr_filter.apply_no_text_fallback(list(results))
    assert [r.accepted for r in everywhere] == [True, False, False]
    among = ocr_filter.apply_no_text_fallback(list(results), among={Path("plain.jpg")})
    assert [r.accepted for r in among] == [True, True, False]


def test_a_bracket_token_is_no_piece_of_the_title_either(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("ALIEN", 100, 400, 400, 480), ("[Ali Nel]", 130, 485, 370, 555)]
    pieces = "OCR_TITLE_PIECE_RULE"

    def decided(*on: str) -> OCRCandidateResult:
        # _decide pins this rule off with the other old ones, so it is set for the call.
        defaults = _defaults

        def with_pieces(patch: pytest.MonkeyPatch) -> None:
            defaults(patch)
            patch.setattr(ocr_filter.pipeline_settings, pieces, True)

        with monkeypatch.context() as patch:
            patch.setattr(sys.modules[__name__], "_defaults", with_pieces)
            return _decide(patch, boxes, *on, title="Alien Romulus")

    taken = decided()
    assert taken.accepted and _boxes(taken)[1]["title_match_source"] == "title_piece"
    left = decided(BRACKETS)
    assert left.reason == "text_heavy" and not _boxes(left)[1]["is_title"]


ALL_RULES = (NEAR, DIRECTOR, MARKS, FORMATS, COLUMN, FOLD, BRACKETS)


def test_the_rules_decide_together(monkeypatch: pytest.MonkeyPatch) -> None:
    """MadS set down the poster in full-width letters with a made-up token beside it: the
    folded look, the column, and the bracket rule each have a part in accepting it, and each
    of the other rules rejects it for its own text. Without any one of them the answer is
    another."""
    assert set(ALL_RULES) == set(DECIDING_RULES)
    monkeypatch.setattr(ocr_filter.pipeline_settings, "GATE_STYLE_AFTER_TEXT", True)
    wide = {"M": "Ｍ", "A": "Ａ", "D": "Ｄ", "S": "Ｓ"}
    column = [(wide[letter], *place) for letter, *place in MADS_COLUMN]
    token = ("[mad]", 20, 20, 60, 35)
    movie = {"title": "MadS", "director": "David Moreau"}

    accepted = _decide(monkeypatch, [*column, token], *ALL_RULES, **movie)
    assert accepted.accepted
    assert accepted.diagnostics["fold_rescue"] == {"triggered": True, "accepted": True}
    sources = [box["title_match_source"] for box in _boxes(accepted)]
    assert sources == ["letter_column"] * 4 + [None]

    def without(rule: str, boxes: list[tuple]) -> OCRCandidateResult:
        return _decide(monkeypatch, boxes, *(r for r in ALL_RULES if r != rule), **movie)

    for rule in (COLUMN, FOLD):
        assert not without(rule, [*column, token]).accepted, rule
    # The made-up token was the title.
    assert _boxes(without(BRACKETS, [*column, token]))[-1]["is_title"]

    near_title = (225, 380, 295, 395)
    for text, place, confidence, rule in (
        ("STUDIOCANAL", near_title, 0.85, NEAR),
        ("DAVID MOREAU", (40, 40, 140, 55), 0.99, DIRECTOR),
        ("HBO MAX", (40, 40, 110, 55), 0.99, MARKS),
    ):
        boxes = [*column, token, (text, *place, confidence)]
        rejected = _decide(monkeypatch, boxes, *ALL_RULES, **movie)
        assert rejected.reason == "text_heavy", text
        assert rejected.diagnostics["fold_rescue"] == {"triggered": True, "accepted": False}
        assert without(rule, boxes).accepted, text
    ray = [*column, token, ("RAY WINSTONE", 40, 40, 160, 60)]
    assert _decide(monkeypatch, ray, *ALL_RULES, **movie).reason == "text_heavy"
    assert without(FORMATS, ray).reason == "format_blocklist"


# ── The movie's other titles (OCR_TITLE_ALIASES) ──────────────────────────


CONTACT = "2010 The Year We Make Contact"
YEAR_2010 = [("2010", 60, 400, 440, 540), ("THE YEAR WE MAKE CONTACT", 60, 560, 440, 600)]


def test_another_title_of_the_movie_admits_its_words(monkeypatch: pytest.MonkeyPatch) -> None:
    movie = {"title": "2010", "aliases": ("2010 Odyssey Two", CONTACT)}
    before = _decide(monkeypatch, YEAR_2010, **movie)
    assert before.reason == "text_heavy" and "title_alias" not in before.diagnostics
    found = _decide(monkeypatch, YEAR_2010, ALIASES, **movie)
    assert found.accepted and found.title_bbox == before.title_bbox
    assert found.diagnostics["title_alias"] == CONTACT
    title, subtitle = _boxes(found)
    assert title["is_title"] and title["semantic_span_text"] is None
    # The trace names the title that covers the box, as TMDB writes it.
    assert (subtitle["semantic_source"], subtitle["semantic_span_text"]) == ("title_alias", CONTACT)
    assert subtitle["is_allowed_extra"] and not subtitle["counts_toward_rejection"]


def test_an_accepted_poster_keeps_its_decision_and_its_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = {"title": "2010", "aliases": (CONTACT,)}
    plain = _decide(monkeypatch, YEAR_2010[:1], **movie)
    assert plain.accepted
    assert _decide(monkeypatch, YEAR_2010[:1], ALIASES, **movie) == plain


def test_a_rejection_no_other_title_lifts_is_the_one_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = {"title": "2010", "aliases": (CONTACT,)}
    credited = [*YEAR_2010, ("STARRING ROY SCHEIDER", 60, 40, 440, 80)]
    assert _decide(monkeypatch, credited, ALIASES, **movie) == _decide(
        monkeypatch, credited, **movie
    )


def test_the_library_title_must_still_be_on_the_poster(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nobody reads the stylised "F1", and "THE MOVIE" alone is no title of it."""
    movie = {"title": "F1", "aliases": ("F1 The Movie",)}
    alone = [("THE MOVIE", 60, 400, 440, 540)]
    missed = _decide(monkeypatch, alone, ALIASES, **movie)
    assert not missed.accepted and missed.title_bbox is None
    both = [("F1", 60, 200, 440, 380), *alone]
    assert _decide(monkeypatch, both, ALIASES, **movie).accepted


def test_the_library_title_is_needed_whatever_the_setting_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alone = [("THE MOVIE", 60, 400, 440, 540)]
    for required in (True, False):
        movie = {"title": "F1", "aliases": ("F1 The Movie",), "require_title": required}
        plain = _decide(monkeypatch, alone, **movie)
        assert _decide(monkeypatch, alone, ALIASES, **movie) == plain and not plain.accepted
        both = [("F1", 60, 200, 440, 380), *alone]
        assert _decide(monkeypatch, both, ALIASES, **movie).accepted


def test_words_of_two_titles_do_not_combine(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [*YEAR_2010, ("ODYSSEY TWO", 60, 620, 440, 660)]
    movie = {"title": "2010", "aliases": ("2010 Odyssey Two", CONTACT)}
    assert _decide(monkeypatch, boxes, ALIASES, **movie).reason == "text_heavy"


def test_another_title_is_refused_when_it_covers_a_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate's word match is loose: a title word inside a longer one is enough."""
    movie = {"title": "Dune", "aliases": ("Dune Cut Loose",)}
    for text, accepted in (("LOOSE", True), ("UNCUT", False), ("LOOSE UNCUT", False)):
        boxes = [DUNE_LINE, (text, 60, 300, 440, 380)]
        assert _decide(monkeypatch, boxes, extra_allowed=("Dune Cut Loose",)).accepted, text
        assert _decide(monkeypatch, boxes, ALIASES, **movie).accepted is accepted, text
    foxes = {"title": "Dune", "aliases": ("Dune Foxes of War",)}
    for text, accepted in (("FOXES OF WAR", True), ("FOX", False)):
        boxes = [DUNE_LINE, (text, 60, 300, 440, 380)]
        assert _decide(monkeypatch, boxes, MARKS, ALIASES, **foxes).accepted is accepted, text
    # The library title's own words are no marks.
    own = [("THE FINAL CUT", 60, 500, 440, 620), ("OF MEMORIES", 60, 300, 440, 380)]
    known = {"title": "The Final Cut", "aliases": ("The Final Cut of Memories",)}
    assert _decide(monkeypatch, own, ALIASES, **known).accepted


@pytest.mark.parametrize(
    ("title", "alias", "text", "accepted"),
    [
        ("2010", CONTACT, "THEATRICALCUT", False),
        ("2010", CONTACT, "THEATRICAL", False),
        ("2010", CONTACT, "THEYEARWE MAKECONTACT", True),
        ("2010", CONTACT, "CONTACTCUT", False),
        ("Dune", "Dune to the Max", "HBOMAX", False),
        ("Dune", "Dune to the Max", "IMAX3D", False),
        ("Dune", "Dune to the Max", "THEHBOMAX", False),
        ("Dune", "Dune to the Max", "TOTHEMAX", True),
        # The letters of a title's own words are no mark, alone or run together.
        ("Dune", "Dune Foxes of War", "FOXESOFWAR", True),
        ("Dune", "Dune Foxes of War", "FOXESOFWARR", True),
        ("Dune", "Dune Foxes of War", "FOXOFWAR", False),
        ("Dune", "Dune 3 Dreams", "3DREAMS", True),
        ("Dune", "Dune 3 Dreams", "DREAMS3D", False),
        ("The Final Cut", "The Final Cut of Memories", "THEFINALCUT", True),
        ("The Final Cut", "The Final Cut of Memories", "MEMORIESVERSION", False),
    ],
)
def test_a_mark_run_together_with_other_words_is_seen(
    title: str, alias: str, text: str, accepted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    boxes = [(title.upper(), 60, 500, 440, 620), (text, 60, 300, 440, 380)]
    # The loose word match covers each of them.
    assert _decide(monkeypatch, boxes, title=title, extra_allowed=(alias,)).accepted
    found = _decide(monkeypatch, boxes, ALIASES, title=title, aliases=(alias,))
    assert found.accepted is accepted


@pytest.mark.parametrize(
    "profile", [_TEXTLESS, _custom(), _custom(studio="optional", rating="optional")]
)
def test_the_other_profiles_know_no_other_titles(
    profile: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    movie = {"title": "2010", "aliases": (CONTACT,), "profile": profile}
    for boxes in (YEAR_2010, YEAR_2010[:1], []):
        assert _decide(monkeypatch, boxes, ALIASES, **movie) == _decide(monkeypatch, boxes, **movie)
    assert not _decide(monkeypatch, YEAR_2010, ALIASES, **movie).accepted


def test_the_movies_own_allowed_text_stands_beside_another_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner's text counts under every profile, also where a title may not: a studio."""
    boxes = [*YEAR_2010, ("PARAMOUNT", 60, 40, 440, 100)]
    movie = {"title": "2010", "aliases": (CONTACT,)}
    assert _decide(monkeypatch, boxes, ALIASES, **movie).reason == "text_heavy"
    own = _decide(monkeypatch, boxes, extra_allowed=("Paramount",), **movie)
    assert own.reason == "text_heavy"
    found = _decide(monkeypatch, boxes, ALIASES, extra_allowed=("Paramount",), **movie)
    assert found.accepted
    named = [box["semantic_span_text"] for box in _boxes(found)]
    assert named == [None, CONTACT, None]
    assert _boxes(found)[2]["is_allowed_extra"]


def test_another_title_works_with_folded_letters(monkeypatch: pytest.MonkeyPatch) -> None:
    wide = [("ＡＢＩＧＡＩＬ", 60, 500, 440, 560), ("ＡＢＤＵＣＴＩＮＧ", 60, 300, 440, 380)]
    movie = {"title": "Abigail", "aliases": ("Abducting Abigail",)}
    assert not _decide(monkeypatch, wide, FOLD, **movie).accepted
    found = _decide(monkeypatch, wide, FOLD, ALIASES, **movie)
    assert found.accepted and _boxes(found)[1]["semantic_span_text"] == "Abducting Abigail"
    marked = [wide[0], ("ＡＢＤＵＣＴＩＮＧ ＵＮＣＵＴ", 60, 300, 440, 380)]
    loose = {"title": "Abigail", "aliases": ("Abducting Abigail Cut",)}
    assert not _decide(monkeypatch, marked, FOLD, ALIASES, **loose).accepted


# ── A studio mark is never a piece of the title (OCR_STUDIO_MARK_NEVER_TITLE) ─


CIVIL_WAR = [("CIVIL", 104, 615, 258, 673), ("WAR", 258, 615, 396, 674)]
A24_BELOW = (223, 670, 276, 700)
SPIDER_VERSE = {"title": "Spider-Man: Across the Spider-Verse", "studios": ("Marvel Studios",)}
SPIDER_LINES = [
    ("ACROSS THE SPIDER-VERSE", 123, 676, 378, 706),
    ("SPIDER-MAN", 46, 562, 444, 692),
]
MARVEL_ABOVE = ("MARVEL", 233, 588, 266, 605, 0.95)
APARTMENT = {"title": "Apartment 7A", "studios": ("Paramount Pictures",)}
"""The places three real posters have their titles and marks in, rounded."""


@pytest.mark.parametrize(
    ("path", "title_boxes", "mark", "on", "movie"),
    [
        (
            "box",
            [("APARTMENT 7A", 60, 440, 440, 500)],
            ("Paramount+", 170, 600, 330, 630, 0.95),
            (),
            APARTMENT,
        ),
        (
            "line_window",
            CIVIL_WAR,
            ("A24", *A24_BELOW, 0.95),
            (MARKS,),
            {"title": "Civil War"},
        ),
        ("line_window", SPIDER_LINES, MARVEL_ABOVE, (), SPIDER_VERSE),
        (
            "letter_band",
            [("H I G H", 100, 500, 400, 540), ("L I F E", 100, 545, 400, 585)],
            ("A24", 225, 590, 275, 612, 0.95),
            (MARKS,),
            {"title": "High Life"},
        ),
    ],
    ids=["box", "line-window-a24", "line-window-marvel", "letter-band"],
)
def test_a_studio_mark_is_never_a_piece_of_the_title(
    path: str,
    title_boxes: list[tuple],
    mark: tuple,
    on: tuple[str, ...],
    movie: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [*title_boxes, mark]
    taken = _decide(monkeypatch, boxes, *on, **movie)
    assert taken.accepted and _boxes(taken)[-1]["title_match_source"] == path

    left = _decide(monkeypatch, boxes, *on, NEVER_TITLE, **movie)
    assert left.reason == "text_heavy"
    *title, region = _boxes(left)
    assert all(box["is_title"] for box in title)
    assert not region["is_title"] and region["category"] == "studio"
    assert region["counts_toward_rejection"]
    # The title's box is what it is on the same poster without the mark.
    assert left.title_bbox == _decide(monkeypatch, title_boxes, *on, **movie).title_bbox

    # A profile that allows the studio still accepts the poster, and shows the mark as one.
    allowed = _decide(
        monkeypatch, boxes, *on, NEVER_TITLE, profile=_custom(studio="optional"), **movie
    )
    assert allowed.accepted and allowed.title_bbox == left.title_bbox
    region = _boxes(allowed)[-1]
    assert region["category"] == "studio" and not region["counts_toward_rejection"]


def test_a_mark_the_title_has_stays_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("THE", 200, 470, 300, 495), ("MARVEL", 60, 500, 440, 620)]
    studios = ("Marvel Studios",)
    for movie in (
        {"title": "The Marvels", "studios": studios},
        # A word of another of the movie's titles is no mark either.
        {"title": "The Marvin", "studios": studios, "aliases": ("The Marvel Man",)},
    ):
        kept = _decide(monkeypatch, boxes, NEVER_TITLE, **movie)
        assert kept.accepted and all(box["is_title"] for box in _boxes(kept)), movie
        assert kept == _decide(monkeypatch, boxes, **movie)
    # Without that title it is the studio's.
    marked = _decide(monkeypatch, boxes, NEVER_TITLE, title="The Marvin", studios=studios)
    assert not marked.accepted and _boxes(marked)[1]["category"] == "studio"


def test_a_mark_read_less_surely_may_still_be_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    for confidence, is_title in ((0.79, True), (0.80, False)):
        boxes = [*CIVIL_WAR, ("A24", *A24_BELOW, confidence)]
        result = _decide(monkeypatch, boxes, MARKS, NEVER_TITLE, title="Civil War")
        assert result.accepted is is_title and _boxes(result)[-1]["is_title"] is is_title


def test_a_generic_word_of_a_company_is_no_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both boxes are near a title word; one of them names the company."""
    boxes = [("PICTURES", 60, 500, 440, 560), ("PARAMOUNT", 60, 570, 440, 620)]
    movie = {"title": "Pictured Apartment", "studios": ("Paramount Pictures",)}
    before = _decide(monkeypatch, boxes, **movie)
    assert before.accepted and [box["is_title"] for box in _boxes(before)] == [True, True]
    after = _decide(monkeypatch, boxes, NEVER_TITLE, **movie)
    assert not after.accepted and [box["is_title"] for box in _boxes(after)] == [True, False]


def test_a_mark_is_no_misread_piece_of_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("ALIEN", 100, 400, 400, 480), ("NELIAL", 130, 485, 370, 555)]
    movie = {"title": "Alien Romulus", "studios": ("Nelial Films",)}
    defaults = _defaults

    def with_pieces(patch: pytest.MonkeyPatch) -> None:
        defaults(patch)
        patch.setattr(ocr_filter.pipeline_settings, "OCR_TITLE_PIECE_RULE", True)

    # _decide sets every older rule to its default, and this one's is off.
    monkeypatch.setattr(sys.modules[__name__], "_defaults", with_pieces)
    taken = _decide(monkeypatch, boxes, **movie)
    assert taken.accepted and _boxes(taken)[1]["title_match_source"] == "title_piece"
    left = _decide(monkeypatch, boxes, NEVER_TITLE, **movie)
    assert left.reason == "text_heavy" and _boxes(left)[1]["category"] == "studio"


def test_the_marks_are_the_known_ones_and_the_movies_own_companies() -> None:
    def marks(title: str, *studios: str) -> frozenset[str]:
        movie = ocr_filter.PosterTextFilter(title, studios=list(studios), num_workers=1)
        return ocr_filter._studio_marks(movie.gate_context())

    known = ocr_filter.STUDIO_KEYWORDS | ocr_filter.SHORT_STUDIO_MARKS
    assert marks("Dune") == known
    # Four letters or more, and none of the words every company has.
    own = marks("Dune", "Rovio Animation", "Big Talk Productions", "Ley Film Group")
    assert own == known | {"rovio", "talk"}
    # The title's own words, a number's name among them, and what a longer word holds.
    assert marks("7 Days", "Seven Arts") == known | {"arts"}
    assert "fox" not in marks("Foxcatcher") and "fox" in marks("Dune")


def test_a_mark_like_a_title_word_counts_as_other_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """The word match is loose: "ROVIO" is near "movie". Out of the title, that does not
    excuse it."""
    lines = [("THE ANGRY BIRDS", 60, 500, 440, 560), ("MOVIE", 150, 570, 350, 620)]
    boxes = [*lines, ("ROVIO", 225, 650, 275, 662)]
    movie = {"title": "The Angry Birds Movie", "studios": ("Rovio Animation",)}
    assert _decide(monkeypatch, boxes, NEAR, **movie).accepted
    counted = _decide(monkeypatch, boxes, NEAR, NEVER_TITLE, **movie)
    assert counted.reason == "text_heavy"
    assert _boxes(counted)[-1]["significant_reason"] == "word_level"


def test_a_mark_is_no_piece_of_a_title_found_with_folded_letters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wide = [("ＣＩＶＩＬ", *CIVIL_WAR[0][1:]), ("ＷＡＲ", *CIVIL_WAR[1][1:])]
    boxes = [*wide, ("A24", *A24_BELOW, 0.95)]
    on = (FOLD, MARKS)
    assert _decide(monkeypatch, wide, *on, NEVER_TITLE, title="Civil War").accepted
    assert _decide(monkeypatch, boxes, *on, title="Civil War").accepted
    left = _decide(monkeypatch, boxes, *on, NEVER_TITLE, title="Civil War")
    assert left.reason == "text_heavy"


def test_another_title_does_not_cover_a_mark_of_the_movies_company(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = {"title": "Dune", "studios": ("Rovio Animation",), "aliases": ("Dune The Movie",)}
    for text, accepted in (("THE MOVIE", True), ("ROVIO", False)):
        boxes = [DUNE_LINE, (text, 60, 300, 440, 380)]
        assert _decide(monkeypatch, boxes, ALIASES, **movie).accepted, text
        found = _decide(monkeypatch, boxes, ALIASES, NEVER_TITLE, **movie)
        assert found.accepted is accepted, text


def test_the_reader_does_not_ask_whether_a_mark_may_be_the_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run's record is decided again with the switch on or off, so what is read, the later
    passes included, may not depend on it."""
    path = tmp_path / "poster.png"
    Image.new("RGB", (500, 750), "black").save(path)
    context = ocr_filter.PosterTextFilter("Apartment 7A", num_workers=1).gate_context()
    readings = []
    for on in (True, False):
        _defaults(monkeypatch)
        monkeypatch.setattr(ocr_filter.pipeline_settings, NEVER_TITLE, on)
        # The mark is all the reader finds, so the title recovery hangs on what it is.
        reader = _OnePass([("Paramount+", 170, 600, 330, 630)])
        monkeypatch.setattr(ocr_filter, "_worker_ocr", reader)
        readings.append(ocr_filter.read_poster(path, context))
    assert readings[0].to_json() == readings[1].to_json()
    decided = []
    for on in (True, False):
        monkeypatch.setattr(ocr_filter.pipeline_settings, NEVER_TITLE, on)
        decided.append(ocr_filter.decide_reading(path, readings[0], context, {}).title_bbox)
    assert decided[0] is None and decided[1] is not None


# ── A recovery step has not found the title on one or two characters ───────
# (OCR_RECOVERY_SHORT_PIECE_RULE). A 500 by 750 poster, with what each copy of it reads.

COPIES = {(1500, 1000): "title_recovery", (450, 300): "small_60", (300, 200): "small_40"}
SCALES = {"full": 1.0, "title_recovery": 2.0, "small_60": 0.6, "small_40": 0.4}
MIDDLE, ABOVE = (200, 500, 300, 560), (200, 300, 300, 360)


class _ByCopy:
    """Reads each copy of the poster as given for it, in the poster's own coordinates. The
    whole poster ("full") is what the first call sees."""

    def __init__(self, reads: dict[str, list[tuple]]):
        self.reads = reads
        self.calls = 0

    def predict(self, image: np.ndarray):
        self.calls += 1
        name = "full" if self.calls == 1 else COPIES.get(image.shape[:2], "strip")
        boxes = self.reads.get(name, [])
        if not boxes:
            return []
        scale = SCALES[name]
        return [
            {
                "rec_texts": [text for text, _place, _confidence in boxes],
                "rec_scores": [confidence for _text, _place, confidence in boxes],
                "rec_polys": [
                    np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float32) * scale
                    for _text, (x0, y0, x1, y1), _confidence in boxes
                ],
            }
        ]


def _read_copies(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    title: str,
    *,
    rule: bool = True,
    **reads: list[tuple],
) -> ocr_filter.TextReading:
    monkeypatch.setattr(ocr_filter.pipeline_settings, SHORT_PIECE, rule)
    monkeypatch.setattr(ocr_filter, "_worker_ocr", _ByCopy(reads))
    path = tmp_path / "poster.png"
    Image.new("RGB", (500, 750), "black").save(path)
    context = ocr_filter.PosterTextFilter(title, num_workers=1).gate_context()
    reading = ocr_filter.read_poster(path, context)
    assert isinstance(reading, ocr_filter.TextReading)
    assert reading.title_recovery_error is None and reading.small_copy_error is None
    return reading


def _kept(reading: ocr_filter.TextReading) -> list[tuple[str, str]]:
    """What the reading holds, sorted: each text with the pass that read it."""
    return sorted(
        (box.text, read_by) for box, read_by in zip(reading.boxes, reading.passes, strict=True)
    )


def test_a_short_piece_from_the_title_recovery_does_not_end_the_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Panic Room: "OM" at a low confidence was the title, and the smaller copy that reads
    all of it never ran."""
    copies = {
        "title_recovery": [("OM", MIDDLE, 0.74)],
        "small_60": [("PANIC", ABOVE, 0.99), ("ROOM", MIDDLE, 0.98)],
    }
    before = _read_copies(monkeypatch, tmp_path, "Panic Room", rule=False, **copies)
    assert _kept(before) == [("OM", "title_recovery")]
    assert before.title_recovery_recovered and not before.small_copy_triggered

    reading = _read_copies(monkeypatch, tmp_path, "Panic Room", **copies)
    assert reading.title_recovery_triggered and not reading.title_recovery_recovered
    assert reading.passes_run[-3:] == ["title_recovery", "small_60", "small_40"]
    assert reading.small_copy_recovered
    assert _kept(reading) == [("PANIC", "small_60"), ("ROOM", "small_60")]


def test_a_short_piece_read_surely_that_is_a_piece_of_the_title_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for confidence, kept in ((0.75, True), (0.74, False)):
        found = [("ME", MIDDLE, confidence)]
        reading = _read_copies(monkeypatch, tmp_path, "Good Time", title_recovery=found)
        assert reading.title_recovery_recovered is kept, confidence
        assert reading.small_copy_triggered is not kept
        assert _kept(reading) == ([("ME", "title_recovery")] if kept else [])
    # The bound is the full pass's own, not a number beside it.
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_CONFIDENCE_THRESHOLD", 0.60)
    for confidence, kept in ((0.60, True), (0.59, False)):
        found = [("ME", MIDDLE, confidence)]
        reading = _read_copies(monkeypatch, tmp_path, "Good Time", title_recovery=found)
        assert reading.title_recovery_recovered is kept, confidence


def test_a_short_read_that_only_resembles_the_title_is_not_it_however_sure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "KA" is close to "a", and to no piece of the title. In "DA中国" the two letters are one,
    but the box holds two more that are not."""
    title = "A Good Day to Die Hard"
    for text, kept in (("KA", False), ("KA中国", False), ("DA中国", False), ("DA", True)):
        found = [(text, MIDDLE, 0.99)]
        for copy in ("title_recovery", "small_60"):
            before = _read_copies(monkeypatch, tmp_path, title, rule=False, **{copy: found})
            assert _kept(before) == [(text, copy)]
            reading = _read_copies(monkeypatch, tmp_path, title, **{copy: found})
            assert _kept(reading) == ([(text, copy)] if kept else []), text


def test_a_smaller_copy_that_read_a_short_piece_keeps_nothing_unless_it_is_believable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever else the copy read goes with it, as when it finds no title at all."""
    title = "Kill Bill: Vol. 1"
    for confidence, kept in ((0.80, True), (0.56, False)):
        read = [("1", MIDDLE, confidence), ("TARANTINO", ABOVE, 0.90)]
        for copy in ("small_60", "small_40"):
            reading = _read_copies(monkeypatch, tmp_path, title, **{copy: read})
            assert reading.small_copy_triggered and reading.small_copy_recovered is kept
            assert reading.passes_run[-2:] == ["small_60", "small_40"]
            assert _kept(reading) == ([("1", copy), ("TARANTINO", copy)] if kept else [])


def test_what_was_read_before_a_dropped_smaller_copy_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = {"full": [("TARANTINO", ABOVE, 0.90)], "small_60": [("1", MIDDLE, 0.56)]}
    before = _read_copies(monkeypatch, tmp_path, "Kill Bill: Vol. 1", rule=False, **reads)
    assert _kept(before) == [("1", "small_60"), ("TARANTINO", "full")]
    reading = _read_copies(monkeypatch, tmp_path, "Kill Bill: Vol. 1", **reads)
    assert _kept(reading) == [("TARANTINO", "full")]


def test_the_characters_of_all_boxes_count_together_and_each_must_be_believable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cases = [
        ([("A", ABOVE, 0.60), ("D", MIDDLE, 0.60)], False),
        ([("A", ABOVE, 0.95), ("D", MIDDLE, 0.60)], False),
        ([("A", ABOVE, 0.60), ("D", MIDDLE, 0.95)], False),
        ([("A", ABOVE, 0.95), ("D", MIDDLE, 0.95)], True),
        # Three characters together are found as before, however unsure.
        ([("AD", ABOVE, 0.60), ("A", MIDDLE, 0.60)], True),
    ]
    for found, kept in cases:
        texts = sorted((text, "title_recovery") for text, _place, _confidence in found)
        before = _read_copies(monkeypatch, tmp_path, "Ad Astra", rule=False, title_recovery=found)
        assert _kept(before) == texts
        reading = _read_copies(monkeypatch, tmp_path, "Ad Astra", title_recovery=found)
        assert _kept(reading) == (texts if kept else []), found


def test_a_title_read_in_full_width_letters_is_not_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader's own answer for one Ad Astra poster: only its "D" is a plain letter."""
    for text, kept in (("ＡD ＡＳＴＲＡ", True), ("D", False)):
        found = [(text, MIDDLE, 0.67)]
        reading = _read_copies(monkeypatch, tmp_path, "Ad Astra", title_recovery=found)
        assert _kept(reading) == ([(text, "title_recovery")] if kept else []), text


def test_a_title_of_two_characters_is_found_by_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for text, kept in (("F1", True), ("F", False)):
        for copy in ("title_recovery", "small_60"):
            reading = _read_copies(monkeypatch, tmp_path, "F1", **{copy: [(text, MIDDLE, 0.57)]})
            assert _kept(reading) == ([(text, copy)] if kept else []), text


def test_a_short_piece_is_compared_with_the_title_as_it_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate knows Léon as "l on"; "LE" is a piece of the title all the same."""
    for text, kept in (("LE", True), ("LÉ", True), ("LA", False)):
        found = [(text, MIDDLE, 0.95)]
        reading = _read_copies(monkeypatch, tmp_path, "Léon", title_recovery=found)
        assert _kept(reading) == ([(text, "title_recovery")] if kept else []), text


def test_three_characters_and_the_whole_posters_own_reads_are_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a short piece of a recovery step is held to more."""
    same = [
        {"title_recovery": [("AST", MIDDLE, 0.51)]},
        {"small_60": [("AST", MIDDLE, 0.51), ("BRAD", ABOVE, 0.60)]},
        {"title_recovery": [("BRAD PITT", MIDDLE, 0.60)]},
        {"full": [("D", MIDDLE, 0.76)]},
        {},
    ]
    for reads in same:
        on, off = (
            _read_copies(monkeypatch, tmp_path, "Ad Astra", rule=rule, **reads).to_json()
            for rule in (True, False)
        )
        assert on == off, reads
    short = {"title_recovery": [("D", MIDDLE, 0.51)]}
    on, off = (
        _read_copies(monkeypatch, tmp_path, "Ad Astra", rule=rule, **short).to_json()
        for rule in (True, False)
    )
    assert on != off


# ── The search for season text split over several boxes ─────────────────────


@pytest.mark.parametrize("name", ["the-report-316778", "the-report-316779"])
def test_a_poster_covered_in_text_is_searched_for_season_text_quickly(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two posters of The Report as the newer recognition model reads them, with 178 and 166
    boxes, a few dozen of them holding a "the". Every set of two to five of those was tried,
    over a million, which took a minute and more; the answer is the same."""
    recorded = json.loads((READINGS / f"{name}.json").read_text())
    reading = ocr_filter.TextReading.from_json(recorded["reading"])
    span = ocr_filter._ordered_semantic_span
    asked = 0

    def counted(*args, **kwargs):
        nonlocal asked
        asked += 1
        assert asked <= 10_000, "the search tries sets of boxes that cannot be one phrase"
        return span(*args, **kwargs)

    monkeypatch.setattr(ocr_filter, "_ordered_semantic_span", counted)
    evidence = ocr_filter._season_semantic_evidence(
        reading.boxes,
        image_width=reading.image_width,
        image_height=reading.image_height,
        season_number=None,
        season_title=None,
    )
    assert asked > 1_000
    assert [
        [text, [list(point) for point in bbox], found.category, found.source, found.span_text]
        for (text, bbox), found in evidence.items()
    ] == recorded["evidence"]


def test_the_season_search_tries_every_set_that_is_one_phrase_in_the_same_order() -> None:
    """Against every combination of the boxes, on drawn layouts: words on a line, stacked, over
    one another, and at the same place."""
    draw = random.Random(20261228)
    size = {"image_width": 500, "image_height": 750}
    seen = {"paired_same_line": 0, "paired_stacked": 0}
    for _ in range(150):
        boxes = []
        for _ in range(draw.randint(2, 9)):
            text, height = draw.choice(["SEASON", "FIVE", "THE", "PART"]), draw.choice([12, 24, 40])
            left, top = draw.choice([60, 60, 120, 200, 300]), draw.choice([100, 130, 170, 600])
            right, bottom = left + 0.6 * height * len(text), top + height
            polygon = ((left, top), (right, top), (right, bottom), (left, bottom))
            boxes.append(ocr_filter._DetectedBox(text, 0.9, polygon, draw.random() > 0.05))
        tried = ocr_filter._season_span_candidates(boxes, **size)
        phrases = [
            (members, span)
            for width in range(2, 6)
            for members in combinations(boxes, width)
            if (span := ocr_filter._ordered_semantic_span(members, **size)) is not None
        ]
        found = [
            (members, span)
            for members in tried
            if (span := ocr_filter._ordered_semantic_span(members, **size)) is not None
        ]
        assert [[id(box) for box in members] for members, _ in found] == [
            [id(box) for box in members] for members, _ in phrases
        ]
        for _, (_, source) in found:
            seen[source] += 1
    assert min(seen.values()) > 100, seen


# ── Four rules for the newer recognition model, all off ─────────────────────


# A character or two is not the title (OCR_SHORT_FIND_RULE).

ZOOTOPIA = "Zootopia 2"
STRAY_TWO = ("2", 300, 300, 330, 350)


@pytest.mark.parametrize(
    ("title", "text", "stays"),
    [
        (ZOOTOPIA, "2", False),
        ("9", "9", True),
        ("F1", "F1", True),
        ("Up", "UP", True),
        ("Run", "RU", False),  # a piece of the title, but no find of three
        ("Run", "RUN", True),
        ("No Time to Die", "DIE", True),
        ("Civil War", "OWR", False),  # three characters that are no piece of it
        ("Memento", "EMENT", True),
        ("Civil War", "CIWIL", True),  # longer finds may still be near misses
    ],
)
def test_a_short_find_alone_must_be_the_title(
    title: str, text: str, stays: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    boxes = [(text, 230, 500, 270, 512)]
    before = _decide(monkeypatch, boxes, title=title)
    assert before.accepted and _boxes(before)[0]["title_match_source"] == "box"
    after = _decide(monkeypatch, boxes, SHORT_FIND, title=title)
    assert after.accepted is stays
    if stays:
        assert after.title_bbox == before.title_bbox
    else:
        assert after.reason == "no_title" and after.title_bbox is None


def test_letters_on_one_line_that_spell_the_title_are_no_short_find(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    letters = [("R", 60, 300, 160, 420), ("U", 200, 300, 300, 420), ("N", 340, 300, 440, 420)]
    found = _decide(monkeypatch, letters, SHORT_FIND, title="Run")
    assert found.accepted
    assert [box["title_match_source"] for box in _boxes(found)] == ["line_window"] * 3
    # Two of them are not enough: the line spells no three characters.
    assert not _decide(monkeypatch, letters[:2], SHORT_FIND, title="Run").title_bbox


def test_a_short_find_beside_the_title_stays_only_when_it_is_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dropped find is leftover text like any other, and counts when it is large."""
    title = "A Good Day to Die Hard"
    hard = ("DIE HARD", 60, 500, 440, 620)
    for text, stays in (("DA", True), ("GOO", True), ("KA", False), ("DYE", False)):
        boxes = [hard, (text, 100, 100, 250, 200)]
        before = _decide(monkeypatch, boxes, title=title)
        assert before.accepted and _boxes(before)[1]["is_title"], text
        after = _decide(monkeypatch, boxes, SHORT_FIND, title=title)
        assert _boxes(after)[0]["is_title"]
        assert _boxes(after)[1]["is_title"] is stays, text
        if stays:
            assert after.accepted
            continue
        assert after.reason == "text_heavy" and _boxes(after)[1]["counts_toward_rejection"]
        assert after.title_bbox == _decide(monkeypatch, [hard], title=title).title_bbox


def test_one_character_beside_the_title_is_no_part_of_it(monkeypatch: pytest.MonkeyPatch) -> None:
    title = "A Good Day to Die Hard"
    boxes = [("DIE HARD", 60, 500, 440, 620), ("A", 230, 100, 270, 150)]
    for on, stays in (((), True), ((SHORT_FIND,), False)):
        result = _decide(monkeypatch, boxes, *on, title=title)
        assert [box["is_title"] for box in _boxes(result)] == [True, stays]


def test_the_reader_goes_on_when_it_found_only_a_character_or_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the rule the title recovery runs for a poster whose own reads hold only a "2"."""
    copies = {
        "full": [("2", MIDDLE, 0.99)],
        "title_recovery": [("ZOOTOPIA", ABOVE, 0.60)],
    }
    monkeypatch.setattr(ocr_filter.pipeline_settings, SHORT_FIND, False)
    before = _read_copies(monkeypatch, tmp_path, ZOOTOPIA, **copies)
    assert not before.title_recovery_triggered and _kept(before) == [("2", "full")]
    monkeypatch.setattr(ocr_filter.pipeline_settings, SHORT_FIND, True)
    reading = _read_copies(monkeypatch, tmp_path, ZOOTOPIA, **copies)
    assert reading.title_recovery_recovered and not reading.small_copy_triggered
    assert _kept(reading) == [("2", "full"), ("ZOOTOPIA", "title_recovery")]


def test_a_recovery_step_that_found_only_a_character_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """However surely the "2" was read, and although it is a word of the title: the smaller
    copies then run, and what they read is held to the same."""
    stray = {"title_recovery": [("2", MIDDLE, 0.99)]}
    whole = {**stray, "small_60": [("ZOOTOPIA 2", ABOVE, 0.60)]}
    again = {**stray, "small_60": [("2", MIDDLE, 0.99), ("DISNEY", ABOVE, 0.99)]}
    for copies, kept in ((whole, [("ZOOTOPIA 2", "small_60")]), (again, [])):
        monkeypatch.setattr(ocr_filter.pipeline_settings, SHORT_FIND, False)
        before = _read_copies(monkeypatch, tmp_path, ZOOTOPIA, **copies)
        assert _kept(before) == [("2", "title_recovery")] and not before.small_copy_triggered
        monkeypatch.setattr(ocr_filter.pipeline_settings, SHORT_FIND, True)
        reading = _read_copies(monkeypatch, tmp_path, ZOOTOPIA, **copies)
        assert reading.title_recovery_triggered and not reading.title_recovery_recovered
        assert reading.small_copy_triggered and reading.small_copy_recovered is bool(kept)
        assert _kept(reading) == kept


def test_the_reader_asks_none_of_the_other_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each would change whether a title was found, and so which passes run."""
    path = tmp_path / "poster.png"
    Image.new("RGB", (500, 750), "black").save(path)
    for title, boxes in (("Possessor", [("POSS三22OR", 60, 500, 440, 620)]), ("Ash", ASH_READS)):
        context = ocr_filter.PosterTextFilter(title, num_workers=1).gate_context()
        readings = []
        for on in (True, False):
            _defaults(monkeypatch)
            for name in (GLYPH_ONCE, ODD_SPELLING, TITLE_SIZE):
                monkeypatch.setattr(ocr_filter.pipeline_settings, name, on)
            reader = _OnePass([box[:5] for box in boxes])
            monkeypatch.setattr(ocr_filter, "_worker_ocr", reader)
            readings.append(ocr_filter.read_poster(path, context).to_json())
        assert readings[0] == readings[1], title


# One glyph once (OCR_BAND_GLYPH_ONCE).

ASH_READS = [
    ("S", 217, 628, 276, 688, 0.999),
    ("V", 130, 632, 194, 688, 0.998),
    ("A S", 130, 625, 285, 690, 0.99),
]
"""A real poster: two letters of a spaced A S H, and the full pass's read of both."""


def test_reads_of_one_piece_of_lettering_are_no_row_of_letters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _decide(monkeypatch, ASH_READS, title="Ash")
    assert before.accepted
    assert {box["title_match_source"] for box in _boxes(before)} == {"letter_band"}
    after = _decide(monkeypatch, ASH_READS, GLYPH_ONCE, title="Ash")
    assert after.title_bbox is None and after.reason == "text_heavy"


def test_three_reads_of_one_mark_do_not_join_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """No Time to Die's one 007, read by three passes, beside its DIE."""
    reads = [
        ('"DIE', 276, 632, 392, 702, 0.94),
        ("007", 216, 704, 296, 736, 0.99),
        ("0075", 214, 702, 300, 738, 0.89),
        ("L00", 215, 703, 295, 737, 0.80),
    ]
    title = "No Time to Die"
    before = _decide(monkeypatch, reads, title=title)
    assert before.accepted and all(box["is_title"] for box in _boxes(before))
    after = _decide(monkeypatch, reads, GLYPH_ONCE, title=title)
    assert [box["is_title"] for box in _boxes(after)] == [True, False, False, False]
    assert after.reason == "text_heavy"


def test_letters_side_by_side_are_still_a_row_and_a_second_read_goes_with_its_letter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    letters = [
        ("L", 60, 300, 150, 420, 0.99),
        ("I", 200, 300, 230, 420, 0.95),
        ("N", 280, 300, 420, 420, 0.97),
    ]
    second = ("H", 198, 302, 232, 418, 0.80)
    title = "Alien"
    alone = _decide(monkeypatch, letters, GLYPH_ONCE, title=title)
    assert alone.accepted and alone.title_bbox is not None
    # The second read comes first in the list: the most confident read is the one kept.
    both = _decide(monkeypatch, [second, *letters], GLYPH_ONCE, title=title)
    assert both.accepted and all(box["is_title"] for box in _boxes(both))
    twin, _, kept, _ = _boxes(both)
    assert twin["title_match_source"] == kept["title_match_source"]
    assert (
        twin["title_group_text"] == kept["title_group_text"]
        and "H" not in kept["title_group_text"].split()
    )


def test_boxes_that_share_less_than_half_are_two_pieces_of_lettering() -> None:
    def box(text: str, x0: float, x1: float, confidence: float = 0.9) -> ocr_filter._DetectedBox:
        return ocr_filter._DetectedBox(text, confidence, ((x0, 0), (x1, 0), (x1, 10), (x0, 10)))

    wide, half, less = box("wide", 0, 100, 0.99), box("half", 90, 110), box("less", 91, 111)
    kept, twins = ocr_filter._reads_of_one_glyph([half, wide])
    assert kept == [wide] and twins == {id(half): wide}
    kept, twins = ocr_filter._reads_of_one_glyph([less, wide])
    assert kept == [less, wide] and not twins


# Odd spellings (OCR_ODD_SPELLING_RULE).


def test_the_title_with_stray_signs_is_the_title(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [("POSS三22OR", 157, 58, 487, 140)]
    assert _decide(monkeypatch, boxes, title="Possessor").reason == "text_heavy"
    found = _decide(monkeypatch, boxes, ODD_SPELLING, title="Possessor")
    assert found.accepted and found.title_bbox is not None
    region = _boxes(found)[0]
    assert region["title_match_source"] == "stray_signs" and region["is_title_fragment"]
    assert region["title_group_text"] == "POSS三22OR"
    # It is a find of one box, and long enough to be the title.
    assert _decide(monkeypatch, boxes, ODD_SPELLING, SHORT_FIND, title="Possessor").accepted
    # A studio mark is no more the title for its signs.
    marked = [("DUNE", 60, 300, 440, 420), ("PARAM0UNT+ SEARCH", 60, 500, 440, 560)]
    assert not _decide(monkeypatch, marked, ODD_SPELLING, NEVER_TITLE).accepted


@pytest.mark.parametrize(
    ("text", "title", "taken"),
    [
        ("POSS三22OR", "Possessor", True),
        ("P.O'S-S 三22 OR!", "Possessor", True),  # marks and white space stand for nothing
        ("ＰＯＳＳ三ＯＲ", "Possessor", False),  # one sign for three letters
        ("ＰＯＳＳ三三三ＯＲ", "Possessor", True),  # full-width letters are letters
        ("POSS三", "Possessor", False),  # four letters
        ("SSESS", "Possessor", False),  # letters only: the other matchers' business
        ("POSSE三三三三", "Possessor", False),  # five letters of nine
        ("POSS三222OR", "Possessor", False),  # a sign too many
        ("TRANS三", "Transubstantiation", False),  # not half as long as the word
        ("TRAN三UBST", "Transubstantiation", True),
        ("GET三UT", "Get Out", True),  # half as long as the whole title, which has no long word
    ],
)
def test_what_a_spelling_with_stray_signs_is(text: str, title: str, taken: bool) -> None:
    compact = title.lower().replace(" ", "")
    spelled = ocr_filter._spells_with_stray_signs(
        text, title_compact=compact, token_compacts=set(title.lower().split())
    )
    assert spelled is taken


NOSSIW = [("POSSIBLE", 62, 380, 459, 480), ("NOSSIW", 144, 258, 425, 360)]
"""MISSION upside down over IMPOSSIBLE, as the newer model reads one poster."""


def _set_aside(result: OCRCandidateResult) -> dict:
    assert result.diagnostics is not None
    return result.diagnostics["second_read_rule"]


def test_the_title_read_upside_down_is_set_aside(monkeypatch: pytest.MonkeyPatch) -> None:
    title = "Mission: Impossible"
    before = _decide(monkeypatch, NOSSIW, title=title)
    assert before.reason == "text_heavy" and _boxes(before)[1]["counts_toward_rejection"]
    assert _set_aside(before) == {"triggered": True, "second_reads": 0}

    after = _decide(monkeypatch, NOSSIW, ODD_SPELLING, title=title)
    assert after.accepted
    assert _set_aside(after) == {
        "triggered": True,
        "second_reads": 1,
        "turned_reads": 1,
        "title_size_misreads": 0,
    }
    region = _boxes(after)[1]
    assert region["is_second_read"] and not region["is_title"] and region["is_residual"]
    assert not region["counts_toward_rejection"]
    assert after.title_bbox == before.title_bbox
    assert [box.text for box in after.residual_boxes] == ["NOSSIW"]


def test_a_studios_name_is_no_title_upside_down(monkeypatch: pytest.MonkeyPatch) -> None:
    movie = {"title": "Mission: Impossible", "studios": ("Nossiw Films",)}
    for rule in (ODD_SPELLING, TITLE_SIZE):
        result = _decide(monkeypatch, NOSSIW, rule, **movie)
        assert _boxes(result)[1]["category"] == "studio"
        assert result.reason == "text_heavy" and _boxes(result)[1]["counts_toward_rejection"]


@pytest.mark.parametrize(
    ("text", "title", "turned"),
    [
        ("NOSSIW", "Mission", True),
        ("OTNWEW", "Memento", True),
        # Each of these answers to one of the three spellings only.
        ("WUWINIW", "Minimum", True),  # capitals: the W is an M, the N stays
        ("wnwiuiw", "Minimum", True),  # small letters: the u is an n too
        ("MUMINIM", "Minimum", True),  # backwards as it stands
        ("SIW", "Mission", False),  # three characters
        ("TARANTINO", "Mission", False),
        ("MISSOURI", "Memento", False),
    ],
)
def test_what_reads_as_the_title_upside_down(text: str, title: str, turned: bool) -> None:
    spelled = ocr_filter._spells_turned(text, title_text=title, title_tokens={title.lower()})
    assert spelled is turned


# Misreads at the title's size (OCR_TITLE_SIZE_MISREAD_RULE).

PROTOCOL = ("GHOST PROTOCOL", 60, 400, 440, 500)


@pytest.mark.parametrize(
    ("text", "height", "set_aside"),
    [
        ("M:1-4", 100, True),
        ("M:1-4", 80, True),
        ("M:1-4", 79, False),
        ("M:1-4", 50, False),
        ("HI", 100, True),
        ("1999 HI", 100, True),  # a number beside it is no word
        ("2049", 100, False),
        ("FROM", 100, False),
        ("HI FROM", 100, False),
    ],
)
def test_a_short_misread_as_tall_as_the_title_is_set_aside(
    text: str, height: int, set_aside: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    movie = {"title": "Mission: Impossible - Ghost Protocol"}
    boxes = [PROTOCOL, (text, 60, 100, 300, 100 + height)]
    before = _decide(monkeypatch, boxes, **movie)
    assert before.reason == "text_heavy" and _boxes(before)[1]["counts_toward_rejection"]
    after = _decide(monkeypatch, boxes, TITLE_SIZE, **movie)
    assert after.accepted is set_aside
    assert _set_aside(after) == {
        "triggered": True,
        "second_reads": int(set_aside),
        "turned_reads": 0,
        "title_size_misreads": int(set_aside),
    }
    assert _boxes(after)[1]["is_second_read"] is set_aside
    assert not _boxes(after)[1]["is_title"] and after.title_bbox == before.title_bbox


def test_the_title_size_is_the_middle_one_of_its_boxes(monkeypatch: pytest.MonkeyPatch) -> None:
    movie = {"title": "Mission: Impossible - Ghost Protocol"}
    lines = [
        ("MISSION", 60, 300, 440, 340),
        ("IMPOSSIBLE", 60, 360, 440, 420),
        ("GHOST PROTOCOL", 60, 450, 440, 600),
    ]
    for height, set_aside in ((48, True), (47, False)):
        misread = ("M:1-4", 60, 100, 300, 100 + height)
        result = _decide(monkeypatch, [*lines, misread], TITLE_SIZE, **movie)
        assert result.accepted is set_aside, height


def test_a_short_studio_mark_as_tall_as_the_title_still_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for text, category in (("A24", "studio"), ("A2X", None)):
        result = _decide(monkeypatch, [DUNE_LINE, (text, 60, 100, 300, 220)], TITLE_SIZE)
        assert (_boxes(result)[1]["category"] == "studio") is (category == "studio")
        assert result.accepted is (category is None), text


def test_the_two_rules_never_look_at_an_accepted_poster_or_without_second_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    small = [PROTOCOL, ("HI", 60, 100, 75, 110)]
    movie = {"title": "Mission: Impossible - Ghost Protocol"}
    before = _decide(monkeypatch, small, **movie)
    after = _decide(monkeypatch, small, ODD_SPELLING, TITLE_SIZE, **movie)
    assert before.accepted and after.accepted
    assert not _set_aside(after)["triggered"] and not _set_aside(after)["second_reads"]
    assert after.title_bbox == before.title_bbox and _boxes(after) == _boxes(before)

    # Both live in the second-read rule's step, and are off with it.
    large = [PROTOCOL, ("M:1-4", 60, 100, 300, 200)]
    result = _decide(monkeypatch, large, ODD_SPELLING, TITLE_SIZE, **movie)
    assert result.accepted
    monkeypatch.setattr(ocr_filter.pipeline_settings, "OCR_SECOND_READ_RULE", False)
    context = ocr_filter.PosterTextFilter(movie["title"], num_workers=1).gate_context()
    reading = ocr_filter.TextReading.from_json(result.reading)
    again = ocr_filter.decide_reading(Path("poster.png"), reading, context, None)
    assert again.reason == "text_heavy" and "second_read_rule" not in again.diagnostics


def test_the_four_rules_off_leave_the_trace_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _decide(monkeypatch, NOSSIW, SHORT_FIND, GLYPH_ONCE, title="Mission: Impossible")
    assert set(_set_aside(result)) == {"triggered", "second_reads"}
    for name in NEWER_MODEL_RULES:
        assert PipelineSettings.model_fields[name].default is False


# Big title lettering (OCR_BIG_TITLE_LETTERING_RULE).

BIG = (60, 100, 440, 220)
"""A box the size clause counts for its size, far from the title at the foot of the poster."""


def _foot(title: str) -> tuple:
    return (title, 60, 500, 440, 620)


@pytest.mark.parametrize(
    ("title", "found", "text", "confidence", "counts"),
    [
        ("Black Panther", "PANTHER", "PANTHER E", 0.84, False),
        ("Black Panther", "PANTHER", "BL", 1.00, False),  # a piece, however surely read
        ("Tucker and Dale vs. Evil", "TUCKER AND DALE", "ER", 0.95, False),
        ("Tucker and Dale vs. Evil", "TUCKER AND DALE", "V'ER", 0.95, True),
        ("Die Hard", "DIE HARD", "IER", 0.95, True),
        ("Deadpool", "DEADPOOL", "I'm Deadpool!", 0.99, True),
        ("Deadpool", "DEADPOOL", "I'm Deadpool!", 0.98, False),
        ("No Time to Die", "NO TIME TO DIE", "007", 0.95, True),
        ("Civil War", "CIVIL WAR", "A21", 0.95, True),
    ],
)
def test_the_titles_own_lettering_does_not_count_for_its_size(
    title: str,
    found: str,
    text: str,
    confidence: float,
    counts: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the short-find rule on, as the newer model is run: without it "IER" is the title."""
    boxes = [_foot(found), (text, *BIG, confidence)]
    before = _decide(monkeypatch, boxes, SHORT_FIND, title=title)
    assert before.reason == "text_heavy"
    assert _boxes(before)[1]["significant_reason"] == "big_area"
    after = _decide(monkeypatch, boxes, SHORT_FIND, BIG_LETTERING, title=title)
    region = _boxes(after)[1]
    if counts:
        assert after.reason == "text_heavy" and after.diagnostics == before.diagnostics
        return
    assert after.accepted
    # It stays a leftover box, and the title is what it was.
    assert not region["is_title"] and region["is_residual"]
    assert not region["is_significant"] and region["significant_reason"] is None
    assert not region["counts_toward_rejection"]
    assert after.title_bbox == before.title_bbox
    assert [box.text for box in after.residual_boxes] == [text]
    assert set(region) == set(_boxes(before)[1])


def test_one_box_that_is_not_the_titles_still_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    boxes = [
        _foot("TUCKER AND DALE"),
        ("ER", 60, 100, 440, 220, 0.95),
        ("V'ER", 60, 300, 440, 420, 0.95),
    ]
    title = "Tucker and Dale vs. Evil"
    result = _decide(monkeypatch, boxes, BIG_LETTERING, title=title)
    assert result.reason == "text_heavy"
    assert [box["counts_toward_rejection"] for box in _boxes(result)] == [False, False, True]


def test_a_box_excused_for_its_size_is_judged_by_its_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [_foot("BLACK PANTHER"), ("PANT HERE", *BIG, 0.90)]
    before = _decide(monkeypatch, boxes, title="Black Panther")
    assert _boxes(before)[1]["significant_reason"] == "big_area"
    after = _decide(monkeypatch, boxes, BIG_LETTERING, title="Black Panther")
    region = _boxes(after)[1]
    assert after.reason == "text_heavy" and region["counts_toward_rejection"]
    assert region["is_significant"] and region["significant_reason"] == "word_level"
    # And by the studio-mark test: "WB" is a piece of this title's letters and a mark.
    marked = [_foot("SNOW BEAR"), ("WB", *BIG, 0.95)]
    assert _decide(monkeypatch, marked, BIG_LETTERING, title="Snow Bear").accepted
    mark = _decide(monkeypatch, marked, BIG_LETTERING, MARKS, title="Snow Bear")
    assert mark.reason == "text_heavy" and _boxes(mark)[1]["significant_reason"] == "studio_mark"


@pytest.mark.parametrize(
    "profile",
    [
        _TEXTLESS,
        {"mode": "custom", "rules": {"title": "not_allowed", "studio": "optional"}},
    ],
    ids=["textless", "custom"],
)
def test_where_the_title_is_not_allowed_its_lettering_counts(
    profile: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    movie = {"title": "Black Panther", "profile": profile}
    for boxes in ([_foot("PANTHER"), ("PANTHER E", *BIG, 0.84)], [("PANTHER E", *BIG, 0.84)]):
        off = _decide(monkeypatch, boxes, **movie)
        on = _decide(monkeypatch, boxes, BIG_LETTERING, **movie)
        assert not on.accepted and on.diagnostics == off.diagnostics
        assert _boxes(on)[-1]["counts_toward_rejection"]
    # A custom profile that allows the title is one of those the rule is for.
    allowed = _decide(
        monkeypatch,
        [_foot("PANTHER"), ("PANTHER E", *BIG, 0.84)],
        BIG_LETTERING,
        title="Black Panther",
        profile=_custom(studio="optional"),
    )
    assert allowed.accepted


def test_the_look_with_folded_letters_compares_with_the_folded_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unfolded the title's letters are "amlie", which "ME" is no piece of."""
    boxes = [_foot("ＡＭÉＬＩＥ"), ("ME", *BIG, 0.95)]
    assert not _decide(monkeypatch, boxes, FOLD, title="Amélie").accepted
    assert not _decide(monkeypatch, boxes, BIG_LETTERING, title="Amélie").accepted
    assert _decide(monkeypatch, boxes, FOLD, BIG_LETTERING, title="Amélie").accepted


def test_a_poster_tried_with_another_title_compares_with_that_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boxes = [
        _foot("2010"),
        ("THE YEAR WE MAKE CONTACT", 60, 640, 440, 700),
        ("KEC", *BIG, 0.95),
    ]
    movie = {"title": "2010", "aliases": ("2010 the year we make contact",)}
    assert not _decide(monkeypatch, boxes, ALIASES, **movie).accepted
    assert not _decide(monkeypatch, boxes, BIG_LETTERING, **movie).accepted
    assert _decide(monkeypatch, boxes, ALIASES, BIG_LETTERING, **movie).accepted


def test_how_like_a_stretch_of_the_title_a_box_is() -> None:
    likeness = ocr_filter._title_likeness
    wake_up = "wakeupdeadmanaknivesoutmystery"
    assert likeness("deadman", wake_up) == 1.0
    assert likeness("hakehp", wake_up) >= 0.70
    assert likeness("", wake_up) == likeness("hakehp", "") == likeness("", "") == 0.0
    # One letter more or fewer than the box: "panthere" on "panther", "pnther" on "panther".
    assert likeness("panthere", "blackpanther") == pytest.approx(14 / 15)
    assert likeness("pnther", "blackpanther") == pytest.approx(12 / 13)
    # A title shorter than the box is compared whole.
    assert likeness("imdeadpool", "deadpool") == pytest.approx(16 / 18)


@pytest.mark.parametrize(
    ("text", "title", "confidence", "lettering"),
    [
        ("B", "blackpanther", 0.90, False),  # one character is no piece
        ("BL", "blackpanther", 1.00, True),
        ("PANTHER", "blackpanther", 1.00, True),
        ("EX_N", "exmachina", 0.90, False),  # three characters and no piece
        ("ABCXXX", "abcdefghij", 0.90, False),  # 0.60: half of six letters and a stretch of four
        ("ABCDEXXX", "abcdefghij", 0.90, False),  # 0.67
        ("ABCDEFXX", "abcdefghij", 0.90, True),  # 0.80
        ("ABCDXX", "abcdefghij", 0.90, True),  # 0.73
        ("PANTHERE", "blackpanther", 0.99, False),
        ("PANTHERE", "blackpanther", 0.989, True),
        ("PNTH", "blackpanther", 0.90, True),  # four characters are enough
        ("PTH", "blackpanther", 0.90, False),
    ],
)
def test_what_the_titles_lettering_is(
    text: str, title: str, confidence: float, lettering: bool
) -> None:
    box = ocr_filter._DetectedBox(text, confidence, ((0, 0), (9, 0), (9, 9), (0, 9)))
    assert ocr_filter._is_title_lettering(box, title) is lettering


def test_the_reader_never_asks_about_big_title_lettering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readings = []
    for on in (True, False):
        _defaults(monkeypatch)
        monkeypatch.setattr(ocr_filter.pipeline_settings, BIG_LETTERING, on)
        assert ocr_filter._reader_rules().title_letters == ""
        monkeypatch.setattr(
            ocr_filter, "_worker_ocr", _OnePass([DUNE_LINE, ("UN", 60, 100, 440, 220)])
        )
        path = tmp_path / "dune.png"
        Image.new("RGB", (500, 750), "black").save(path)
        context = ocr_filter.PosterTextFilter("Dune", num_workers=1).gate_context()
        readings.append(ocr_filter.read_poster(path, context).to_json())
    assert readings[0] == readings[1]
