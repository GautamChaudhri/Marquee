import { describe, expect, it } from 'vitest';
import {
	formatBytes,
	formatDay,
	formatDuration,
	formatEstimate,
	formatScore,
	formatWhen
} from './format';

describe('formatting', () => {
	it('dates, and nothing for none', () => {
		expect(formatWhen('2026-11-24T12:00:00Z', 'en-GB')).toMatch(/24 Nov 2026/);
		expect(formatWhen(null)).toBe('—');
		expect(formatWhen('not a date')).toBe('—');
	});

	it('days, with the year only when it is another one', () => {
		const now = new Date('2026-11-28T12:00:00Z');
		expect(formatDay('2026-11-26T12:00:00Z', 'en-US', now)).toBe('Nov 26');
		expect(formatDay('2025-11-26T12:00:00Z', 'en-US', now)).toBe('Nov 26, 2025');
		expect(formatDay(null)).toBe('—');
		expect(formatDay('not a date')).toBe('—');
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
