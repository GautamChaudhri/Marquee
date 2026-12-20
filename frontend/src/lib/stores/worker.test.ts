import { get } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let resolveAnswer: (value: unknown) => void = () => {};
vi.mock('#lib/api/client.ts', () => ({
	api: { GET: vi.fn(() => new Promise((resolve) => (resolveAnswer = resolve))) },
	call: (request: Promise<unknown>) => request
}));

const store = await import('./worker');
const info = (id: number) => ({ ok: true, data: { active: [{ id }] } });

describe('the worker store and a page that pairs reads', () => {
	beforeEach(() => store.worker.set({ info: null, unreachable: false }));

	it('reads through the registered page', async () => {
		const reader = vi.fn(async () => {});
		const remove = store.readWorkerThrough(reader);
		await store.readWorker();
		expect(reader).toHaveBeenCalledTimes(1);
		remove();
	});

	it('hands an answer that arrives after a page registered to that page, unshown', async () => {
		const pending = store.readWorker();
		const reader = vi.fn(async () => {});
		const remove = store.readWorkerThrough(reader);
		resolveAnswer(info(47));
		await pending;
		expect(reader).toHaveBeenCalledTimes(1);
		expect(get(store.worker).info).toBeNull();
		remove();
	});

	it('shows an answer alone when no page pairs reads', async () => {
		const pending = store.readWorker();
		resolveAnswer(info(48));
		await pending;
		expect(get(store.worker).info).toEqual({ active: [{ id: 48 }] });
	});

	it('says whether a read would still be shown', () => {
		const { seq } = store.beginWorkerRead();
		expect(store.canApplyWorkerRead(seq)).toBe(true);
		const newer = store.beginWorkerRead();
		store.applyWorkerRead(newer.seq, { ok: true, data: info(1).data } as never);
		expect(store.canApplyWorkerRead(seq)).toBe(false);
	});
});
