"""The estimate scores an evaluation's archived candidates again as the engine scores them,
and with the weights a run used it gives the evaluation's own figures."""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace

from marquee.artwork import runs
from marquee.db.models.evaluation import OUTCOME_GATED, OUTCOME_RANKED
from marquee.pipeline.scorer import WeightedScorer
from marquee.taste import estimate, evaluation

WEIGHTS = {
    "knn_sim": 0.2,
    "aesthetic": 0.1,
    "title_colorfulness": 0.04,
    "face_area": 0.19,
    "text_residual": 0.14,
    "provenance": 0.04,
    "sharpness": 0.06,
    "resolution": 0.0,
    "lang_match": 0.0,
    "dino_knn": 0.03,
    "taste_typicality": 0.18,
    "quality_artifacts": 0.1,
    "official_family": 0.18,
}
OPTIONAL = ("dino_knn", "taste_typicality", "quality_artifacts", "official_family")


def _features(rng: random.Random) -> dict[str, float]:
    found = {name: rng.random() for name in WEIGHTS}
    for name in OPTIONAL:
        if rng.random() < 0.3:
            del found[name]  # not computed for this candidate: not a zero
    return found


def _rank(candidates: list[dict], weights: dict[str, float]) -> list[dict]:
    """What the engine does: score, sort (stable), number the ranks, and number the stacks
    by their best member, as the archive records them."""
    scorer = WeightedScorer(SimpleNamespace(scorer_weights=weights))  # type: ignore[arg-type]
    for c in candidates:
        c["final_score"] = scorer.score(SimpleNamespace(normalized=c["normalized_features"]))[0]  # type: ignore[arg-type]
    ranked = sorted(candidates, key=lambda c: -c["final_score"])
    stack_rank: dict[int, int] = {}
    for rank, c in enumerate(ranked, 1):
        c["rank"] = rank
        if c["stack_id"] is not None:
            c["stack_rank"] = stack_rank.setdefault(c["stack_id"], len(stack_rank) + 1)
    return ranked


def _write_run(runs_dir: Path, folder: str, candidates: list[dict]) -> None:
    (runs_dir / folder).mkdir(parents=True)
    rows = [
        {
            "orig_filename": c["file"],
            "rank": c.get("rank"),
            "stack_id": c["stack_id"],
            "normalized_features": c["normalized_features"],
            "stage_reached": "ranked" if c.get("rank") else "gated",
        }
        for c in candidates
    ]
    (runs_dir / folder / runs.RUN_ARCHIVE).write_text(
        json.dumps({"diagnostic_ledger": {"version": 1, "candidates": rows}})
    )


def _made_up(tmp_path: Path, movies: int = 30, seed: int = 7) -> tuple[list[tuple], dict]:
    """Masked runs ranked with ``WEIGHTS`` and the result rows the evaluation records for
    them; returns the rows and the evaluation's own headline figures."""
    rng = random.Random(seed)
    rows: list[tuple] = []
    tally = evaluation.Tally()
    for index in range(movies):
        folder = f"{index + 1:08d}-movie-{index}"
        candidates = [
            {
                "file": f"m{index}-{n}.jpg",
                "stack_id": rng.choice([0, 1, 2, 3, None]),
                "normalized_features": _features(rng),
            }
            for n in range(rng.randint(2, 12))
        ]
        ranked = _rank(candidates, WEIGHTS)
        _write_run(tmp_path, folder, ranked)
        owner = rng.choice(ranked)
        found = evaluation.outcome_of(
            evaluation.Match(
                evaluation.Candidate(
                    owner["file"], None, rank=owner["rank"], stack_rank=owner.get("stack_rank")
                ),
                "file",
                None,
                None,
                None,
                0,
            ),
            [
                evaluation.Candidate(
                    c["file"],
                    None,
                    rank=c["rank"],
                    stack_rank=c.get("stack_rank"),
                    is_pick=c["rank"] == 1,
                )
                for c in ranked
            ],
        )
        tally.add(SimpleNamespace(**found.__dict__))  # type: ignore[arg-type]
        rows.append(("seed", OUTCOME_RANKED, owner["file"], folder))
    # Hand picks a gate removed count in the total and never in a figure; feedback
    # exemplars are not the headline.
    rows.append(("seed", OUTCOME_GATED, None, None))
    tally.add(SimpleNamespace(outcome=OUTCOME_GATED, stage="style", reason="x"))  # type: ignore[arg-type]
    rows.append(("feedback", OUTCOME_RANKED, "m0-0.jpg", f"{1:08d}-movie-0"))
    return rows, estimate.evaluation_figures({"seed": tally.to_dict()}).to_dict()


def test_with_the_weights_the_runs_used_it_gives_the_evaluations_own_figures(
    tmp_path: Path,
) -> None:
    rows, own = _made_up(tmp_path)
    loaded = estimate.load(1, rows, runs_dir=tmp_path)
    assert loaded.missing == 0
    assert loaded.total == 31
    assert estimate.figures(loaded, WEIGHTS).to_dict() == own


def test_other_weights_score_as_a_run_with_them_would(tmp_path: Path) -> None:
    rows, _ = _made_up(tmp_path, seed=11)
    other = {**WEIGHTS, "knn_sim": 0.0, "face_area": 0.4, "official_family": 0.01}
    # The same runs ranked with the other weights, and the evaluation's own count of them.
    expected = evaluation.Tally()
    for source, outcome, match_file, folder in rows:
        if source != "seed" or outcome != OUTCOME_RANKED:
            continue
        archive = json.loads((tmp_path / folder / runs.RUN_ARCHIVE).read_text())
        candidates = [
            {
                "file": r["orig_filename"],
                "stack_id": r["stack_id"],
                "normalized_features": r["normalized_features"],
            }
            for r in archive["diagnostic_ledger"]["candidates"]
        ]
        ranked = _rank(candidates, other)
        by_file = {c["file"]: c for c in ranked}
        owner = by_file[match_file]
        found = evaluation.outcome_of(
            evaluation.Match(
                evaluation.Candidate(
                    match_file, None, rank=owner["rank"], stack_rank=owner.get("stack_rank")
                ),
                "file",
                None,
                None,
                None,
                0,
            ),
            [
                evaluation.Candidate(
                    c["file"],
                    None,
                    rank=c["rank"],
                    stack_rank=c.get("stack_rank"),
                    is_pick=c["rank"] == 1,
                )
                for c in ranked
            ],
        )
        expected.add(SimpleNamespace(**found.__dict__))  # type: ignore[arg-type]
    loaded = estimate.load(1, rows, runs_dir=tmp_path)
    got = estimate.figures(loaded, other)
    summary = expected.to_dict()
    assert (got.top_pick, got.first_three, got.first_five) == (
        summary["same_design"],
        summary["top3"],
        summary["top5"],
    )


def test_a_missing_feature_is_left_out_not_counted_as_zero(tmp_path: Path) -> None:
    # Two posters of two designs. "a" has only taste match, at 0.6; "b" has taste match at
    # 0.5 and faces at 0.5. Left out, a scores 0.6 and b 0.5: "a" is the top pick. Counted
    # as zero, a would score 0.6 * 0.5 = 0.3 and lose.
    weights = {**dict.fromkeys(WEIGHTS, 0.0), "knn_sim": 0.2, "face_area": 0.2}
    ranked = _rank(
        [
            {"file": "a.jpg", "stack_id": 0, "normalized_features": {"knn_sim": 0.6}},
            {
                "file": "b.jpg",
                "stack_id": 1,
                "normalized_features": {"knn_sim": 0.5, "face_area": 0.5},
            },
        ],
        weights,
    )
    _write_run(tmp_path, "00000001-x", ranked)
    loaded = estimate.load(1, [("seed", OUTCOME_RANKED, "a.jpg", "00000001-x")], runs_dir=tmp_path)
    assert estimate.figures(loaded, weights).to_dict() == {
        "top_pick": 1,
        "first_three": 1,
        "first_five": 1,
        "total": 1,
    }


def test_a_missing_archive_or_poster_is_a_miss_and_counted(tmp_path: Path) -> None:
    rows, _ = _made_up(tmp_path, movies=3)
    seed_rows = [r for r in rows if r[0] == "seed" and r[1] == OUTCOME_RANKED]
    (tmp_path / seed_rows[0][3] / runs.RUN_ARCHIVE).unlink()
    gone = [("seed", OUTCOME_RANKED, "not-in-the-run.jpg", seed_rows[1][3])]
    loaded = estimate.load(1, [*rows, *gone], runs_dir=tmp_path)
    assert loaded.missing == 2
    assert loaded.total == 5
    assert len(loaded.movies) == 2
    assert estimate.figures(loaded, WEIGHTS).total == 5
