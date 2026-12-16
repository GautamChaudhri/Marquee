"""What other ranking weights would have done: the newest blind evaluation, scored again.

A blind evaluation's masked runs keep every ranked candidate's normalised features in their
archives. Scoring those again with other weights, exactly as the engine's
:class:`~marquee.pipeline.scorer.WeightedScorer` does (its own code, renormalised over the
features a candidate has), and placing the owner's poster on the cards again, shows what
the weights would change, with no GPU and nothing written.

**What it counts**, as :mod:`marquee.taste.evaluation` does for the headline hand picks
(seed exemplars): the top pick is the owner's design (``same_design``); the design is among
the first three cards, or the first five. A card is a design stack, placed by its best
poster's score. A hand pick the evaluation ranked whose archive is gone, or whose poster is
not among the archive's ranked candidates, counts as a miss, and is counted in ``missing``.

**What it cannot see**: it moves only the posters the evaluation ranked. Gates, grouping,
and the text reader need a blind evaluation. Taste match is undervalued, because a blind run
leaves the movie's own exemplar out of the profile, and that exemplar is what taste match
carries for a movie the owner has answered.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import runs
from marquee.db.models import EvaluationResult, PosterRun
from marquee.db.models.evaluation import OUTCOME_RANKED
from marquee.pipeline.scorer import WeightedScorer
from marquee.taste import evaluation

logger = logging.getLogger(__name__)

HEADLINE = "seed"
"""The exemplar source the headline counts: the posters the owner picked by hand."""


class EstimateError(Exception):
    """No evaluation can be scored again; the message says why."""


@dataclass(frozen=True)
class Ranked:
    """One ranked candidate of a masked run, as its archive recorded it."""

    file: str
    rank: int
    stack: int | None
    normalized: dict[str, float]


@dataclass(frozen=True)
class Movie:
    """One hand pick the evaluation ranked: its run's ranked candidates and its poster."""

    match_file: str
    ranked: tuple[Ranked, ...]


@dataclass(frozen=True)
class Loaded:
    """An evaluation's hand picks, ready to score again."""

    evaluation_id: int
    total: int
    """Hand picks evaluated: the figures' denominator, as the Taste page shows it."""
    movies: tuple[Movie, ...]
    missing: int
    """Ranked hand picks with no archive, or whose poster is not in it: always a miss."""


@dataclass(frozen=True)
class Figures:
    top_pick: int
    first_three: int
    first_five: int
    total: int

    def to_dict(self) -> dict[str, int]:
        return {
            "top_pick": self.top_pick,
            "first_three": self.first_three,
            "first_five": self.first_five,
            "total": self.total,
        }


def read_archive(path: Path) -> list[Ranked] | None:
    """The ranked candidates of a run's archive, or ``None`` when it cannot be read."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload["diagnostic_ledger"]["candidates"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    found: list[Ranked] = []
    for row in rows:
        rank = row.get("rank")
        normalized = row.get("normalized_features")
        if not isinstance(rank, int) or not isinstance(normalized, dict):
            continue
        stack = row.get("stack_id")
        found.append(
            Ranked(
                file=str(row.get("orig_filename")),
                rank=rank,
                stack=stack if isinstance(stack, int) else None,
                normalized={k: float(v) for k, v in normalized.items()},
            )
        )
    return found


def load(
    evaluation_id: int,
    rows: Iterable[tuple[str | None, str, str | None, str | None]],
    *,
    runs_dir: Path | None = None,
) -> Loaded:
    """``rows`` are an evaluation's results as ``(exemplar_source, outcome, match_file,
    run_folder)``; only the headline hand picks are kept. Reads archives: call it off the
    event loop."""
    total = missing = 0
    movies: list[Movie] = []
    for source, outcome, match_file, folder in rows:
        if source != HEADLINE:
            continue
        total += 1
        if outcome != OUTCOME_RANKED:
            continue
        ranked = None
        if folder and match_file:
            try:
                ranked = read_archive(runs.run_dir(folder, runs_dir) / runs.RUN_ARCHIVE)
            except runs.RunRecordError:
                ranked = None
        if not ranked or match_file not in {c.file for c in ranked}:
            missing += 1
            continue
        movies.append(Movie(match_file=match_file, ranked=tuple(ranked)))
    return Loaded(evaluation_id, total, tuple(movies), missing)


def _scorer(weights: Mapping[str, float]) -> WeightedScorer:
    return WeightedScorer(SimpleNamespace(scorer_weights=dict(weights)))  # type: ignore[arg-type]


def figures(loaded: Loaded, weights: Mapping[str, float]) -> Figures:
    """The three headline figures had the evaluation's runs ranked with ``weights`` (every
    scorer weight, by feature name)."""
    scorer = _scorer(weights)
    top = three = five = 0
    for movie in loaded.movies:
        scored = sorted(
            ((scorer.score(SimpleNamespace(normalized=c.normalized))[0], c) for c in movie.ranked),  # type: ignore[arg-type]
            # Ties keep the order the run ranked them in, as the engine's stable sort did.
            key=lambda item: (-item[0], item[1].rank),
        )
        cards: list[list[Ranked]] = []
        by_stack: dict[int, list[Ranked]] = {}
        for _, candidate in scored:
            if candidate.stack is None:
                cards.append([candidate])
                continue
            card = by_stack.get(candidate.stack)
            if card is None:
                card = by_stack[candidate.stack] = []
                cards.append(card)
            card.append(candidate)
        card_of = {c.file: index for index, card in enumerate(cards, 1) for c in card}
        place = card_of[movie.match_file]
        top += card_of[scored[0][1].file] == place
        three += place <= 3
        five += place <= 5
    return Figures(top, three, five, loaded.total)


# ── The API's cache ───────────────────────────────────────────────────────

_cache: dict[int, Loaded] = {}
_lock = asyncio.Lock()


async def newest(session: AsyncSession) -> Loaded:
    """The newest succeeded evaluation, loaded once per process (an evaluation's archives
    do not change once it has succeeded). Raises :class:`EstimateError` when there is none
    to use."""
    row = await evaluation.latest_succeeded(session)
    if row is None:
        raise EstimateError("No blind evaluation has finished yet")
    async with _lock:
        found = _cache.get(row.id)
        if found is None:
            results = (
                await session.execute(
                    select(
                        EvaluationResult.exemplar_source,
                        EvaluationResult.outcome,
                        EvaluationResult.match_file,
                        PosterRun.run_folder,
                    )
                    .outerjoin(PosterRun, PosterRun.id == EvaluationResult.run_id)
                    .where(EvaluationResult.evaluation_id == row.id)
                )
            ).all()
            found = await asyncio.to_thread(load, row.id, [tuple(r) for r in results])
            _cache.clear()
            _cache[row.id] = found
            logger.info(
                "ESTIMATE | evaluation %d loaded: %d hand picks, %d ranked, %d missing",
                row.id,
                found.total,
                len(found.movies),
                found.missing,
            )
    if not found.movies:
        raise EstimateError(
            f"Blind evaluation {row.id} has no ranked hand pick whose run is still kept"
        )
    return found


def evaluation_figures(summary: Mapping[str, Any]) -> Figures:
    """An evaluation's own headline figures, from :func:`evaluation.summarize`."""
    seed = summary[HEADLINE]
    return Figures(seed["same_design"], seed["top3"], seed["top5"], seed["evaluated"])
