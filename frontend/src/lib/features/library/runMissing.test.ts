import { describe, expect, it } from 'vitest';
import { RUN_MISSING_SCOPE, runsNote, runsQueuedMessage, syncLine } from './runMissing.ts';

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
		expect(runsQueuedMessage(3)).toBe('Runs queued: 3');
		expect(runsQueuedMessage(0)).toBe('Runs queued: 0');
	});

	it('names the batch job and its state', () => {
		expect(runsNote(job)).toBe('Runs: job 42 · Queued');
		expect(runsNote({ ...job, state: 'succeeded', result: {} })).toBe('Runs: job 42 · Done');
	});

	it('words the sync note the same way', () => {
		expect(syncLine(job)).toBe('Sync: job 42 · Queued');
		expect(syncLine({ ...job, state: 'running' })).toMatch(/^Sync: job 42 · /);
	});
});
