import { describe, expect, it, vi } from 'vitest';
import {
	DEFAULT_FORMATS,
	formatBytes,
	formatClock,
	formatDay,
	formatDayKey,
	formatPrefs,
	formatDuration,
	formatEstimate,
	formatMonth,
	formatScore,
	formatSeconds,
	formatWhen,
	phrase
} from './format';

describe('formatting', () => {
	// A local moment, so the expectations hold in any time zone.
	const evening = new Date(2026, 11, 20, 18, 47).toISOString();
	const morning = new Date(2026, 11, 20, 6, 5).toISOString();

	it('moments in each date and time format, and nothing for none', () => {
		expect(formatWhen(evening)).toBe('Dec 20, 2026, 6:47 PM');
		expect(formatWhen(evening, { date: 'mdy', time: '24' })).toBe('Dec 20, 2026, 18:47');
		expect(formatWhen(evening, { date: 'dmy', time: '24' })).toBe('20 Dec 2026 18:47');
		expect(formatWhen(evening, { date: 'ymd', time: '24' })).toBe('2026-12-20 18:47');
		expect(formatWhen(morning, { date: 'ymd', time: '12' })).toBe('2026-12-20 6:05 AM');
		expect(formatClock(morning, { date: 'mdy', time: '24' })).toBe('06:05');
		expect(formatClock(morning)).toBe('6:05 AM');
		expect(formatWhen(null)).toBe('—');
		expect(formatWhen('not a date')).toBe('—');
		expect(formatClock(null)).toBe('—');
	});

	it('follows the formats the server wrote on the page', () => {
		const dataset: Record<string, string> = { timeFormat: '24', dateFormat: 'dmy' };
		vi.stubGlobal('document', { documentElement: { dataset } });
		try {
			expect(formatPrefs()).toEqual({ time: '24', date: 'dmy' });
			expect(formatWhen(evening)).toBe('20 Dec 2026 18:47');
			dataset.dateFormat = 'nonsense';
			expect(formatPrefs()).toEqual({ time: '24', date: 'mdy' });
		} finally {
			vi.unstubAllGlobals();
		}
		expect(formatPrefs()).toEqual(DEFAULT_FORMATS);
	});

	it('days, with the year only when it is another one (always in the ISO form)', () => {
		const now = new Date(2026, 10, 28, 12);
		const thisYear = new Date(2026, 10, 26, 12).toISOString();
		const lastYear = new Date(2025, 10, 26, 12).toISOString();
		expect(formatDay(thisYear, DEFAULT_FORMATS, now)).toBe('Nov 26');
		expect(formatDay(lastYear, DEFAULT_FORMATS, now)).toBe('Nov 26, 2025');
		expect(formatDay(thisYear, { date: 'dmy', time: '12' }, now)).toBe('26 Nov');
		expect(formatDay(thisYear, { date: 'ymd', time: '12' }, now)).toBe('2026-11-26');
		expect(formatDay(null)).toBe('—');
		expect(formatDay('not a date')).toBe('—');
		expect(formatDayKey('2026-12-14')).toBe('Dec 14');
		expect(formatDayKey('2026-12-14', { date: 'dmy', time: '12' }, { year: true })).toBe(
			'14 Dec 2026'
		);
		expect(formatDayKey('2026-12-14', { date: 'ymd', time: '12' })).toBe('2026-12-14');
	});

	it('months, given as "YYYY-MM"', () => {
		expect(formatMonth('2026-11', { date: 'mdy', time: '12' })).toBe('Nov 2026');
		expect(formatMonth('2026-01', { date: 'dmy', time: '12' })).toBe('Jan 2026');
		expect(formatMonth('2026-11', { date: 'ymd', time: '12' })).toBe('2026-11');
		expect(formatMonth('soon')).toBe('—');
	});

	it('gives another program’s text a capital, and leaves its ending alone', () => {
		expect(phrase('too few liked posters')).toBe('Too few liked posters');
		expect(phrase('the GPU process died.')).toBe('The GPU process died.');
		expect(phrase('  up to\n date ')).toBe('Up to date');
		expect(phrase('TMDB unreachable')).toBe('TMDB unreachable');
		expect(phrase('The file changed. Sync first.')).toBe('The file changed. Sync first.');
		expect(phrase('Not saved: Radarr refused the API key (HTTP 401)')).toBe(
			'Not saved: Radarr refused the API key (HTTP 401)'
		);
		expect(phrase('Loading…')).toBe('Loading…');
		expect(phrase('')).toBe('');
	});

	it.each([
		'pg_dump timed out after 3600 s',
		'poster.jpg of Heat is already in place',
		'eXistenZ has no TMDB ID',
		'Mr. Nobody has no TMDB ID',
		'Mamma Mia! has no TMDB ID',
		'2010 has no TMDB ID',
		'The library has not been synced yet.'
	])('keeps “%s” as the API wrote it', (text) => {
		expect(phrase(text)).toBe(text);
	});

	it('one length of time the same way wherever it is written', () => {
		expect(formatDuration('2026-11-24T12:00:00Z', '2026-11-24T12:03:00Z')).toBe('3 min');
		expect(formatSeconds(180)).toBe('3 min');
		expect(formatDuration('2026-11-24T12:00:00.000Z', '2026-11-24T12:00:02.400Z')).toBe('2.4 s');
		expect(formatSeconds(2.4)).toBe('2.4 s');
	});

	it('durations and estimates', () => {
		expect(formatDuration('2026-11-24T12:00:00Z', '2026-11-24T12:00:21Z')).toBe('21 s');
		expect(formatDuration('2026-11-24T12:00:00Z', '2026-11-24T12:02:05Z')).toBe('2 min 5 s');
		expect(formatDuration('2026-11-24T12:00:00Z', '2026-11-24T13:15:00Z')).toBe('1 h 15 min');
		expect(formatDuration('2026-11-24T12:00:00Z', '2026-11-24T14:00:00Z')).toBe('2 h');
		expect(formatDuration('2026-11-24T12:00:00Z', null)).toBe('—');
		expect(formatEstimate(20)).toBe('~1 min');
		expect(formatEstimate(2940)).toBe('~49 min');
		expect(formatEstimate(3600)).toBe('~1 h');
		expect(formatEstimate(4500)).toBe('~1 h 15 min');
	});

	it('sizes and scores', () => {
		expect(formatBytes(512)).toBe('512 B');
		expect(formatBytes(158_445)).toBe('154.7 KB');
		expect(formatBytes(62_000_000_000)).toBe('57.7 GB');
		expect(formatBytes(null)).toBe('—');
		expect(formatScore(0.884351)).toBe('0.884');
		expect(formatScore(null)).toBe('—');
	});
});
