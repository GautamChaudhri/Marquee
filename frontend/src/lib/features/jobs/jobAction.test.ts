import { afterEach, expect, it, vi } from 'vitest';
import type { Job } from '#lib/api/types.ts';
import { toasts } from '#lib/stores/toast.ts';
import { get } from 'svelte/store';
import { JobAction } from './jobAction.svelte';
import { followJob } from './jobs';

vi.mock('./jobs', async (original) => ({
	...(await original<typeof import('./jobs')>()),
	followJob: vi.fn(() => () => {})
}));

afterEach(() => vi.clearAllMocks());

const queued = { ok: true as const, data: { id: 7, state: 'queued' } as Job };

function held() {
	let answer: (value: typeof queued) => void = () => {};
	const action = new JobAction(() => new Promise((resolve) => (answer = resolve)), 'Sync');
	return { action, answer: () => answer(queued) };
}

it('follows the job it queued', async () => {
	const { action, answer } = held();
	const started = action.start();
	expect(action.active).toBe(true);
	answer();
	await started;
	expect(followJob).toHaveBeenCalledOnce();
	expect(action.job?.id).toBe(7);
});

it('says a refused request once, in its note, and clears it with the next press', async () => {
	toasts.set([]);
	let refused = true;
	const action = new JobAction(
		async () => (refused ? { ok: false as const, message: 'Radarr is not connected' } : queued),
		'Sync'
	);
	await action.start();
	expect(action.note).toBe('Not queued: Radarr is not connected');
	expect(get(toasts)).toEqual([]);
	expect(action.active).toBe(false);

	refused = false;
	await action.start();
	expect(action.note).toBeNull();
});

it('follows a job found under way without a request', async () => {
	const request = vi.fn(async () => queued);
	const action = new JobAction(request, 'Sync');
	action.follow(queued.data);
	expect(followJob).toHaveBeenCalledOnce();
	expect(action.active).toBe(true);
	expect(request).not.toHaveBeenCalled();
});

it('leaves out an answer that comes after it was stopped, and can start again', async () => {
	const { action, answer } = held();
	const started = action.start();
	action.stop();
	answer();
	await started;
	expect(followJob).not.toHaveBeenCalled();
	expect(action.job).toBeNull();
	expect(action.active).toBe(false);

	const again = action.start();
	answer();
	await again;
	expect(followJob).toHaveBeenCalledOnce();
});
