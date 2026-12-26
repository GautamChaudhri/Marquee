import { describe, expect, it } from 'vitest';
import type { JumpStart, SeedPreview } from '#lib/api/types.ts';
import {
	asksWhoPicked,
	chosenOf,
	factsOf,
	guidance,
	JUMP_TEXT,
	noneQueued,
	noProfileBlock,
	offerOf,
	reachedTarget,
	refusedLine,
	startedLine,
	type Queue
} from './jumpStart';

const jump = (change: Partial<JumpStart> = {}): JumpStart => ({
	state: 'off',
	phase: null,
	target: 30,
	liked: 0,
	movies: 489,
	available: 489,
	hand_picked: null,
	library_posters: 0,
	reading: false,
	locked: false,
	problem: null,
	...change
});
const active = (change: Partial<JumpStart> = {}) =>
	jump({ state: 'active', phase: 'collecting', locked: true, ...change });
const library = (posters: number, change: Partial<SeedPreview> = {}): SeedPreview => ({
	posters,
	movie_ids: [],
	staged: null,
	exemplars: 0,
	refusal: null,
	job: null,
	...change
});

describe('who picked the library’s posters', () => {
	it('is asked when there are some, also while they cannot be read', () => {
		expect(asksWhoPicked(jump(), library(12))).toBe(true);
		expect(asksWhoPicked(jump(), library(0))).toBe(false);
		// A set staged earlier is built from without the library.
		expect(asksWhoPicked(jump(), library(0, { staged: 40 }))).toBe(true);
		const refusal = 'Library folders are not set';
		expect(asksWhoPicked(jump(), library(12, { refusal }))).toBe(true);
		expect(asksWhoPicked(jump(), library(0, { refusal }))).toBe(false);
	});

	it('is asked again after a stop only if it never was', () => {
		expect(asksWhoPicked(jump({ state: 'stopped' }), library(12))).toBe(true);
		for (const hand_picked of [true, false])
			expect(asksWhoPicked(jump({ state: 'stopped', hand_picked }), library(12))).toBe(false);
	});
});

describe('the one thing to do without a profile', () => {
	it('is nothing until the question is answered', () => {
		expect(offerOf(jump(), library(40), true, null)).toEqual({ kind: 'ask' });
	});

	it('is a build from the library with enough hand-picked posters', () => {
		expect(offerOf(jump(), library(30), true, true)).toEqual({ kind: 'build' });
		expect(offerOf(jump(), library(2, { staged: 30 }), true, true)).toEqual({ kind: 'build' });
		expect(offerOf(jump(), library(29), true, true).kind).toBe('start');
		expect(offerOf(jump(), library(40), true, false).kind).toBe('start');
		// Enough, but only a start can use them: training posters exist already.
		const refusal = 'Training posters: 4 · Taste profile: Not built';
		expect(offerOf(jump({ liked: 4 }), library(40, { refusal, exemplars: 4 }), true, true)).toEqual(
			{ kind: 'start', line: 'From the library: 40', note: null }
		);
	});

	it('is nothing while enough hand-picked posters cannot be read', () => {
		const refused = (posters: number) => library(posters, { refusal: 'Model files missing' });
		expect(offerOf(jump(), refused(30), true, true)).toEqual({ kind: 'blocked' });
		// Those of a tool, and too few, are no reason not to start.
		expect(offerOf(jump(), refused(30), true, false).kind).toBe('start');
		expect(offerOf(jump(), refused(29), true, true).kind).toBe('start');
		// A start that goes on after a stop is not refused for them.
		expect(offerOf(jump({ state: 'stopped' }), refused(30), true, true).kind).toBe('start');
	});

	it('is a start otherwise, with how many posters are to be chosen', () => {
		const note = (n: number) =>
			`Marquee fetches the posters of ${n} movies, unranked. One is chosen for each on the Review page.`;
		const none = { kind: 'start', line: 'Posters to choose: 30', note: note(36) };
		expect(offerOf(jump(), library(0), false, null)).toEqual(none);
		expect(offerOf(jump(), library(40), true, false)).toEqual(none);
		expect(offerOf(jump(), library(12), true, true)).toEqual({
			kind: 'start',
			line: 'From the library: 12 · Posters to choose: 18',
			note: note(22)
		});
		// Posters chosen in unranked runs before count too.
		expect(offerOf(jump({ liked: 5 }), library(0), false, null)).toEqual({
			kind: 'start',
			line: 'Posters to choose: 25',
			note: note(30)
		});
	});

	it('names no more movies than there are', () => {
		const note = (available: number, posters = 0) => {
			const offer = offerOf(jump({ movies: 40, available }), library(posters), true, posters > 0);
			return offer.kind === 'start' ? offer.note : '';
		};
		expect(note(32)).toContain('the posters of 32 movies');
		// Those with a hand-picked poster are not run.
		expect(note(40, 25)).toContain('the posters of 6 movies');
		expect(note(26, 25)).toContain('the posters of 1 movie, unranked');
		expect(note(0)).toBeNull();
	});

	it('says when the library is too small', () => {
		expect(offerOf(jump({ movies: 12, available: 12 }), library(0), false, null)).toEqual({
			kind: 'start',
			line: 'Posters to choose: 30',
			note: 'Movies in library: 12 · Required: 30'
		});
	});

	it('once started, says how many runs are coming, or that the library is read first', () => {
		expect(startedLine(active(), 36)).toBe('Started · Runs queued: 36');
		expect(startedLine(active({ reading: true }), 0)).toBe('Started · Reading library posters');
		// Not counted yet, or all finished.
		expect(startedLine(active(), 0)).toBe('Started');
	});
});

describe('where an active jump start stands', () => {
	const said = (now: JumpStart) =>
		factsOf(now)
			.map(({ label, value }) => (label ? `${label}: ${value}` : value))
			.join(' · ');

	it('is said in each phase', () => {
		expect(said(active({ liked: 12 }))).toBe('Chosen: 12 of 30');
		expect(said(active({ liked: 3, reading: true }))).toBe(
			'Chosen: 3 of 30 · Reading library posters'
		);
		expect(said(active({ liked: 30, phase: 'building' }))).toBe(
			'Chosen: 30 of 30 · Taste profile: Building'
		);
		expect(said(active({ liked: 31, phase: 'ready' }))).toBe(
			'Taste profile: Built · Liked posters: 31'
		);
	});

	it('counts no more than are needed', () => {
		expect(chosenOf({ liked: 33, target: 30 })).toBe('30 of 30');
	});
});

describe('what the banner says to do', () => {
	const NOTHING = { text: null, note: null };
	const LEFT =
		'Movies left to queue: None. Run a movie from the Library, or add movies in Radarr and sync.';

	it('is to choose posters, while some are missing', () => {
		expect(guidance(active({ liked: 12 }), 20)).toEqual({
			text:
				'A taste profile needs 30 chosen posters. Choose one for each movie below. ' +
				'Run type stays Unranked until the profile is built.',
			note: null
		});
	});

	it('is nothing while the library is read, the profile built, or its build tried again', () => {
		expect(guidance(active({ reading: true }), 0)).toEqual(NOTHING);
		expect(guidance(active({ liked: 30, phase: 'building' }), 6)).toEqual(NOTHING);
		expect(guidance(active({ liked: 30, phase: 'ready' }), 6)).toEqual(NOTHING);
		expect(guidance(active({ liked: 30 }), 6)).toEqual(NOTHING);
	});

	it('notes that no movie is left only when those in play are too few', () => {
		const none = active({ liked: 12, movies: 36, available: 0 });
		expect(guidance(none, 18).note).toBeNull();
		expect(guidance(none, 17).note).toBe(LEFT);
		// Some can still be queued, and are, by themselves.
		expect(guidance(active({ liked: 12, available: 1 }), 17).note).toBeNull();
		// Not known yet.
		expect(guidance(none, null).note).toBeNull();
	});

	it('notes a library that is too small, and only that', () => {
		expect(guidance(active({ movies: 12, available: 0 }), 12).note).toBe(
			'Movies in library: 12 · Required: 30'
		);
	});
});

describe('jump start waiting for runs that nothing brings', () => {
	const queue = (change: Partial<Queue> = {}): Queue => ({
		listed: 10,
		coming: 0,
		held: false,
		...change
	});
	const waiting = active({ liked: 12, available: 5 });

	it('is said when no run is left and too few movies are listed', () => {
		expect(JUMP_TEXT.noneQueued).toBe('Runs queued: None');
		expect(noneQueued(waiting, queue())).toBe(true);
		expect(noneQueued(waiting, queue({ listed: 17 }))).toBe(true);
	});

	it.each<[string, JumpStart, Queue | null]>([
		['not while the list is not known', waiting, null],
		['not while a run is on its way', waiting, queue({ coming: 1 })],
		['not with enough movies listed', waiting, queue({ listed: 18 })],
		['not when no movie is left to queue', { ...waiting, available: 0 }, queue()],
		['not while the library is read', { ...waiting, reading: true }, queue()],
		['not beside a problem', { ...waiting, problem: { kind: 'runs', text: 'x' } }, queue()],
		['not by a list from before runs could be queued', waiting, queue({ held: true })],
		['not while the profile is built', { ...waiting, phase: 'building' }, queue()],
		['not once it is stopped', { ...waiting, state: 'stopped', phase: null }, queue()]
	])('%s', (_, jump, list) => {
		expect(noneQueued(jump, list)).toBe(false);
	});
});

describe('the answer that reaches the target', () => {
	it('is the one that takes the count there while jump start is active', () => {
		expect(reachedTarget(active({ liked: 29 }), active({ liked: 30 }))).toBe(true);
		expect(reachedTarget(active({ liked: 28 }), active({ liked: 29 }))).toBe(false);
		expect(reachedTarget(active({ liked: 30 }), active({ liked: 31 }))).toBe(false);
		const stopped = (liked: number) => jump({ state: 'stopped', liked });
		expect(reachedTarget(stopped(29), stopped(30))).toBe(false);
		expect(reachedTarget(null, active({ liked: 30 }))).toBe(false);
	});
});

describe('what the Taste page shows without a profile', () => {
	it('is a build when a profile was lost, or enough posters are liked', () => {
		expect(noProfileBlock(true, null)).toBe('rebuild');
		expect(noProfileBlock(true, active())).toBe('rebuild');
		expect(noProfileBlock(false, jump({ liked: 30 }))).toBe('rebuild');
		expect(noProfileBlock(false, jump({ state: 'stopped', liked: 30 }))).toBe('rebuild');
		expect(noProfileBlock(false, active({ liked: 30 }))).toBe('rebuild');
	});

	it('is how far jump start is while it is active, the build included', () => {
		expect(noProfileBlock(false, active({ liked: 12 }))).toBe('active');
		expect(noProfileBlock(false, active({ liked: 30, phase: 'building' }))).toBe('active');
		expect(noProfileBlock(false, active({ liked: 30, phase: 'ready' }))).toBe('active');
	});

	it('is how to get a first one otherwise', () => {
		expect(noProfileBlock(false, null)).toBe('first');
		expect(noProfileBlock(false, jump({ liked: 29 }))).toBe('first');
		expect(noProfileBlock(false, jump({ state: 'stopped', liked: 12 }))).toBe('first');
	});
});

describe('a refusal', () => {
	it('says once what was not done', () => {
		expect(refusedLine('Not started', 'Not started: A taste profile exists')).toBe(
			'Not started: A taste profile exists'
		);
		expect(refusedLine('Not saved', 'No answer from the API')).toBe(
			'Not saved: No answer from the API'
		);
	});
});
