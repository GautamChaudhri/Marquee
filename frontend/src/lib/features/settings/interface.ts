/** The General tab's Interface card: the theme and the formats every date and time is
 *  written in. */
import type { AppSettings } from '#lib/api/types.ts';
import { formatDate, formatTime, type DateFormat, type TimeFormat } from '#lib/format.ts';

export const THEME_OPTIONS: readonly { value: AppSettings['theme']; label: string }[] = [
	{ value: 'dark', label: 'Dark' },
	{ value: 'light', label: 'Light' },
	{ value: 'auto', label: 'Auto' }
];

export const THEME_LINES: Record<AppSettings['theme'], string> = {
	dark: 'Light text on dark surfaces.',
	light: 'Dark text on light surfaces.',
	auto: "Follows this device's light or dark setting."
};

export const TIME_OPTIONS: readonly { value: TimeFormat; label: string }[] = [
	{ value: '12', label: '12-hour' },
	{ value: '24', label: '24-hour' }
];

const DATE_FORMATS: readonly DateFormat[] = ['mdy', 'dmy', 'ymd'];

/** The three date formats, each labelled with `today` written in it. */
export function dateOptions(today: Date = new Date()): { value: DateFormat; label: string }[] {
	return DATE_FORMATS.map((date) => ({
		value: date,
		label: formatDate(today, { date, time: '12' })
	}));
}

/** A time of day in the chosen format, for the line under the time choice. */
export function timeExample(time: TimeFormat, now: Date = new Date()): string {
	return `Example: ${formatTime(now, { time, date: 'mdy' })}`;
}
