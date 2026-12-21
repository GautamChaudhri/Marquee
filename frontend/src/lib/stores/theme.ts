/** The theme and the persisted UI stores. The owner's theme, time format, and date format
 *  are settings the API stores; the server writes them on <html> (`#lib/server/interface.ts`)
 *  and an inline script in app.html settles "Auto" before the first paint. These stores
 *  start from what the server wrote and keep <html> in step after a save. */
import { browser } from '$app/env';
import { api, call } from '#lib/api/client.ts';
import { persisted } from '#lib/stores/persisted.ts';
import { toast } from '#lib/stores/toast.ts';
import { derived, readable, writable } from 'svelte/store';

export type Theme = 'dark' | 'light';
export type ThemeChoice = Theme | 'auto';
export type LibraryPosterSize = 'small' | 'medium' | 'large';

const THEME_COOKIE = 'marquee_theme';

function initialChoice(): ThemeChoice {
	if (!browser) return 'dark';
	const value = document.documentElement.dataset.themeChoice;
	return value === 'light' || value === 'auto' ? value : 'dark';
}

/** The theme as stored: dark, light, or auto. */
export const themeChoice = writable<ThemeChoice>(initialChoice());

/** Whether the system asks for light colours, followed while the page is open. */
const systemLight = readable(false, (set) => {
	if (!browser || typeof matchMedia !== 'function') return;
	const query = matchMedia('(prefers-color-scheme: light)');
	set(query.matches);
	const changed = (event: MediaQueryListEvent) => set(event.matches);
	query.addEventListener('change', changed);
	return () => query.removeEventListener('change', changed);
});

/** The colours in use: the choice, with "auto" settled by the system. */
export const theme = derived([themeChoice, systemLight], ([choice, light]): Theme =>
	choice === 'auto' ? (light ? 'light' : 'dark') : choice
);

if (browser) {
	theme.subscribe((value) => (document.documentElement.dataset.theme = value));
}

/** Put saved preferences in effect on this page at once: the colours, the formats every
 *  date and time is written in (`#lib/format.ts` reads them off <html>), and the theme
 *  cookie the sign-in page follows. */
export function applyInterface(values: {
	theme: ThemeChoice;
	time_format: '12' | '24';
	date_format: 'mdy' | 'dmy' | 'ymd';
}): void {
	if (!browser) return;
	const root = document.documentElement.dataset;
	root.themeChoice = values.theme;
	root.timeFormat = values.time_format;
	root.dateFormat = values.date_format;
	const secure = location.protocol === 'https:' ? '; secure' : '';
	document.cookie = `${THEME_COOKIE}=${values.theme}; path=/; max-age=31536000; samesite=strict${secure}`;
	themeChoice.set(values.theme);
}

/** The top bar's button: save the other of light and dark as the theme. */
export async function toggleTheme(current: Theme): Promise<void> {
	const next: Theme = current === 'dark' ? 'light' : 'dark';
	const saved = await call(api.PUT('/api/settings', { body: { theme: next } }));
	if (!saved.ok) {
		toast(`Theme not saved: ${saved.message}`, 'bad');
		return;
	}
	applyInterface(saved.data.values);
}

export const sidebarCollapsed = persisted<boolean>('marquee:sidebarCollapsed', false);
export const filmMode = persisted<'list' | 'grid'>('marquee:filmMode', 'list');
export const televisionMode = persisted<'list' | 'grid'>('marquee:televisionMode', 'grid');
export const libraryPosterSize = persisted<LibraryPosterSize>(
	'marquee:libraryPosterSize',
	'medium'
);
