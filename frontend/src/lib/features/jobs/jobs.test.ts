import { describe, expect, it } from 'vitest';
import {
	canCancel,
	canRetry,
	describeJob,
	detailHeadline,
	isFinal,
	KIND_NAMES,
	kindLabel,
	subjectLabel,
	workerLine
} from './jobs';

const base = { progress: null, error: null, result: null, cancel_requested: false };

describe('the worker badge', () => {
	it('gives the worker’s state, then its jobs as Label: value, and the whole line as its title', () => {
		expect(workerLine({ running: true, running_jobs: 1, queued: 5 }, false)).toEqual({
			label: 'Worker running',
			detail: 'Active: 1 · Queued: 5',
			title: 'Worker running · Active: 1 · Queued: 5'
		});
		expect(workerLine({ running: true, running_jobs: 0, queued: 1 }, false).title).toBe(
			'Worker running · Queued: 1'
		);
		expect(workerLine({ running: true, running_jobs: 0, queued: 0 }, false)).toEqual({
			label: 'Worker running',
			detail: '',
			title: 'Worker running'
		});
		expect(workerLine({ running: false, running_jobs: 0, queued: 2 }, false).title).toBe(
			'No worker · Queued: 2'
		);
		expect(workerLine(null, false).title).toBe('Worker…');
		expect(workerLine(null, true).title).toBe('Worker unknown');
	});
});

describe('jobs', () => {
	it('know which states are final', () => {
		expect(['succeeded', 'failed', 'cancelled'].every((s) => isFinal(s as never))).toBe(true);
		expect(['queued', 'running'].some((s) => isFinal(s as never))).toBe(false);
	});

	it('offer Cancel and Retry exactly where the API allows them', () => {
		expect(canCancel({ state: 'queued', cancel_requested: false })).toBe(true);
		expect(canCancel({ state: 'running', cancel_requested: false })).toBe(true);
		expect(canCancel({ state: 'running', cancel_requested: true })).toBe(false);
		expect(canCancel({ state: 'succeeded', cancel_requested: false })).toBe(false);
		expect(canRetry({ state: 'failed' })).toBe(true);
		expect(canRetry({ state: 'cancelled' })).toBe(true);
		expect(canRetry({ state: 'succeeded' })).toBe(false);
		expect(canRetry({ state: 'running' })).toBe(false);
	});

	it('describe a job in one line', () => {
		expect(describeJob({ ...base, state: 'queued' })).toBe('Queued');
		expect(describeJob({ ...base, state: 'running' })).toBe('Running');
		expect(
			describeJob({
				...base,
				state: 'running',
				progress: { current: 3, total: 10, message: 'ocr gate' }
			})
		).toBe('Running · 3/10 · ocr gate');
		expect(describeJob({ ...base, state: 'running', cancel_requested: true })).toBe('Stopping…');
		expect(describeJob({ ...base, state: 'succeeded', result: { outcome: 'written' } })).toBe(
			'Done'
		);
		expect(
			describeJob({ ...base, state: 'succeeded', result: { skipped: 'superseded by job 9' } })
		).toBe('Done · skipped: superseded by job 9');
		expect(describeJob({ ...base, state: 'succeeded', result: { skipped: false } })).toBe('Done');
		expect(describeJob({ ...base, state: 'failed', error: 'timed out after 600 s' })).toBe(
			'Failed · timed out after 600 s'
		);
		expect(describeJob({ ...base, state: 'cancelled' })).toBe('Canceled');
	});

	it('only returns a detail headline when it adds info beyond the state badge', () => {
		expect(detailHeadline({ ...base, state: 'failed', error: 'timed out' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'queued' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'succeeded' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'cancelled' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'running', cancel_requested: true })).toBe('Stopping…');
		expect(
			detailHeadline({
				...base,
				state: 'running',
				progress: { current: 3, total: 10, message: 'ocr gate' }
			})
		).toBe('3/10 · ocr gate');
		expect(
			detailHeadline({ ...base, state: 'succeeded', result: { skipped: 'superseded by job 9' } })
		).toBe('Skipped: superseded by job 9');
	});

	it('name the kinds', () => {
		expect(kindLabel('library_sync')).toBe('Library sync');
		expect(kindLabel('poster_restore')).toBe('Restore');
		expect(kindLabel('poster_run_masked')).toBe('Blind run');
		expect(KIND_NAMES).toContain('poster_run_masked');
		expect(kindLabel('db_backup')).toBe('Database backup');
		expect(kindLabel('retention')).toBe('Retention');
		expect(KIND_NAMES).toEqual(expect.arrayContaining(['db_backup', 'retention']));
		expect(kindLabel('taste_map')).toBe('Taste map');
		expect(KIND_NAMES).toContain('taste_map');
		expect(kindLabel('something_new')).toBe('something new');
	});

	it('names the movie a job is about', () => {
		expect(subjectLabel({ movie_id: 1, title: 'Heat', year: 1995 })).toBe('Heat (1995)');
		expect(subjectLabel({ movie_id: 2, title: 'Untitled', year: null })).toBe('Untitled');
		expect(subjectLabel(null)).toBeNull();
		expect(subjectLabel(undefined)).toBeNull();
	});
});
