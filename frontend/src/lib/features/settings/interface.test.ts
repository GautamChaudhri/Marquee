import { describe, expect, it } from 'vitest';
import { dateOptions, THEME_OPTIONS, themeLine, timeExample } from './interface';

describe('the Interface card', () => {
	it('offers dark, light, and auto', () => {
		expect(THEME_OPTIONS.map((option) => option.label)).toEqual(['Dark', 'Light', 'Auto']);
	});

	it('says where Auto gets its theme, and nothing of the other two', () => {
		expect(themeLine('auto')).toBe('Source: Device setting');
		expect(themeLine('dark')).toBeNull();
		expect(themeLine('light')).toBeNull();
	});

	it("labels each date format with today's date written in it", () => {
		const today = new Date(2026, 11, 20, 18, 47);
		expect(dateOptions(today)).toEqual([
			{ value: 'mdy', label: 'Dec 20, 2026' },
			{ value: 'dmy', label: '20 Dec 2026' },
			{ value: 'ymd', label: '2026-12-20' }
		]);
		expect(timeExample('12', today)).toBe('Example: 6:47 PM');
		expect(timeExample('24', today)).toBe('Example: 18:47');
	});
});
