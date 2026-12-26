import { describe, expect, it } from 'vitest';
import type { PendingReview } from '#lib/api/types.ts';
import {
	canUndo,
	runMeta,
	eventLine,
	folderLine,
	movieLabel,
	nextRun,
	pipelineLine,
	rankConfirmation,
	recordedLine,
	rejectConfirmation,
	replaceConfirmation,
	rerunAllConfirmation,
	rerunEstimate,
	RUN_SECONDS,
	undoneLine
} from './review';

const base = { chosen_source_file: 'a.jpg', revokes_event_id: null, revoked_by: null };

describe('events', () => {
	it('says what each act did', () => {
		expect(eventLine({ ...base, action: 'approval', context: {} })).toBe('Top pick kept');
		expect(eventLine({ ...base, action: 'override', context: {} })).toBe('Other poster chosen');
		expect(
			eventLine({ ...base, action: 'rank', context: { order: ['a.jpg', 'b.jpg'], hated: ['c'] } })
		).toBe('Ranked: 2 designs · Disliked: 1');
		expect(eventLine({ ...base, action: 'rank', context: { order: ['a.jpg'], hated: [] } })).toBe(
			'Ranked: 1 design · Disliked: 0'
		);
		expect(
			eventLine({ ...base, action: 'reject', chosen_source_file: null, context: { hated: [] } })
		).toBe('All designs disliked');
		expect(eventLine({ ...base, action: 'select', context: {} })).toBe('Poster chosen');
		expect(eventLine({ ...base, action: 'dismiss', chosen_source_file: null, context: {} })).toBe(
			'Dismissed'
		);
		expect(eventLine({ ...base, action: 'revoke', revokes_event_id: 7, context: {} })).toBe(
			'Undo of answer 7'
		);
		expect(eventLine({ ...base, action: 'remove', chosen_source_file: null, context: {} })).toBe(
			'Training poster removed'
		);
	});

	it('undoes only an answer that stands', () => {
		expect(canUndo({ action: 'approval', revoked_by: null })).toBe(true);
		expect(canUndo({ action: 'approval', revoked_by: 9 })).toBe(false);
		expect(canUndo({ action: 'revoke', revoked_by: null })).toBe(false);
		expect(canUndo({ action: 'remove', revoked_by: null })).toBe(true);
	});

	it('shows the event the API returned, and a key used before', () => {
		const event = { ...base, id: 12, action: 'approval' as const, context: {} };
		expect(recordedLine(event, 201)).toEqual(['Answer 12 recorded · Top pick kept']);
		expect(recordedLine(event, 200)).toEqual([
			'Answer 12 recorded · Top pick kept',
			'Already recorded · No change'
		]);
	});
});

describe('the folder', () => {
	it('says what happens to the movie’s folder', () => {
		expect(folderLine('reject', null, null)).toBe('Current poster: Unchanged');
		expect(folderLine('rank', 41, null)).toBe('Deploy job: 41');
		expect(folderLine('override', null, 'Dunkirk has no movie folder')).toBe(
			'Not deployed: Dunkirk has no movie folder'
		);
		expect(folderLine('approval', null, null)).toBe('Current poster: Unchanged');
	});

	it('says an undo leaves the poster where it is', () => {
		expect(undoneLine(7)).toBe('Answer 7: Undone · Current poster: Unchanged');
	});
});

describe('confirmations', () => {
	it('says what a poster used with a saved ranking does, each part only while it is true', () => {
		const replaces =
			'Replaces the current poster with the selected poster. The current poster is backed up first.';
		const disliked = 'Disliked designs in ranks 1–10 are learned as disliked, 8 per movie at most.';
		const moved = 'The selected poster becomes #1 in the saved ranking.';
		expect(rankConfirmation({ replaces: true, disliked: 2, moved: true })).toBe(
			`${replaces} ${disliked} ${moved}`
		);
		expect(rankConfirmation({ replaces: true, disliked: 0, moved: false })).toBe(replaces);
		// No poster in the folder: nothing is replaced or backed up.
		const deploys = 'Deploys the selected poster to the movie folder.';
		expect(rankConfirmation({ replaces: false, disliked: 1, moved: false })).toBe(
			`${deploys} ${disliked}`
		);
		expect(rankConfirmation({ replaces: false, disliked: 0, moved: false })).toBe(deploys);
		expect(rejectConfirmation()).toBe(
			'The current poster is not changed. The 8 best-ranked designs in ranks 1–10 are learned as disliked.'
		);
	});

	it('asks before replacing the owner’s own poster, and only then', () => {
		expect(replaceConfirmation(true, 'library')).toBe(
			'The current poster is backed up and can be restored from Poster history.'
		);
		expect(replaceConfirmation(false, 'library')).toBeNull();
		expect(replaceConfirmation(true, 'marquee')).toBeNull();
		expect(replaceConfirmation(true, null)).toBeNull();
		// The owner said that the library's posters are not theirs, or that they are.
		expect(replaceConfirmation(true, 'library', false)).toBeNull();
		expect(replaceConfirmation(true, 'library', true)).not.toBeNull();
	});
});

describe('the line under a run page’s title', () => {
	const run = {
		id: 786,
		run_type: 'ranked' as const,
		counts: {},
		state: 'completed' as const,
		error: null,
		engine_status: 'completed',
		candidate_count: 40,
		ranked_count: 12,
		text_profile: 'Title only',
		blind: false,
		reviewed: false
	};
	const when = 'Dec 10, 2026, 03:17 PM';

	it('names what is true and leaves out what is not, and the counts the tabs give', () => {
		expect(runMeta(run, when, '14 s')).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 14 s · Text profile: Title only'
		);
		expect(runMeta({ ...run, blind: true, reviewed: true }, when, '14 s')).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 14 s · Text profile: Title only · Blind · Reviewed'
		);
		// Not known to be blind is not blind.
		expect(runMeta({ ...run, blind: null, text_profile: null }, when, '14 s')).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 14 s'
		);
	});

	it('gives an unranked run’s posters and designs, which no tab counts', () => {
		const unranked = {
			...run,
			run_type: 'unranked' as const,
			counts: { posters: 83, designs: 31 },
			ranked_count: null,
			text_profile: null,
			blind: null
		};
		expect(runMeta(unranked, when, '6 s')).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 6 s · Posters: 83 · Designs: 31'
		);
	});

	it('leaves the text profile to the button that names it', () => {
		expect(runMeta({ ...run, blind: true }, when, '14 s', true)).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 14 s · Blind'
		);
	});

	it('says how a run that did not complete ended, and gives no run time without an end', () => {
		expect(runMeta({ ...run, state: 'running' }, when, null)).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Running · Text profile: Title only'
		);
		expect(runMeta({ ...run, state: 'failed', error: 'TMDB answered 500' }, when, '3 s')).toBe(
			'Run 786 · Dec 10, 2026, 03:17 PM · Run time: 3 s · Failed: TMDB answered 500 · Text profile: Title only'
		);
	});
});

describe('the runs on their way to the list', () => {
	it('counts those running and those queued, each only while there are any', () => {
		expect(pipelineLine({ running: 1, queued: 5 })).toBe('Running: 1 · Queued: 5');
		expect(pipelineLine({ running: 1, queued: 0 })).toBe('Running: 1');
		expect(pipelineLine({ running: 0, queued: 13 })).toBe('Queued: 13');
		expect(pipelineLine({ running: 0, queued: 0 })).toBe('');
	});
});

describe('running movies again', () => {
	it('asks with the number of movies, and says how long and where they come back', () => {
		expect(rerunAllConfirmation(21)).toEqual({
			title: 'Rerun all 21 movies?',
			message: 'Estimated time: ~7 min · Results: Back in this list as each run finishes'
		});
		expect(rerunAllConfirmation(1)).toEqual({
			title: 'Rerun 1 movie?',
			message: 'Estimated time: ~1 min · Results: Back in this list as each run finishes'
		});
	});

	it('estimates 20 s a movie in whole minutes, rounded up', () => {
		expect(RUN_SECONDS).toBe(20);
		expect([1, 3, 4, 6, 7, 21].map(rerunEstimate)).toEqual([
			'~1 min',
			'~1 min',
			'~2 min',
			'~2 min',
			'~3 min',
			'~7 min'
		]);
	});
});

describe('what comes next', () => {
	it('is the next run waiting, other than this one', () => {
		const item = (run_id: number) => ({ run_id }) as PendingReview;
		expect(nextRun([item(3), item(4)], 3)?.run_id).toBe(4);
		expect(nextRun([item(3)], 3)).toBeNull();
		expect(nextRun([], 3)).toBeNull();
		expect(movieLabel({ title: 'Heat', year: 1995 })).toBe('Heat (1995)');
		expect(movieLabel({ title: 'Heat', year: null })).toBe('Heat');
	});
});
