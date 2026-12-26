import { describe, expect, it } from 'vitest';
import type { FeedbackResult, PendingList, PendingReview } from '#lib/api/types.ts';
import {
	answered,
	asPass,
	comesNext,
	endWords,
	NEW_PASS,
	nextFrom,
	placeIn,
	previousLine,
	rerun,
	skipped,
	titleOf,
	undone,
	type Pass,
	type PreviousAnswer
} from './pass';

/** Runs 11, 12, … of movies 1, 2, …, in the list's order. */
const item = (movie: number) =>
	({ movie_id: movie, run_id: movie + 10, title: `Film ${movie}`, year: 2000 }) as PendingReview;
const list = (movies: number[], coming = { running: 0, queued: 0 }): PendingList => ({
	items: movies.map(item),
	...coming
});
const run = (movie: number) => ({ id: movie + 10, movie_id: movie });
const result = (id: number, deploy: number | null = 7, note: string | null = null) =>
	({
		event: { id, action: 'select', context: {} },
		jobs: { deploy, rebuild: null },
		deploy_note: note
	}) as unknown as FeedbackResult;
const answer = (pass: Pass, movie: number) =>
	answered(pass, run(movie), `Film ${movie} (2000)`, result(movie + 100));
const opens = (pass: Pass, now: PendingList) => {
	const step = comesNext(pass, now);
	return step.kind === 'run' ? step.run.movie_id : step.kind;
};

describe('what comes next', () => {
	it('is the first run of the list whose movie the pass is not through with', () => {
		expect(opens(NEW_PASS, list([1, 2, 3]))).toBe(1);
		// Answered: gone from the list. Skipped: still in it, and passed over.
		const after = skipped(answer(NEW_PASS, 1), 2);
		expect(opens(after, list([2, 3]))).toBe(3);
		// Not the list's order of a moment ago, but its order now.
		expect(opens(after, list([2, 4, 3]))).toBe(4);
	});

	it('never offers a movie twice, whatever run of it is listed', () => {
		const after = rerun(NEW_PASS, run(1), 'Film 1 (2000)');
		const again = { ...item(1), run_id: 99 };
		expect(comesNext(after, { ...list([]), items: [again] })).toEqual({ kind: 'end' });
	});

	it('reaches a run that finished during the pass after the ones listed before it', () => {
		let pass = NEW_PASS;
		const met: unknown[] = [];
		let listed = [1, 2];
		for (let turn = 0; turn < 3; turn++) {
			const movie = opens(pass, list(listed)) as number;
			met.push(movie);
			pass = answer(pass, movie);
			listed = listed.filter((m) => m !== movie);
			if (turn === 0) listed.push(9);
		}
		expect(met).toEqual([1, 2, 9]);
		expect(opens(pass, list(listed))).toBe('end');
	});

	it('waits with none left while a run is running or queued, and else has ended', () => {
		const pass = skipped(NEW_PASS, 1);
		expect(opens(pass, list([1], { running: 1, queued: 0 }))).toBe('wait');
		expect(opens(pass, list([1], { running: 0, queued: 3 }))).toBe('wait');
		expect(opens(pass, list([1]))).toBe('end');
		// A run to review comes before waiting for others.
		expect(opens(pass, list([1, 2], { running: 1, queued: 3 }))).toBe(2);
	});

	it('is named by the bar as the step after the open movie', () => {
		expect(nextFrom(NEW_PASS, list([1, 2, 3]), 1)?.movie_id).toBe(2);
		// The browser's Back opened a movie the pass was through with.
		expect(nextFrom(skipped(NEW_PASS, 1), list([1, 2, 3]), 1)?.movie_id).toBe(2);
		expect(nextFrom(skipped(NEW_PASS, 1), list([1, 2]), 2)).toBeNull();
		expect(nextFrom(NEW_PASS, list([1], { running: 1, queued: 0 }), 1)).toBeNull();
	});
});

describe('the place in the pass', () => {
	it('counts the movies done, and beside them the ones to come', () => {
		expect(placeIn(NEW_PASS, list([1, 2, 3]), 1)).toEqual({ place: 1, of: 3 });
		const after = skipped(answer(NEW_PASS, 1), 2);
		expect(placeIn(after, list([2, 3]), 3)).toEqual({ place: 3, of: 3 });
		// A run that finished meanwhile is one more to come.
		expect(placeIn(after, list([2, 3, 4]), 3)).toEqual({ place: 3, of: 4 });
	});

	it('stays the same while the answer of the open movie is on its way out', () => {
		const at = placeIn(NEW_PASS, list([1, 2, 3]), 1);
		expect(placeIn(answer(NEW_PASS, 1), list([1, 2, 3]), 1)).toEqual(at);
		expect(placeIn(answer(NEW_PASS, 1), list([2, 3]), 1)).toEqual(at);
	});

	it('is a movie’s own when it is met again, and counts one the list has not', () => {
		const after = skipped(skipped(NEW_PASS, 1), 2);
		expect(placeIn(after, list([1, 2, 3]), 1)).toEqual({ place: 1, of: 3 });
		expect(placeIn(NEW_PASS, list([2, 3]), 1)).toEqual({ place: 1, of: 3 });
	});
});

describe('what a pass keeps', () => {
	it('an answer: its movie, and the line for the next page', () => {
		const pass = answered(NEW_PASS, run(1), 'Film 1 (2000)', result(12, null, 'Folder missing'));
		expect(pass.done).toEqual([{ movie: 1, how: 'reviewed' }]);
		expect(pass.previous).toEqual({
			kind: 'answer',
			runId: 11,
			movieId: 1,
			title: 'Film 1 (2000)',
			eventId: 12,
			said: 'Poster chosen',
			deployJob: null,
			refused: 'Folder missing'
		});
	});

	it('the last answer through a skip, but not that it was undone', () => {
		const pass = answer(NEW_PASS, 1);
		expect(skipped(pass, 2).previous).toBe(pass.previous);
		const back = undone(pass, pass.previous as PreviousAnswer, true);
		expect(back).toEqual({
			done: [],
			previous: { kind: 'undone', runId: 11, movieId: 1, eventId: 101, wrote: true }
		});
		expect(skipped(back, 1)).toEqual({ done: [{ movie: 1, how: 'skipped' }], previous: null });
	});

	it('an undo that is answered late leaves the answer given since', () => {
		const first = answer(NEW_PASS, 1);
		const second = answer(first, 2);
		const after = undone(second, first.previous as PreviousAnswer, false);
		expect(after.done).toEqual([{ movie: 2, how: 'reviewed' }]);
		expect(after.previous).toBe(second.previous);
	});

	it('one place for each movie: an answer replaces a skip, a skip replaces nothing', () => {
		const pass = skipped(skipped(NEW_PASS, 1), 2);
		expect(answer(pass, 1).done).toEqual([
			{ movie: 1, how: 'reviewed' },
			{ movie: 2, how: 'skipped' }
		]);
		expect(skipped(answer(NEW_PASS, 1), 1).done).toEqual([{ movie: 1, how: 'reviewed' }]);
	});

	it('is read back from what was stored, and anything else is no pass', () => {
		const pass = skipped(answer(NEW_PASS, 1), 2);
		expect(asPass(JSON.stringify(pass))).toEqual(pass);
		for (const raw of [null, '', '{', '[]', '{}', '{"done":[1]}', '{"done":[{"movie":1}]}'])
			expect(asPass(raw)).toBeNull();
	});
});

describe('what is said', () => {
	const job = (state: string, more: object = {}) =>
		({ state, error: null, result: null, ...more }) as Parameters<typeof previousLine>[1];
	const of = (deploy: number | null = 7, note: string | null = null) =>
		answered(NEW_PASS, run(1), 'Die Hard (1988)', result(12, deploy, note))
			.previous as PreviousAnswer;

	it('of an answer: what was recorded, and its deploy once it is read', () => {
		const said = 'Previous: Die Hard (1988) · Poster chosen';
		expect(previousLine(of(), null).message).toBe(said);
		expect(previousLine(of(), job('queued')).message).toBe(`${said} · Deploying`);
		expect(previousLine(of(), job('running'))).toEqual({
			message: `${said} · Deploying`,
			bad: false,
			wrote: false
		});
		expect(previousLine(of(), job('succeeded', { result: { skipped: false } }))).toEqual({
			message: `${said} · Deployed`,
			bad: false,
			wrote: true
		});
	});

	it.each([
		['failed', job('failed', { error: 'folder not found' }), 'Folder not found'],
		['failed without a word', job('failed'), 'Failed'],
		['canceled', job('cancelled'), 'Canceled'],
		[
			'replaced',
			job('succeeded', { result: { skipped: 'Replaced by job 9' } }),
			'Replaced by job 9'
		],
		['skipped without a word', job('succeeded', { result: { skipped: true } }), 'Skipped']
	])('of a deploy that wrote nothing: why (%s)', (_, ended, reason) => {
		expect(previousLine(of(), ended)).toEqual({
			message: `Previous: Die Hard (1988) · Not deployed: ${reason}`,
			bad: true,
			wrote: false
		});
	});

	it('of a deploy that was refused at once, and of a rerun', () => {
		expect(previousLine(of(null, 'Movie folder: Not found'), null)).toEqual({
			message: 'Previous: Die Hard (1988) · Not deployed: Movie folder: Not found',
			bad: true,
			wrote: false
		});
		expect(previousLine({ kind: 'rerun', runId: 11, title: 'Die Hard (1988)' }, null).message).toBe(
			'Previous: Die Hard (1988) · Rerun queued'
		);
	});

	it('at the end: the reviews, and the skips when there were any', () => {
		const pass = answer(answer(NEW_PASS, 1), 2);
		expect(endWords(pass)).toEqual({ board: 'Reviews complete', line: 'Reviewed: 2' });
		expect(endWords(skipped(pass, 3)).line).toBe('Reviewed: 2 · Skipped: 1');
	});

	it('a movie by its page, else by the list, else by its run', () => {
		expect(titleOf(run(1), { title: 'Heat', year: 1995 }, null)).toBe('Heat (1995)');
		expect(titleOf(run(1), null, list([1]))).toBe('Film 1 (2000)');
		expect(titleOf(run(1), null, list([2]))).toBe('Run 11');
	});
});
