import { describe, expect, it, vi } from 'vitest';

vi.mock('#lib/server/env.ts', () => ({ apiUrl: () => 'http://api.test:8000' }));
const { htmlTag, prefsOf, storedPrefs } = await import('./interface');

function answering(status: number, body: unknown) {
	return vi.fn(async () => new Response(JSON.stringify(body), { status }));
}

describe("the page's preferences", () => {
	it('reads them from the API with the session, for every page', async () => {
		const upstream = answering(200, {
			values: { theme: 'light', time_format: '24', date_format: 'dmy', log_level: 'info' }
		});
		const prefs = await storedPrefs('mqs_token', upstream as never);
		expect(prefs).toEqual({ theme: 'light', time: '24', date: 'dmy' });
		const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
		expect(url).toBe('http://api.test:8000/api/settings');
		expect(init.headers).toEqual({ accept: 'application/json', authorization: 'Bearer mqs_token' });
		await storedPrefs('mqs_token', upstream as never);
		expect(upstream).toHaveBeenCalledTimes(2);
	});

	it('asks without a credential in developer mode, and gives null for no answer', async () => {
		const upstream = answering(401, { detail: 'no' });
		expect(await storedPrefs(undefined, upstream as never)).toBeNull();
		const [, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
		expect(init.headers).toEqual({ accept: 'application/json' });
		const failing = vi.fn(async () => {
			throw new TypeError('fetch failed');
		});
		expect(await storedPrefs('mqs_token', failing as never)).toBeNull();
	});

	it('falls back value by value, and writes only known words on <html>', () => {
		expect(prefsOf({ theme: '"><script>', time_format: 24, date_format: 'ymd' })).toEqual({
			theme: 'dark',
			time: '12',
			date: 'ymd'
		});
		expect(prefsOf(undefined)).toEqual({ theme: 'dark', time: '12', date: 'mdy' });
		expect(htmlTag({ theme: 'auto', time: '12', date: 'mdy' })).toBe(
			'<html lang="en" data-theme="dark" data-theme-choice="auto" data-time-format="12"' +
				' data-date-format="mdy">'
		);
	});
});
