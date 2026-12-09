import { describe, expect, it } from 'vitest';
import type { TasteStatus } from '#lib/api/types.ts';
import type { Residual } from '#lib/api/types.ts';
import {
	agreementLines,
	agreementRows,
	answerAction,
	answerChange,
	exemplarCounts,
	exemplarEnding,
	exemplarMarker,
	exemplarSentence,
	exemplarSource,
	learningFigure,
	removeConfirmation,
	removedLines
} from './taste';

const tally = (reviewed: number, agreed: number, top3: number, percent: number | null = null) => ({
	reviewed,
	agreed,
	top3,
	percent
});

function agreement(blind = tally(0, 0, 0), notBlind = tally(0, 0, 0), unknown = tally(0, 0, 0)) {
	return {
		blind,
		by_profile: {},
		by_month: {},
		not_blind: notBlind,
		unknown
	} as TasteStatus['agreement'];
}

describe('agreement', () => {
	it('says when there is no blind review', () => {
		expect(agreementLines(agreement()).blind).toEqual([
			'No blind review yet.',
			'Not enough reviews yet for a percentage (0 of 10).'
		]);
	});

	it('gives counts, and a percentage only when the API gives one', () => {
		expect(agreementLines(agreement(tally(4, 1, 3))).blind).toEqual([
			'You kept the top pick in 1 of 4 blind reviews.',
			'Your choice was in the top 3 in 3 of 4.',
			'Not enough reviews yet for a percentage (4 of 10).'
		]);
		expect(agreementLines(agreement(tally(12, 9, 11, 75))).blind).toEqual([
			'You kept the top pick in 9 of 12 blind reviews (75%).',
			'Your choice was in the top 3 in 11 of 12.'
		]);
	});

	it('keeps reviews that were not blind apart, never in the percentage', () => {
		const lines = agreementLines(agreement(tally(1, 1, 1), tally(3, 3, 3), tally(1, 0, 0)));
		expect(lines.blind[0]).toBe('You kept the top pick in 1 of 1 blind review.');
		expect(lines.apart).toEqual([
			'3 reviews (top pick kept in 3) of runs that were not blind, counted apart and never in the percentage.',
			'1 review (top pick kept in 0) of runs whose profile is not registered, counted apart.'
		]);
	});
});

describe('the residual and exemplars', () => {
	// The residual's lines moved to evaluation.ts (residualLines), with its state and why.

	it('counts exemplars by state and polarity', () => {
		expect(
			exemplarCounts({ superseded: { positive: 1 }, active: { positive: 148, negative: 2 } })
		).toBe('Active: 148 liked, 2 disliked · Superseded: 1 liked, 0 disliked');
		expect(exemplarCounts({})).toBe('No exemplars yet.');
		expect(exemplarCounts({ removed: { positive: 1 }, active: { positive: 2 } })).toBe(
			'Active: 2 liked, 0 disliked · Removed: 1 liked, 0 disliked'
		);
	});

	it('says where an exemplar came from and what ended it', () => {
		expect(exemplarSource({ source: 'seed', event_id: null })).toBe('From your library');
		expect(exemplarSource({ source: 'feedback', event_id: 4 })).toBe('From answer 4');
		expect(exemplarEnding({ state: 'active', ended_by_event_id: null })).toBeNull();
		expect(exemplarEnding({ state: 'superseded', ended_by_event_id: 7 })).toBe(
			'Replaced by answer 7'
		);
		expect(exemplarEnding({ state: 'revoked', ended_by_event_id: null })).toBe(
			'Revoked (before that was recorded)'
		);
		expect(exemplarEnding({ state: 'removed', ended_by_event_id: 9 })).toBe('Removed by you');
	});
});

describe('a poster on the page', () => {
	it('is marked only where it is not the common case', () => {
		expect(exemplarMarker({ polarity: 'positive', source: 'seed' })).toBeNull();
		expect(exemplarMarker({ polarity: 'positive', source: 'feedback' })).toBe('Answer');
		expect(exemplarMarker({ polarity: 'negative', source: 'feedback' })).toBe('Disliked');
	});

	it('says where it came from and whether it is still used', () => {
		expect(
			exemplarSentence({
				polarity: 'positive',
				source: 'seed',
				event_id: null,
				state: 'active',
				ended_by_event_id: null
			})
		).toBe('Liked. From your library. Still used.');
		expect(
			exemplarSentence({
				polarity: 'negative',
				source: 'feedback',
				event_id: 3,
				state: 'revoked',
				ended_by_event_id: 4
			})
		).toBe('Disliked. From answer 3. Revoked by answer 4.');
		expect(
			exemplarSentence({
				polarity: 'positive',
				source: 'seed',
				event_id: null,
				state: 'removed',
				ended_by_event_id: 6
			})
		).toBe('Liked. From your library. Removed by you.');
	});
});

describe('what an answer did and changed', () => {
	const ex = (values: {
		polarity?: 'positive' | 'negative';
		source?: 'seed' | 'feedback';
		event_id?: number | null;
		ended_by_event_id?: number | null;
		state?: 'active' | 'superseded' | 'revoked' | 'removed';
	}) => ({
		polarity: 'positive' as const,
		source: 'feedback' as const,
		event_id: null,
		ended_by_event_id: null,
		state: 'active' as const,
		...values
	});

	it('says what was done in plain words', () => {
		const item = { context: {}, revokes_event_id: null };
		expect(answerAction({ ...item, action: 'approval' })).toBe('Kept the top pick');
		expect(answerAction({ ...item, action: 'override' })).toBe('Chose another poster');
		expect(answerAction({ ...item, action: 'rank', context: { order: ['a', 'b', 'c'] } })).toBe(
			'Ranked 3 designs'
		);
		expect(answerAction({ ...item, action: 'reject' })).toBe('Refused every design');
		expect(answerAction({ ...item, action: 'revoke', revokes_event_id: 2 })).toBe('Undid answer 2');
		expect(
			answerAction({ ...item, action: 'remove', title: 'Alpha', context: { polarity: 'positive' } })
		).toBe('Stopped learning from Alpha’s poster');
		expect(
			answerAction({ ...item, action: 'remove', title: 'Alpha', context: { polarity: 'negative' } })
		).toBe('Stopped learning from Alpha’s disliked poster');
		expect(answerAction({ ...item, action: 'remove' })).toBe('Stopped learning from a poster');
	});

	it('reads what changed from the movie’s exemplars', () => {
		const answer = { id: 2, action: 'override' as const };
		expect(
			answerChange(answer, [
				ex({ event_id: 2 }),
				ex({ source: 'seed', state: 'superseded', ended_by_event_id: 2 })
			])
		).toBe('replaced your library poster in the profile');
		expect(
			answerChange(answer, [
				ex({ event_id: 2 }),
				ex({ event_id: 1, state: 'superseded', ended_by_event_id: 2 })
			])
		).toBe('replaced your earlier choice in the profile');
		expect(answerChange(answer, [ex({ event_id: 2 })])).toBe('now learns from this poster');
		expect(
			answerChange({ id: 5, action: 'rank' }, [
				ex({ event_id: 5 }),
				ex({ event_id: 5, polarity: 'negative' }),
				ex({ event_id: 5, polarity: 'negative' })
			])
		).toBe('now learns from this poster and learns to avoid 2 posters');
		expect(answerChange({ id: 3, action: 'approval' }, [ex({ source: 'seed' })])).toBe(
			'nothing changed in the profile'
		);
	});

	it('says what an undo stopped', () => {
		expect(
			answerChange({ id: 4, action: 'revoke' }, [
				ex({ event_id: 2, state: 'revoked', ended_by_event_id: 4 })
			])
		).toBe('stopped learning from 1 poster');
		expect(answerChange({ id: 4, action: 'revoke' }, [])).toBe('nothing changed in the profile');
		expect(answerChange({ id: 8, action: 'revoke', context: { reactivated: [3] } }, [ex({})])).toBe(
			'learns from 1 poster again'
		);
	});

	it('says what a removal changed', () => {
		const removed = ex({ source: 'seed', state: 'removed', ended_by_event_id: 7 });
		expect(answerChange({ id: 7, action: 'remove' }, [removed])).toBe('no longer in the profile');
		// Undone: the poster is back, and the struck-through row still says what it did.
		expect(answerChange({ id: 7, action: 'remove' }, [ex({ source: 'seed' })])).toBe(
			'no longer in the profile'
		);
	});
});

describe('stop learning from this', () => {
	it('asks first in plain words', () => {
		expect(removeConfirmation('Heat', true)).toBe(
			'Marquee stops learning from this poster of Heat. The poster in the movie’s folder is not touched. The taste profile is rebuilt without it, and you can undo this from Your answers.'
		);
		expect(removeConfirmation('Heat', false)).toContain('this poster of Heat you disliked.');
	});

	it('says what was recorded, and a key used before', () => {
		expect(removedLines({ id: 4 }, 'Heat', 201)).toEqual([
			'Recorded as answer 4: stopped learning from Heat’s poster.',
			'Nothing is written to the movie’s folder.'
		]);
		expect(removedLines({ id: 4 }, 'Heat', 200)).toContain(
			'This had already been recorded; nothing changed.'
		);
	});
});

describe('the learning card', () => {
	const residual = (values: Partial<Residual> = {}): Residual => ({
		subjects: 2,
		pairs: 6,
		min_subjects: 25,
		min_pairs: 200,
		trained: false,
		scorer: 'auto',
		in_use: false,
		why: 'it needs more feedback',
		active: null,
		last_training: null,
		missing: { subjects: 23, pairs: 194 },
		...values
	});

	it('counts movies against the minimum while it is not in use', () => {
		expect(learningFigure(residual())).toEqual({
			value: '2',
			unit: 'of 25 movies',
			line: null,
			progress: 0.08
		});
		expect(learningFigure(residual({ subjects: 40 })).progress).toBe(1);
	});

	it('says On with the held-out accuracy, or Off with the reason', () => {
		const active = {
			id: 4,
			trained_at: '2026-11-24T12:00:00Z',
			profile_id: 2,
			subjects: 30,
			pairs: 840,
			baseline_accuracy: 0.62,
			candidate_accuracy: 0.81,
			held_out_subjects: 6,
			held_out_pairs: 168,
			weights: {}
		};
		expect(learningFigure(residual({ in_use: true, trained: true, active }))).toEqual({
			value: 'On',
			unit: null,
			line: 'Held-out accuracy 62% → 81%',
			progress: null
		});
		expect(
			learningFigure(residual({ scorer: 'weighted', why: 'the SCORER setting is weighted' }))
		).toEqual({
			value: 'Off',
			unit: null,
			line: 'Runs rank with the weighted scorer: the SCORER setting is weighted.',
			progress: null
		});
	});
});

describe('agreement by month and by profile', () => {
	it('lists tallies with reviews, months oldest first', () => {
		expect(
			agreementRows({
				'2026-12': tally(2, 1, 2),
				'2026-11': tally(3, 2, 3),
				'2026-10': tally(0, 0, 0)
			})
		).toEqual([
			{ key: '2026-11', reviewed: 3, agreed: 2, top3: 3 },
			{ key: '2026-12', reviewed: 2, agreed: 1, top3: 2 }
		]);
	});
});
