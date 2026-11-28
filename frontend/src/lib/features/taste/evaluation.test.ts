import { describe, expect, it } from 'vitest';
import type { Evaluation, EvaluationResult, EvaluationTally, Residual } from '#lib/api/types.ts';
import {
	cardFigure,
	compareLine,
	duration,
	gateRows,
	headline,
	ordinal,
	outcomeLabel,
	outcomeLine,
	outcomeSegments,
	percentOf,
	progressLine,
	residualLines,
	stateLine,
	trendPoints
} from './evaluation';

function tally(values: Partial<EvaluationTally> = {}): EvaluationTally {
	return {
		evaluated: 0,
		ranked: 0,
		gated: 0,
		gated_by: {},
		not_offered: 0,
		failed: 0,
		exact: 0,
		same_design: 0,
		top3: 0,
		top5: 0,
		median_card: null,
		mean_reciprocal_card: null,
		...values
	};
}

function evaluation(values: Partial<Evaluation> = {}): Evaluation {
	const empty = tally();
	return {
		id: 3,
		job_id: 90,
		state: 'succeeded',
		profile_id: 2,
		profile_sha256: 'a'.repeat(64),
		residual_id: null,
		scorer: 'weighted',
		movies: 147,
		queued: 147,
		results: 147,
		not_run: 0,
		progress: {},
		created_at: '2026-11-24T12:00:00Z',
		finished_at: '2026-11-24T12:45:00Z',
		summary: { seed: empty, feedback: empty, all: empty },
		...values
	};
}

function result(values: Partial<EvaluationResult>): EvaluationResult {
	return {
		movie_id: 1,
		title: 'Heat',
		year: 1995,
		exemplar_id: 4,
		exemplar_source: 'seed',
		exemplar_image_url: null,
		run_id: 9,
		outcome: 'ranked',
		matched_by: 'cosine',
		match_file: 'm.jpg',
		match_cosine: 0.98,
		best_cosine: 0.98,
		best_file: 'm.jpg',
		unembedded: 0,
		rank: 4,
		ranked_count: 30,
		card: 4,
		cards: 16,
		pick_file: 'p.jpg',
		pick_is_match: false,
		same_design: false,
		stage: null,
		reason: null,
		match_image_url: null,
		pick_image_url: null,
		...values
	};
}

describe('the evaluation in words', () => {
	it('says the headline as a sentence', () => {
		expect(
			headline(
				tally({ evaluated: 147, same_design: 61, top3: 98, gated: 12, not_offered: 9, ranked: 126 })
			)
		).toBe(
			'On 147 posters you picked by hand, the blind top pick was your design 61 times (41%); ' +
				'your design was in the first three 98 times; 12 of your posters were removed by a ' +
				'gate; 9 are not among TMDB’s candidates.'
		);
		expect(headline(tally({ evaluated: 1, same_design: 1, top3: 1, gated: 1, failed: 2 }))).toBe(
			'On 1 poster you picked by hand, the blind top pick was your design 1 time (100%); your ' +
				'design was in the first three 1 time; 1 of your posters was removed by a gate; 0 are ' +
				'not among TMDB’s candidates; 2 runs failed.'
		);
		expect(headline(tally())).toBe('No poster you picked by hand was evaluated.');
	});

	it('compares, follows, and explains a stop', () => {
		const earlier = evaluation({
			summary: {
				seed: tally({ evaluated: 140, same_design: 50, top3: 90 }),
				feedback: tally(),
				all: tally()
			}
		});
		expect(compareLine(earlier)).toBe(
			'Evaluation 3: your design was the top pick 50 of 140 (36%), in the first three 90.'
		);
		expect(
			progressLine(
				evaluation({ state: 'running', results: 11, progress: { succeeded: 11, running: 1 } })
			)
		).toBe('11 of 147 movies done, 1 running; 11 with a result so far.');
		expect(stateLine(evaluation({ state: 'cancelled', not_run: 40 }))).toBe(
			'Cancelled: 40 movies not evaluated.'
		);
		expect(stateLine(evaluation())).toBeNull();
		expect(duration(147)).toBe('about 49 minutes');
		expect(duration(1)).toBe('about a minute');
	});

	it('says what happened to each poster', () => {
		expect(outcomeLine(result({}))).toBe('Your design was 4th of 16.');
		expect(outcomeLine(result({ card: 2, cards: 3 }))).toBe('Your design was 2nd of 3.');
		expect(outcomeLine(result({ pick_is_match: true, same_design: true }))).toBe(
			'Your poster was the blind pick.'
		);
		expect(outcomeLine(result({ same_design: true, card: 1 }))).toBe(
			'Your design was the blind pick (another variant).'
		);
		expect(outcomeLine(result({ outcome: 'gated', stage: 'ocr', reason: 'text_heavy' }))).toBe(
			'Removed by the text gate: text_heavy.'
		);
		expect(outcomeLine(result({ outcome: 'not_offered', best_cosine: 0.912 }))).toBe(
			'Not among TMDB’s candidates. The closest candidate’s likeness was 0.91.'
		);
		expect(outcomeLine(result({ outcome: 'failed', reason: 'TMDB: timed out' }))).toBe(
			'The run failed: TMDB: timed out.'
		);
		expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 101].map(ordinal)).toEqual([
			'1st',
			'2nd',
			'3rd',
			'4th',
			'11th',
			'12th',
			'13th',
			'21st',
			'22nd',
			'101st'
		]);
	});
});

function residual(values: Partial<Residual> = {}): Residual {
	return {
		subjects: 1,
		pairs: 1,
		min_subjects: 25,
		min_pairs: 200,
		trained: false,
		scorer: 'auto',
		in_use: false,
		why: 'the last training changed nothing (too little feedback yet)',
		active: null,
		last_training: {
			id: 1,
			at: '2026-11-24T12:00:00Z',
			outcome: 'no_change',
			reason: 'insufficient_evidence',
			subjects: 1,
			pairs: 1,
			profile_id: 2
		},
		missing: { subjects: 24, pairs: 199 },
		...values
	};
}

describe('the residual in words', () => {
	it('says what is missing when there is too little feedback', () => {
		const lines = residualLines(residual());
		expect(lines.state).toBe(
			'Runs rank with the weighted scorer: the last training changed nothing (too little feedback yet).'
		);
		expect(lines.details).toEqual([
			'Last training 1, from 1 movie and 1 pair.',
			'It needs feedback on 24 more movies and 199 more pairs (1 of 25 movies, 1 of 200 pairs).'
		]);
		expect(lines.features).toEqual([]);
		const never = residualLines(
			residual({ last_training: null, why: 'it has not been trained yet; a rebuild trains it' })
		);
		expect(never.state).toBe(
			'Runs rank with the weighted scorer: it has not been trained yet; a rebuild trains it.'
		);
		expect(never.details).toEqual([
			'It needs feedback on 24 more movies and 199 more pairs (1 of 25 movies, 1 of 200 pairs).'
		]);
	});

	it('says each fact once and never shows the engine’s reason', () => {
		const why =
			'the last training changed nothing (it did not beat the baseline on movies held back ' +
			'for checking)';
		const lines = residualLines(
			residual({
				why,
				missing: { subjects: 0, pairs: 0 },
				last_training: {
					id: 2,
					at: '2026-11-24T12:00:00Z',
					outcome: 'no_change',
					reason: 'no_held_out_improvement',
					subjects: 30,
					pairs: 840,
					profile_id: 2
				}
			})
		);
		const text = [lines.state, ...lines.details].join(' ');
		expect(text).not.toContain('_');
		expect(text.split('did not beat the baseline').length - 1).toBe(1);
		expect(text.split('changed nothing').length - 1).toBe(1);
		expect(lines.details).toEqual(['Last training 2, from 30 movies and 840 pairs.']);
	});

	it('says why runs do not use it when SCORER is weighted, once', () => {
		const lines = residualLines(
			residual({ scorer: 'weighted', why: 'SCORER is weighted, which turns it off' })
		);
		expect(lines.state).toBe(
			'Runs rank with the weighted scorer: SCORER is weighted, which turns it off.'
		);
		expect([lines.state, ...lines.details].join(' ').split('weighted, which').length - 1).toBe(1);
	});

	it('says what an active residual leans on and how much better it does', () => {
		const lines = residualLines(
			residual({
				in_use: true,
				why: 'it was trained for the active taste profile',
				trained: true,
				missing: { subjects: 0, pairs: 0 },
				active: {
					id: 4,
					trained_at: '2026-11-24T12:00:00Z',
					profile_id: 3,
					subjects: 30,
					pairs: 900,
					baseline_accuracy: 0.71,
					candidate_accuracy: 0.84,
					held_out_subjects: 6,
					held_out_pairs: 180,
					weights: { aesthetic: 0.2, title_colorfulness: 2.5, knn_sim: -0.4, lang_match: 0 }
				},
				last_training: {
					id: 4,
					at: '2026-11-24T12:00:00Z',
					outcome: 'activate',
					reason: null,
					subjects: 30,
					pairs: 900,
					profile_id: 3
				}
			})
		);
		expect(lines.state).toBe(
			'Runs rank with the residual: it was trained for the active taste profile.'
		);
		expect(lines.details).toEqual([
			'On 6 held-out movies, it agrees with your order 84% of the time, against 71% without it.',
			'Trained in training 4, from 30 movies and 900 pairs.'
		]);
		expect(lines.features.map((f) => f.name)).toEqual([
			'title_colorfulness',
			'knn_sim',
			'aesthetic'
		]);
	});
});

describe('the headline cards', () => {
	it('gives a percent, the counts, and the earlier figure when there is one', () => {
		expect(percentOf(77, 147)).toBe(52);
		expect(percentOf(1, 0)).toBeNull();
		expect(cardFigure(109, 147)).toEqual({ value: '74%', line: '109 of 147', trend: null });
		expect(cardFigure(77, 147, { count: 53, of: 147 })).toEqual({
			value: '52%',
			line: '77 of 147 · was 36%',
			trend: 'up'
		});
		expect(cardFigure(50, 147, { count: 53, of: 147 }).trend).toBe('down');
		expect(cardFigure(53, 147, { count: 53, of: 147 }).trend).toBe('same');
	});

	it('says how to measure it before any evaluation', () => {
		expect(cardFigure(0, 0)).toEqual({
			value: '–',
			line: 'Run a blind evaluation to measure this',
			trend: null
		});
	});
});

describe('where the posters landed', () => {
	const fifth = tally({
		evaluated: 147,
		ranked: 135,
		same_design: 77,
		top3: 109,
		top5: 121,
		gated: 11,
		not_offered: 1
	});

	it('splits every poster evaluated into the outcomes, in order', () => {
		const segments = outcomeSegments(fifth);
		expect(segments.map((s) => [s.label, s.count])).toEqual([
			['Top pick', 77],
			['Cards 2–3', 32],
			['Cards 4–5', 12],
			['Lower', 14],
			['Removed by a gate', 11],
			['Not on TMDB', 1]
		]);
		expect(segments.reduce((sum, s) => sum + s.share, 0)).toBeCloseTo(1);
		expect(outcomeLabel(segments)).toBe(
			'Top pick: 77, Cards 2–3: 32, Cards 4–5: 12, Lower: 14, Removed by a gate: 11, Not on TMDB: 1'
		);
	});

	it('keeps an empty outcome in the legend, and "Did not finish" only when a run failed', () => {
		const segments = outcomeSegments(
			tally({ evaluated: 3, ranked: 1, top3: 1, top5: 1, failed: 2 })
		);
		expect(segments.find((s) => s.key === 'top')).toMatchObject({ count: 0, share: 0 });
		expect(segments.at(-1)).toMatchObject({ label: 'Did not finish', count: 2 });
		expect(outcomeSegments(fifth).some((s) => s.key === 'failed')).toBe(false);
		expect(outcomeSegments(tally()).every((s) => s.share === 0)).toBe(true);
	});

	it('names why gates removed posters, most frequent first', () => {
		expect(
			gateRows({
				'gate: aesthetic_floor': 4,
				'ocr: text_heavy': 5,
				'ocr: no_text': 2,
				'resolution: too_small': 2
			})
		).toEqual([
			{ label: 'Too much other text', term: 'text_heavy', count: 5 },
			{ label: 'Below the look floor', term: 'aesthetic_floor', count: 4 },
			{ label: 'No text was read', term: 'no_text', count: 2 },
			{ label: 'resolution: too_small', term: null, count: 2 }
		]);
		expect(
			gateRows({ 'ocr: no_title': 1, 'final: format_blocklist': 1 }).map((r) => r.label)
		).toEqual(['A blocked format', 'The title was not read']);
	});

	it('draws the trend from evaluations that succeeded, oldest first', () => {
		const seed = (same_design: number, top3: number) =>
			tally({ evaluated: 147, same_design, top3 });
		const points = trendPoints([
			evaluation({ id: 5, summary: { seed: seed(77, 109), feedback: tally(), all: tally() } }),
			evaluation({ id: 6, state: 'cancelled' }),
			evaluation({ id: 4, summary: { seed: seed(53, 93), feedback: tally(), all: tally() } }),
			evaluation({ id: 7, state: 'running' }),
			evaluation({ id: 3 })
		]);
		expect(points).toEqual([
			{ id: 4, top: 36, top3: 63 },
			{ id: 5, top: 52, top3: 74 }
		]);
	});
});
