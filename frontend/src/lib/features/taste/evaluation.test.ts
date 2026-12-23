import { describe, expect, it } from 'vitest';
import type { Evaluation, EvaluationResult, EvaluationTally, Residual } from '#lib/api/types.ts';
import { formatWhen } from '#lib/format.ts';
import {
	changeSince,
	chosenLine,
	duration,
	gateLabel,
	evaluationConfirmation,
	gateRows,
	lastEvaluation,
	notCharted,
	outcomeBadge,
	outcomeLabel,
	outcomeSegments,
	percentOf,
	progressLine,
	residualAccuracy,
	residualBadge,
	residualFeatures,
	residualWhy,
	scorerName,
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

describe('the scorer', () => {
	it('is named with a capital first letter, whichever ranked the runs', () => {
		expect(scorerName(evaluation())).toBe('Weighted');
		expect(scorerName(evaluation({ scorer: 'residual' }))).toBe('Residual');
	});
});

describe('the evaluation in words', () => {
	it('follows a running evaluation and explains a stop', () => {
		expect(
			progressLine(
				evaluation({ state: 'running', results: 11, progress: { succeeded: 11, running: 1 } })
			)
		).toBe('Movies: 11 of 147 · Running: 1');
		expect(progressLine(evaluation({ state: 'running', progress: { succeeded: 3 } }))).toBe(
			'Movies: 3 of 147'
		);
		expect(stateLine(evaluation({ state: 'cancelled', not_run: 40 }))).toBe(
			'Canceled · Movies not evaluated: 40'
		);
		const failed = { seed: tally(), feedback: tally(), all: tally({ failed: 3 }) };
		expect(stateLine(evaluation({ state: 'failed', summary: failed }))).toBe(
			'Failed runs: 3 of 147'
		);
		expect(stateLine(evaluation())).toBeNull();
		expect(duration(147)).toBe('~49 min');
		expect(duration(225)).toBe('~1 h 15 min');
		expect(chosenLine({ evaluated: 1, same_design: 1 })).toBe(
			'From answers · Posters: 1 · Top pick match: 1'
		);
		expect(chosenLine({ evaluated: 3, same_design: 0 })).toBe(
			'From answers · Posters: 3 · Top pick match: 0'
		);
		expect(duration(1)).toBe('~1 min');
	});

	it('gives each poster one badge in its outcome’s colour', () => {
		expect(outcomeBadge(result({}))).toEqual({
			label: 'Design 4 of 16',
			token: '--land-top5',
			note: null,
			title: null
		});
		expect(outcomeBadge(result({ card: 2, cards: 3 }))).toMatchObject({
			label: 'Design 2 of 3',
			token: '--land-top3'
		});
		expect(outcomeBadge(result({ card: 9, cards: 30 })).token).toBe('--land-lower');
		expect(outcomeBadge(result({ pick_is_match: true, same_design: true }))).toMatchObject({
			label: 'Top pick',
			token: '--land-top'
		});
		expect(outcomeBadge(result({ same_design: true, card: 1 })).label).toBe(
			'Top pick · Other variant'
		);
		expect(outcomeBadge(result({ outcome: 'gated', stage: 'ocr', reason: 'text_heavy' }))).toEqual({
			label: 'Excess text',
			token: '--land-gated',
			note: null,
			title: 'Rejected at: Text'
		});
		expect(
			outcomeBadge(result({ outcome: 'gated', stage: 'resolution', reason: 'too_small' }))
		).toMatchObject({ label: 'too_small', title: 'Rejected at: Resolution' });
		expect(outcomeBadge(result({ outcome: 'gated', stage: null, reason: null }))).toMatchObject({
			label: 'Reason not recorded',
			title: null
		});
		expect(outcomeBadge(result({ outcome: 'not_offered', best_cosine: 0.912 }))).toEqual({
			label: 'Not offered',
			token: '--land-none',
			note: 'Closest similarity: 0.91',
			title: null
		});
		expect(outcomeBadge(result({ outcome: 'not_offered', best_cosine: null })).note).toBeNull();
		expect(outcomeBadge(result({ outcome: 'failed', reason: 'TMDB: timed out' }))).toEqual({
			label: 'Failed',
			token: '--land-failed',
			note: 'TMDB: timed out',
			title: null
		});
		expect(gateLabel('no_title')).toBe('No title found');
		expect(gateLabel('resolution_floor')).toBe('Too small');
		expect(gateLabel('off_style_floor')).toBe('Style mismatch');
		expect(gateLabel('fan_junk_combo')).toBe('Low aesthetic score');
		expect(gateLabel('download_error: timed out')).toBe('Processing failed');
		expect(gateLabel('ocr_rejected')).toBe('Text check');
		expect(gateLabel('missing_required')).toBe('Required text missing');
		expect(gateLabel('something_new')).toBe('something_new');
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
		why: 'Last training: No change (Too few answers)',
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

const ACTIVE: Partial<Residual> = {
	in_use: true,
	why: 'Trained for the taste profile in use',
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
};

describe('the residual', () => {
	it('is one badge: in use, not in use, or off', () => {
		expect(residualBadge(residual())).toEqual({ label: 'Not in use', tone: 'neutral' });
		expect(residualBadge(residual(ACTIVE))).toEqual({ label: 'In use', tone: 'good' });
		expect(residualBadge(residual({ scorer: 'weighted' }))).toEqual({
			label: 'Off',
			tone: 'neutral'
		});
	});

	it('gives the API’s reason as it is, and never the engine’s code', () => {
		expect(residualWhy(residual())).toBe('Last training: No change (Too few answers)');
		expect(residualWhy(residual({ scorer: 'weighted', why: 'Off in Settings, Engine' }))).toBe(
			'Off in Settings, Engine'
		);
		const text = residualWhy(
			residual({
				why: 'Last training: No change (No better than the ranking weights on held-out movies)'
			})
		)!;
		expect(text).not.toContain('_');
		expect(text.split('No change').length - 1).toBe(1);
	});

	it('leaves the reason out when the training in use is the last one', () => {
		expect(residualWhy(residual(ACTIVE))).toBeNull();
		const newer = residual({
			...ACTIVE,
			why: 'Last training: No change (No better than the one in use)',
			last_training: { ...ACTIVE.last_training!, id: 5, outcome: 'no_change' }
		});
		expect(residualWhy(newer)).toBe('Last training: No change (No better than the one in use)');
	});

	it('gives the held-out agreement without and with it, and what it leans on', () => {
		expect(residualAccuracy(residual(ACTIVE))).toEqual({ without: 71, with: 84, heldOut: 6 });
		expect(residualAccuracy(residual())).toBeNull();
		expect(residualFeatures(residual(ACTIVE))).toEqual([
			{ name: 'title_colorfulness', weight: 2.5 },
			{ name: 'knn_sim', weight: -0.4 },
			{ name: 'aesthetic', weight: 0.2 }
		]);
		expect(residualFeatures(residual())).toEqual([]);
	});
});

describe('the figures', () => {
	it('gives a percent, and the change since the previous evaluation in points', () => {
		expect(percentOf(77, 147)).toBe(52);
		expect(percentOf(1, 0)).toBeNull();
		expect(changeSince(52, 36, 4)).toEqual({ text: '+16 points since evaluation 4', tone: 'good' });
		expect(changeSince(33, 36, 4)).toEqual({ text: '−3 points since evaluation 4', tone: 'low' });
		expect(changeSince(37, 36, 4).text).toBe('+1 point since evaluation 4');
		expect(changeSince(36, 36, 4)).toEqual({
			text: 'No change since evaluation 4',
			tone: 'muted'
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
			['Designs 2–3', 32],
			['Designs 4–5', 12],
			['Designs 6+', 14],
			['Rejected', 11],
			['Not offered', 1]
		]);
		expect(segments.reduce((sum, s) => sum + s.share, 0)).toBeCloseTo(1);
		expect(outcomeLabel(segments)).toBe(
			'Top pick: 77, Designs 2–3: 32, Designs 4–5: 12, Designs 6+: 14, Rejected: 11, Not offered: 1'
		);
	});

	it('leaves an outcome that counts nothing out of the bar’s label', () => {
		const segments = outcomeSegments(
			tally({ evaluated: 3, ranked: 1, top3: 1, top5: 1, gated: 2 })
		);
		expect(outcomeLabel(segments)).toBe('Designs 2–3: 1, Rejected: 2');
	});

	it('keeps an empty outcome in the segments, and "Failed" only when a run failed', () => {
		const segments = outcomeSegments(
			tally({ evaluated: 3, ranked: 1, top3: 1, top5: 1, failed: 2 })
		);
		expect(segments.find((s) => s.key === 'top')).toMatchObject({ count: 0, share: 0 });
		expect(segments.at(-1)).toMatchObject({ label: 'Failed', count: 2 });
		expect(outcomeSegments(fifth).some((s) => s.key === 'failed')).toBe(false);
		expect(outcomeSegments(tally()).every((s) => s.share === 0)).toBe(true);
	});

	it('names why gates removed posters, most frequent first', () => {
		expect(
			gateRows({
				'gate: aesthetic_floor': 4,
				'ocr: text_heavy': 5,
				'ocr: no_text': 2,
				'resolution: too_small': 2,
				'?: ?': 1
			})
		).toEqual([
			{ label: 'Excess text', term: 'text_heavy', count: 5 },
			{ label: 'Low aesthetic score', term: 'aesthetic_floor', count: 4 },
			{ label: 'No text found', term: 'no_text', count: 2 },
			{ label: 'resolution: too_small', term: null, count: 2 },
			{ label: 'Reason not recorded', term: null, count: 1 }
		]);
		expect(
			gateRows({ 'ocr: no_title': 1, 'final: format_blocklist': 1 }).map((r) => r.label)
		).toEqual(['Format badge', 'No title found']);
	});

	it('adds up the reasons that read the same', () => {
		const rows = gateRows({
			'dedup: dedup_sha256': 2,
			'dedup: dedup_phash': 1,
			'ocr: ocr_error': 1,
			'ocr: ?': 1,
			'?: ?': 1
		});
		expect(rows).toEqual([
			{ label: 'Duplicate', term: 'dedup_sha256, dedup_phash', count: 3 },
			{ label: 'Reason not recorded', term: null, count: 2 },
			{ label: 'Processing failed', term: 'ocr_error', count: 1 }
		]);
		// One reason at two stages names its term once.
		expect(gateRows({ 'ocr: no_text': 1, 'final: no_text': 1 })).toEqual([
			{ label: 'No text found', term: 'no_text', count: 2 }
		]);
	});

	it('asks before an evaluation with its size, when that is known', () => {
		expect(evaluationConfirmation(147)).toMatch(
			/^Movies: 147 · Estimated time: [^.]+\. Candidates are downloaded again\. Posters, answers, and the taste profile are not changed\.$/
		);
		expect(evaluationConfirmation(0)).toMatch(/^Candidates are downloaded again\./);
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

	it('says when the latest one ended, or that there is none', () => {
		const ended = evaluation();
		expect(lastEvaluation(ended)).toBe(formatWhen(ended.finished_at));
		expect(lastEvaluation({ ...ended, finished_at: null })).toBe(formatWhen(ended.created_at));
		expect(formatWhen(ended.created_at)).not.toBe(formatWhen(ended.finished_at));
		expect(lastEvaluation(null)).toBe('None');
	});

	it('lists the evaluations the trend has no point for', () => {
		expect(
			notCharted([
				evaluation({ id: 6, state: 'failed' }),
				evaluation({ id: 3, state: 'cancelled' }),
				evaluation({ id: 7, state: 'running' }),
				evaluation({ id: 5 })
			])
		).toEqual([
			{ id: 3, text: 'Evaluation 3 (Canceled)' },
			{ id: 6, text: 'Evaluation 6 (Failed)' }
		]);
	});
});
