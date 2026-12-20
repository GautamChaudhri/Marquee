import { describe, expect, it } from 'vitest';
import type { JobEvent } from '#lib/api/types.ts';
import { digestFeed, momentGaps } from './feed';

function event(id: number, jobId: number, type: JobEvent['type']): JobEvent {
	return { id, job_id: jobId, at: '2026-11-24T12:00:00Z', type, message: null, data: null };
}

describe('the event feed, as a hint', () => {
	it('names each shown job something happened to, once', () => {
		const digest = digestFeed(
			[
				event(1, 5, 'started'),
				event(2, 7, 'progress'),
				event(3, 5, 'succeeded'),
				event(4, 9, 'progress')
			],
			[5, 7, 8]
		);
		expect(digest).toEqual({ reread: [5, 7], listChanged: false });
	});

	it('says to read the list again when a job it does not show was queued or retried', () => {
		expect(digestFeed([event(1, 11, 'queued')], [5]).listChanged).toBe(true);
		expect(digestFeed([event(1, 11, 'retried')], [5]).listChanged).toBe(true);
		expect(digestFeed([event(1, 11, 'succeeded')], [5]).listChanged).toBe(false);
		expect(digestFeed([], [5])).toEqual({ reread: [], listChanged: false });
	});
});

describe('one moment for the worker and the rows', () => {
	const row = (id: number, state: string, job_class = 'gpu') => ({ id, state, job_class });

	it('finds a job the worker runs whose row is not running, and the reverse', () => {
		expect(momentGaps([{ id: 2 }], [row(1, 'succeeded'), row(2, 'queued')])).toEqual([2]);
		expect(momentGaps([], [row(3, 'running')])).toEqual([3]);
		expect(momentGaps([{ id: 4 }], [row(4, 'running'), row(5, 'queued')])).toEqual([]);
	});

	it('leaves out batches and jobs not shown', () => {
		expect(momentGaps([{ id: 9 }], [row(1, 'running', 'batch')])).toEqual([]);
	});
});
