import { describe, expect, it } from 'vitest';
import {
	canCancel,
	canRetry,
	describeJob,
	detailHeadline,
	errorLine,
	eventLabel,
	eventMessage,
	isFinal,
	KIND_NAMES,
	kindLabel,
	progressStage,
	skipReason,
	stageName,
	subjectLabel
} from './jobs';

const base = { progress: null, error: null, result: null, cancel_requested: false };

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
				progress: { current: 3, total: 10, message: 'ocr start' }
			})
		).toBe('Running · 3 of 10 · Reading text');
		expect(stageName('neutral-order')).toBe('Neutral order');
		expect(describeJob({ ...base, state: 'running', cancel_requested: true })).toBe('Canceling');
		expect(describeJob({ ...base, state: 'succeeded', result: { outcome: 'written' } })).toBe(
			'Succeeded'
		);
		expect(
			describeJob({ ...base, state: 'succeeded', result: { skipped: 'Replaced by job 9' } })
		).toBe('Succeeded · Skipped: Replaced by job 9');
		expect(describeJob({ ...base, state: 'succeeded', result: { skipped: false } })).toBe(
			'Succeeded'
		);
		expect(describeJob({ ...base, state: 'failed', error: 'Timed out after 600 s' })).toBe(
			'Failed · Timed out after 600 s'
		);
		expect(describeJob({ ...base, state: 'cancelled' })).toBe('Canceled');
	});

	it('only returns a detail headline when it adds info beyond the state badge', () => {
		expect(detailHeadline({ ...base, state: 'failed', error: 'timed out' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'queued' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'succeeded' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'cancelled' })).toBeNull();
		expect(detailHeadline({ ...base, state: 'running', cancel_requested: true })).toBe('Canceling');
		expect(
			detailHeadline({
				...base,
				state: 'running',
				progress: { current: 3, total: 10, message: 'ocr start' }
			})
		).toBe('3 of 10 · Reading text');
		expect(
			detailHeadline({ ...base, state: 'succeeded', result: { skipped: 'Replaced by job 9' } })
		).toBe('Skipped: Replaced by job 9');
	});

	it('name a run’s stage plainly, and give any other progress its own words', () => {
		const at = (message: string) => progressStage({ current: null, total: null, message });
		expect(at('gate-style end')).toBe('Style');
		expect(at('sha256 start')).toBe('Duplicates');
		// Reading the posters' text is the one stage that also reports how far it is.
		expect(at('ocr progress')).toBe('Reading text');
		expect(at('Laying out the posters')).toBe('Laying out the posters');
		expect(at('Reading library posters')).toBe('Reading library posters');
		expect(progressStage(null)).toBe('');
	});

	it('say why one that ended well did nothing, wherever the reason is held', () => {
		expect(skipReason({ skipped: 'up to date' })).toBe('Up to date');
		expect(skipReason({ skipped: true, reason: 'A sync is running.' })).toBe('A sync is running.');
		expect(skipReason({ skipped: true, note: 'The policy is off' })).toBe('The policy is off');
		expect(skipReason({ skipped: true })).toBe('');
		expect(skipReason({ skipped: false, note: 'nothing' })).toBeNull();
		expect(skipReason(null)).toBeNull();
		expect(describeJob({ ...base, state: 'succeeded', result: { skipped: true } })).toBe(
			'Succeeded · Skipped'
		);
	});

	it.each([
		// Stored before the API's texts began with a capital.
		['another library sync is already running', 'Another library sync is already running'],
		['poster.jpg of Heat is already in place', 'poster.jpg of Heat is already in place']
	])('give “%s” the capital it needs after a lead-in, and no other', (stored, shown) => {
		expect(skipReason({ skipped: true, reason: stored })).toBe(shown);
		expect(errorLine({ state: 'queued', error: stored })).toBe(`Last attempt: ${shown}`);
	});

	it('call an error the last attempt’s while another one waits', () => {
		const error = 'The GPU process died';
		expect(errorLine({ state: 'failed', error })).toBe(error);
		expect(errorLine({ state: 'failed', error: 'the share is away' })).toBe('The share is away');
		expect(errorLine({ state: 'queued', error })).toBe('Last attempt: The GPU process died');
		expect(errorLine({ state: 'running', error })).toBe('Last attempt: The GPU process died');
		expect(errorLine({ state: 'queued', error: null })).toBeNull();
	});

	it('name their events, and what each recorded', () => {
		expect(eventLabel('retry_scheduled')).toBe('Retry scheduled');
		expect(eventLabel('cancel_requested')).toBe('Cancel requested');
		expect(eventLabel('cancelled')).toBe('Canceled');
		expect(eventMessage({ type: 'progress', message: 'ocr start' })).toBe('Reading text');
		expect(eventMessage({ type: 'failed', message: 'the share is away' })).toBe(
			'The share is away'
		);
		expect(eventMessage({ type: 'queued', message: null })).toBeNull();
	});

	it('name the kinds', () => {
		expect(kindLabel('library_sync')).toBe('Library sync');
		expect(kindLabel('poster_restore')).toBe('Restore');
		expect(kindLabel('poster_recovery')).toBe('Missing poster recovery');
		expect(KIND_NAMES).toContain('poster_recovery');
		expect(kindLabel('poster_run_masked')).toBe('Blind run');
		expect(KIND_NAMES).toContain('poster_run_masked');
		expect(kindLabel('db_backup')).toBe('Database backup');
		expect(kindLabel('retention')).toBe('Retention');
		expect(KIND_NAMES).toEqual(expect.arrayContaining(['db_backup', 'retention']));
		expect(kindLabel('taste_map')).toBe('Taste map');
		expect(KIND_NAMES).toContain('taste_map');
		expect(kindLabel('taste_seed')).toBe('Taste profile build');
		expect(kindLabel('poster_large')).toBe('Large poster copies');
		expect(kindLabel('something_new')).toBe('something new');
	});

	it('names the movie a job is about', () => {
		expect(subjectLabel({ movie_id: 1, title: 'Heat', year: 1995 })).toBe('Heat (1995)');
		expect(subjectLabel({ movie_id: 2, title: 'Untitled', year: null })).toBe('Untitled');
		expect(subjectLabel(null)).toBeNull();
		expect(subjectLabel(undefined)).toBeNull();
	});
});
