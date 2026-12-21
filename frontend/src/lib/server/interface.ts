/** How a page looks and writes times, rendered by this server so the first paint is right.
 *
 *  The theme, time format, and date format are settings the API stores (the General tab's
 *  Interface card). For a page a signed-in browser asks for, this server reads them from
 *  the API with that browser's session and writes them on `<html>`: `data-theme` (the
 *  colours: `dark` or `light`), `data-theme-choice` (`auto` included: the page's inline
 *  script turns it into the system's before the first paint), `data-time-format`, and
 *  `data-date-format`. They are asked for each page this server sends (the app renders in
 *  the browser, so that is a first load or a reload), never kept: a script or another
 *  browser may change them at any time.
 *
 *  The theme also goes in a cookie (`marquee_theme`), for the one page that has no session
 *  to ask with: sign-in follows the cookie, and is dark without one. It holds only the theme
 *  word, so it is not HttpOnly: the Interface card updates it on a save.
 *
 *  Uses the global `fetch`, never SvelteKit's (which would forward the browser's cookies). */
import { apiUrl } from '#lib/server/env.ts';

export type ThemeChoice = 'dark' | 'light' | 'auto';
export interface InterfacePrefs {
	theme: ThemeChoice;
	time: '12' | '24';
	date: 'mdy' | 'dmy' | 'ymd';
}

export const THEME_COOKIE = 'marquee_theme';
export const DEFAULT_PREFS: InterfacePrefs = { theme: 'dark', time: '12', date: 'mdy' };
const TIMEOUT_MS = 5_000;
/** The `<html>` element app.html starts with; the whole tag is replaced. */
export const HTML_TAG = '<html lang="en" data-theme="dark">';

export function themeOf(value: unknown): ThemeChoice | null {
	return value === 'dark' || value === 'light' || value === 'auto' ? value : null;
}

/** The preferences in an API answer's `values`, each falling back to its default. */
export function prefsOf(values: Record<string, unknown> | undefined): InterfacePrefs {
	return {
		theme: themeOf(values?.theme) ?? DEFAULT_PREFS.theme,
		time: values?.time_format === '24' ? '24' : '12',
		date:
			values?.date_format === 'dmy' || values?.date_format === 'ymd' ? values.date_format : 'mdy'
	};
}

/** The stored preferences, asked of the API with `token` (none in developer mode); null
 *  when the API does not answer them. */
export async function storedPrefs(
	token: string | undefined,
	upstream: typeof fetch = fetch
): Promise<InterfacePrefs | null> {
	let response: Response;
	try {
		response = await upstream(`${apiUrl()}/api/settings`, {
			headers: {
				accept: 'application/json',
				...(token ? { authorization: `Bearer ${token}` } : {})
			},
			redirect: 'manual',
			signal: AbortSignal.timeout(TIMEOUT_MS)
		});
	} catch {
		return null;
	}
	if (response.status !== 200) {
		await response.body?.cancel();
		return null;
	}
	let body: { values?: Record<string, unknown> };
	try {
		body = await response.json();
	} catch {
		return null;
	}
	return prefsOf(body.values);
}

/** The `<html>` tag for these preferences. `auto` renders dark; the inline script in
 *  app.html switches to light before the first paint when the system asks for it. */
export function htmlTag(prefs: InterfacePrefs): string {
	const theme = prefs.theme === 'light' ? 'light' : 'dark';
	return (
		`<html lang="en" data-theme="${theme}" data-theme-choice="${prefs.theme}"` +
		` data-time-format="${prefs.time}" data-date-format="${prefs.date}">`
	);
}
