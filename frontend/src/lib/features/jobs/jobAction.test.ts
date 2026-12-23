import { afterEach, expect, it, vi } from 'vitest';
import type { Job } from '#lib/api/types.ts';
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
