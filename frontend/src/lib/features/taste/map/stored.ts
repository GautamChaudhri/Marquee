/** What the taste map keeps in the browser: the view (2D or 3D) and the colour setting,
 *  under `marquee:taste-map`, checked whenever it is read. The camera is never kept. */
import { DEFAULT_SETTING, SETTINGS, type SettingKey } from './colour';

export const STORAGE_KEY = 'marquee:taste-map';

export interface Stored {
	view: '2d' | '3d';
	colour: SettingKey;
}

/** The stored choice, or 2D and genre for anything unknown, corrupt, or disabled now. */
export function parseStored(raw: string | null, disabled: ReadonlySet<SettingKey>): Stored {
	const fallback: Stored = { view: '2d', colour: DEFAULT_SETTING };
	if (!raw) return fallback;
	let value: unknown;
	try {
		value = JSON.parse(raw);
	} catch {
		return fallback;
	}
	if (!value || typeof value !== 'object') return fallback;
	const { view, colour } = value as Record<string, unknown>;
	const known = SETTINGS.some((s) => s.key === colour);
	return {
		view: view === '3d' ? '3d' : '2d',
		colour:
			known && !disabled.has(colour as SettingKey)
				? (colour as SettingKey)
				: disabled.has(DEFAULT_SETTING)
					? (SETTINGS.find((s) => !disabled.has(s.key))?.key ?? DEFAULT_SETTING)
					: DEFAULT_SETTING
	};
}

export function loadStored(disabled: ReadonlySet<SettingKey>): Stored {
	try {
		return parseStored(localStorage.getItem(STORAGE_KEY), disabled);
	} catch {
		return parseStored(null, disabled);
	}
}

export function saveStored(value: Stored): void {
	try {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
	} catch {
		// A browser that keeps nothing still draws the map.
	}
}
