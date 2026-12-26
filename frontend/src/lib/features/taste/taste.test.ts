import { describe, expect, it } from 'vitest';
import type { TasteStatus } from '#lib/api/types.ts';
import type { Residual } from '#lib/api/types.ts';
import {
	agreementRows,
	answerAction,
	answerChange,
	apartRows,
	buildReason,
	notBuilt,
	exemplarCounts,
	exemplarFacts,
	exemplarMarker,
	exemplarSentence,
	learningFigure,
	rebuildLine,
	REMOVE_CONFIRMATION,
	removedLine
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
	it('counts nothing apart when every review was blind', () => {
		expect(apartRows(agreement())).toEqual([]);
		expect(apartRows(agreement(tally(4, 1, 3)))).toEqual([]);
	});

	it('keeps reviews that were not blind apart, one row a group', () => {
		expect(apartRows(agreement(tally(1, 1, 1), tally(3, 3, 3), tally(1, 0, 0)))).toEqual([
			'Not blind · Top pick kept: 3 of 3',
			'Blind status unknown · Top pick kept: 0 of 1'
		]);
		expect(apartRows(agreement(tally(1, 1, 1), tally(0, 0, 0), tally(2, 1, 1)))).toEqual([
			'Blind status unknown · Top pick kept: 1 of 2'
		]);
	});
});

describe('the residual and exemplars', () => {
	it('counts exemplars by state and polarity', () => {
		expect(
			exemplarCounts({ superseded: { positive: 1 }, active: { positive: 148, negative: 2 } })
		).toBe('In use: 148 liked, 2 disliked · Replaced: 1 liked, 0 disliked');
		expect(exemplarCounts({})).toBe('None');
		expect(
			exemplarCounts({
				removed: { positive: 1 },
				revoked: { negative: 1 },
				active: { positive: 2 }
			})
		).toBe(
			'In use: 2 liked, 0 disliked · Undone: 0 liked, 1 disliked · Removed: 1 liked, 0 disliked'
		);
	});

	it('says where an exemplar came from and what ended it', () => {
		const library = { source: 'seed', event_id: null } as const;
		const answer = { source: 'feedback', event_id: 4 } as const;
		const active = { state: 'active', ended_by_event_id: null } as const;
		expect(exemplarFacts({ ...library, ...active })).toEqual({
			source: 'Library',
			status: 'In use'
		});
		expect(exemplarFacts({ ...answer, ...active }).source).toBe('Answer 4');
		const status = (state: 'superseded' | 'revoked' | 'removed', by: number | null) =>
			exemplarFacts({ ...library, state, ended_by_event_id: by }).status;
		expect(status('superseded', 7)).toBe('Replaced by answer 7');
		expect(status('revoked', null)).toBe('Undone');
		expect(status('removed', 9)).toBe('Removed');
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
		).toBe('Liked · Learned from: Library · In use');
		expect(
			exemplarSentence({
				polarity: 'negative',
				source: 'feedback',
				event_id: 3,
				state: 'revoked',
				ended_by_event_id: 4
			})
		).toBe('Disliked · Learned from: Answer 3 · Undone by answer 4');
		expect(
			exemplarSentence({
				polarity: 'positive',
				source: 'seed',
				event_id: null,
				state: 'removed',
				ended_by_event_id: 6
			})
		).toBe('Liked · Learned from: Library · Removed');
	});

	it('gives the popup its source and status', () => {
		expect(
			exemplarFacts({ source: 'seed', event_id: null, state: 'active', ended_by_event_id: null })
		).toEqual({ source: 'Library', status: 'In use' });
		expect(
			exemplarFacts({ source: 'feedback', event_id: 3, state: 'revoked', ended_by_event_id: 4 })
		).toEqual({ source: 'Answer 3', status: 'Undone by answer 4' });
		expect(
			exemplarFacts({ source: 'seed', event_id: null, state: 'superseded', ended_by_event_id: 7 })
		).toEqual({ source: 'Library', status: 'Replaced by answer 7' });
		expect(
			exemplarFacts({
				source: 'seed',
				event_id: null,
				state: 'superseded',
				ended_by_event_id: null
			})
		).toEqual({ source: 'Library', status: 'Replaced' });
		expect(
			exemplarFacts({ source: 'seed', event_id: null, state: 'removed', ended_by_event_id: 6 })
		).toEqual({ source: 'Library', status: 'Removed' });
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

	it('says what was done in a few words', () => {
		const item = { context: {}, revokes_event_id: null };
		expect(answerAction({ ...item, action: 'approval' })).toBe('Top pick kept');
		expect(answerAction({ ...item, action: 'override' })).toBe('Other poster chosen');
		expect(answerAction({ ...item, action: 'rank', context: { order: ['a', 'b', 'c'] } })).toBe(
			'Ranked: 3 designs'
		);
		expect(answerAction({ ...item, action: 'rank' })).toBe('Ranked');
		expect(answerAction({ ...item, action: 'reject' })).toBe('All designs disliked');
		expect(answerAction({ ...item, action: 'revoke', revokes_event_id: 2 })).toBe(
			'Undo of answer 2'
		);
		expect(answerAction({ ...item, action: 'remove', context: { polarity: 'positive' } })).toBe(
			'Training poster removed'
		);
		expect(answerAction({ ...item, action: 'remove', context: { polarity: 'negative' } })).toBe(
			'Disliked training poster removed'
		);
		expect(answerAction({ ...item, action: 'remove' })).toBe('Training poster removed');
	});

	it('reads what changed from the movie’s exemplars, as badges', () => {
		const answer = { id: 2, action: 'override' as const };
		expect(
			answerChange(answer, [
				ex({ event_id: 2 }),
				ex({ source: 'seed', state: 'superseded', ended_by_event_id: 2 })
			])
		).toEqual(['Replaced library poster']);
		expect(
			answerChange(answer, [
				ex({ event_id: 2 }),
				ex({ event_id: 1, state: 'superseded', ended_by_event_id: 2 })
			])
		).toEqual(["Replaced earlier answer's poster"]);
		expect(answerChange(answer, [ex({ event_id: 2 })])).toEqual(['Added']);
		expect(
			answerChange({ id: 5, action: 'rank' }, [
				ex({ event_id: 5 }),
				ex({ event_id: 5, polarity: 'negative' }),
				ex({ event_id: 5, polarity: 'negative' })
			])
		).toEqual(['Added', 'Disliked added: 2']);
		expect(
			answerChange({ id: 6, action: 'rank' }, [
				ex({ event_id: 6 }),
				ex({ event_id: 6, polarity: 'negative' }),
				ex({ source: 'seed', state: 'superseded', ended_by_event_id: 6 })
			])
		).toEqual(['Replaced library poster', 'Disliked added: 1']);
		expect(answerChange({ id: 3, action: 'approval' }, [ex({ source: 'seed' })])).toEqual([
			'No change'
		]);
	});

	it('says what an undo stopped or restored', () => {
		expect(
			answerChange({ id: 4, action: 'revoke' }, [
				ex({ event_id: 2, state: 'revoked', ended_by_event_id: 4 })
			])
		).toEqual(['Removed: 1']);
		expect(answerChange({ id: 4, action: 'revoke' }, [])).toEqual(['No change']);
		expect(
			answerChange({ id: 8, action: 'revoke', context: { reactivated: [3, 5] } }, [ex({})])
		).toEqual(['Restored: 2']);
	});

	it('adds nothing to a removal, whose own words say what changed', () => {
		const removed = ex({ source: 'seed', state: 'removed', ended_by_event_id: 7 });
		expect(answerChange({ id: 7, action: 'remove' }, [removed])).toEqual([]);
		// Undone: the poster is back, and the row still says nothing twice.
		expect(answerChange({ id: 7, action: 'remove' }, [ex({ source: 'seed' })])).toEqual([]);
	});
});

describe('removing a training poster', () => {
	it('asks first in label style', () => {
		expect(REMOVE_CONFIRMATION).toBe(
			'The taste profile is rebuilt without this poster. The current poster is not changed. This can be undone in Your answers.'
		);
	});

	it('says what was recorded, and a key used before', () => {
		expect(removedLine({ id: 4 }, 201)).toBe('Answer 4 recorded');
		expect(removedLine({ id: 4 }, 200)).toBe('Already recorded: Answer 4');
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
			line: 'Not in use',
			progress: 0.08
		});
		expect(learningFigure(residual({ subjects: 40 })).progress).toBe(1);
	});

	it('says In use with the held-out accuracy, or Off with no line, as the popup’s badge does', () => {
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
			value: 'In use',
			unit: null,
			line: 'Accuracy: 62% → 81%',
			progress: null
		});
		expect(
			learningFigure(residual({ scorer: 'weighted', why: 'the SCORER setting is weighted' }))
		).toEqual({
			value: 'Off',
			unit: null,
			line: null,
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

describe('why nothing was built', () => {
	it('reads the reason from a failed or a skipped job', () => {
		const job = (state: string, more: object = {}) =>
			({ state, error: null, result: null, ...more }) as never;
		expect(buildReason(null)).toBeNull();
		expect(buildReason(job('running'))).toBeNull();
		expect(buildReason(job('succeeded', { result: { skipped: null } }))).toBeNull();
		expect(buildReason(job('succeeded', { result: { skipped: 'too few' } }))).toBe('Too few');
		expect(buildReason(job('failed', { error: 'no memory' }))).toBe('No memory');
		const file = 'poster.jpg of Heat is unreadable';
		expect(buildReason(job('failed', { error: file }))).toBe(file);
		expect(buildReason(job('failed'))).toBe('Reason not recorded');
		expect(buildReason(job('cancelled'))).toBe('Canceled');
	});
});

describe('lines about a job', () => {
	it('names the taste rebuild an answer queued, before and after its job is read', () => {
		expect(rebuildLine(12, null)).toBe('Taste rebuild: Loading… · Job 12');
		const job = { id: 12, state: 'succeeded', progress: null, error: null, result: {} } as never;
		expect(rebuildLine(12, job)).toBe('Taste rebuild: Succeeded · Job 12');
	});
});

it('does not name the profile a second time on its own page', () => {
	expect(notBuilt('Taste profile: Not built: Liked posters: 29 of 30 required')).toBe(
		'Not built: Liked posters: 29 of 30 required'
	);
	expect(notBuilt('Runs: Not queued: Newest 5 runs failed')).toContain('Runs: ');
});
