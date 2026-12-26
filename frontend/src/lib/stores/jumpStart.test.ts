import { get } from 'svelte/store';
import { describe, expect, it, vi } from 'vitest';

type Answer = (value: unknown) => void;
const asked: { path: string; body?: unknown; answer: Answer }[] = [];
const ask = (path: string, options?: { body?: unknown }) =>
	new Promise((resolve) => asked.push({ path, body: options?.body, answer: resolve }));
vi.mock('#lib/api/client.ts', () => ({
	api: { GET: ask, POST: ask },
	call: (request: Promise<unknown>) => request
}));

const store = await import('./jumpStart');
const review = await import('./review');

const status = (liked: number, change = {}) => ({
	ok: true,
	data: { state: 'active', phase: 'collecting', liked, target: 30, reading: false, ...change }
});
const liked = () => get(store.jumpStart)?.liked;
const next = () => asked.shift()!;

describe('jump start as the pages know it', () => {
	it('never steps back to an older read, and a failed one changes nothing', async () => {
		const reads = [store.refreshJumpStart(), store.refreshJumpStart(), store.refreshJumpStart()];
		const [first, second, third] = [next(), next(), next()];
		second.answer(status(5));
		await reads[1];
		first.answer(status(4));
		third.answer({ ok: false, message: 'no answer' });
		await Promise.all(reads);
		expect(liked()).toBe(5);
	});

	it('takes what a change answers over a read asked meanwhile', async () => {
		const change = store.stopJumpStart();
		const read = store.refreshJumpStart();
		const [stop, late] = [next(), next()];
		expect(stop.path).toBe('/api/jump-start/stop');
		stop.answer(status(6, { state: 'stopped', phase: null }));
		await change;
		late.answer(status(6));
		await read;
		expect(get(store.jumpStart)?.state).toBe('stopped');
	});

	it('sends the answer about the library, and the run type chosen', () => {
		void store.startJumpStart(null);
		void store.startJumpStart(false);
		void store.finishJumpStart('ranked');
		expect(asked.splice(0).map(({ path, body }) => [path, body])).toEqual([
			['/api/jump-start/start', { hand_picked: null }],
			['/api/jump-start/start', { hand_picked: false }],
			['/api/jump-start/finish', { run_type: 'ranked' }]
		]);
	});
});

describe('the Review list beside it', () => {
	it('is followed with jump start while that is active or not known, and only then', () => {
		vi.stubGlobal('document', { addEventListener() {}, removeEventListener() {} });
		const reads = (now: object | null) => {
			store.jumpStart.set(now as never);
			const list = review.followReviewList(review.readReviewList);
			void list.now();
			list.stop();
			return asked
				.splice(0)
				.map((request) => request.path)
				.sort();
		};
		expect(reads(status(7).data)).toEqual(['/api/jump-start', '/api/review']);
		expect(reads(null)).toEqual(['/api/jump-start', '/api/review']);
		for (const state of ['off', 'stopped', 'complete'])
			expect(reads(status(7, { state, phase: null }).data)).toEqual(['/api/review']);
	});

	it('decides when to read again only once both are in', async () => {
		vi.useFakeTimers();
		vi.stubGlobal('document', { hidden: false, addEventListener() {}, removeEventListener() {} });
		store.jumpStart.set(null);
		const list = review.followReviewList(review.readReviewList);
		void list.now();
		const answer = (path: string, value: unknown) =>
			asked
				.splice(
					asked.findIndex((request) => request.path === path),
					1
				)[0]!
				.answer(value);
		answer('/api/review', { ok: true, data: { items: [], running: 0, queued: 0 } });
		await vi.advanceTimersByTimeAsync(100);
		answer('/api/jump-start', status(0, { reading: true }));
		await vi.advanceTimersByTimeAsync(4100);
		expect(asked.splice(0)).toHaveLength(2);
		list.stop();
		vi.useRealTimers();
	});

	it('is read sooner while the library is read or the profile is built', () => {
		const wait = (change: object) => {
			store.jumpStart.set(status(7, change).data as never);
			return review.reviewWait();
		};
		expect(wait({})).toBe(15_000);
		expect(wait({ reading: true })).toBe(4000);
		expect(wait({ phase: 'building' })).toBe(4000);
		expect(wait({ phase: 'ready' })).toBe(15_000);
	});
});
