import { describe, expect, it } from 'vitest';
import { jobLine } from '#lib/features/jobs/jobs.ts';
import { RUN_MISSING_SCOPE, runsQueuedMessage } from './runMissing.ts';

const job = {
	id: 42,
	state: 'queued' as const,
	progress: null,
	error: null,
	result: null,
	cancel_requested: false
};

describe('Run missing', () => {
	it('queues the needs-poster scope', () => {
		expect(RUN_MISSING_SCOPE).toBe('needs-poster');
	});

	it('says how many runs were queued', () => {
		expect(runsQueuedMessage(3, 5)).toBe('Runs queued: 3');
	});

	it('says plainly when nothing new was queued', () => {
		expect(runsQueuedMessage(0, 2)).toBe(
			'Runs queued: 0 · Reason: Every movie is already queued or running'
		);
		expect(runsQueuedMessage(0, 0)).toBe('Runs queued: 0 · Reason: No movie needs a run');
	});

	it('names the batch job and its state', () => {
		expect(jobLine('Runs', job)).toBe('Runs: Queued · Job 42');
		expect(jobLine('Runs', { ...job, state: 'succeeded', result: {} })).toBe(
			'Runs: Succeeded · Job 42'
		);
	});

	it('words the sync note the same way', () => {
		expect(jobLine('Sync', job)).toBe('Sync: Queued · Job 42');
		expect(jobLine('Sync', { ...job, state: 'running' })).toBe('Sync: Running · Job 42');
	});
});
