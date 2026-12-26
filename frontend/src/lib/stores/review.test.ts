import { get } from 'svelte/store';
import { describe, expect, it, vi } from 'vitest';

let resolveAnswer: (value: unknown) => void = () => {};
const GET = vi.fn((path: string) => {
	void path;
	return new Promise((resolve) => (resolveAnswer = resolve));
});
vi.mock('#lib/api/client.ts', () => ({
	api: { GET: (path: string) => GET(path) },
	call: (request: Promise<unknown>) => request
}));

const store = await import('./review');

describe('the number beside Review', () => {
	it('comes from the summary, and a run on its way makes the next read come sooner', async () => {
		const read = store.refreshPendingReviews();
		expect(GET).toHaveBeenLastCalledWith('/api/review/summary');
		resolveAnswer({ ok: true, data: { awaiting: 4, running: 0, queued: 2 } });
		await read;
		expect(get(store.pendingReviews)).toBe(4);
		expect(store.reviewWait()).toBe(4000);

		store.beginReviewRead()({ awaiting: 6, running: 0, queued: 0 });
		expect(get(store.pendingReviews)).toBe(6);
		expect(store.reviewWait()).toBe(15_000);
	});

	it('never steps back to an older answer, and a read that fails changes nothing', async () => {
		const older = store.beginReviewRead();
		const newer = store.beginReviewRead();
		newer({ awaiting: 8, running: 1, queued: 0 });
		older({ awaiting: 9, running: 0, queued: 0 });
		expect(get(store.pendingReviews)).toBe(8);
		expect(store.reviewWait()).toBe(4000);

		const read = store.refreshPendingReviews();
		resolveAnswer({ ok: false, message: 'no answer' });
		await read;
		expect(get(store.pendingReviews)).toBe(8);
	});
});
