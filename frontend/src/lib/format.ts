/** How dates, sizes, and scores read on the pages. Every date and time a page shows is
 *  written here, in the owner's time and date formats (the General tab's Interface card). */

export type TimeFormat = '12' | '24';
export type DateFormat = 'mdy' | 'dmy' | 'ymd';
export interface FormatPrefs {
	time: TimeFormat;
	date: DateFormat;
}

/** What the pages showed before the formats could be chosen. */
export const DEFAULT_FORMATS: FormatPrefs = { time: '12', date: 'mdy' };

/** The formats in effect: the ones the server wrote on `<html>` (and the Interface card
 *  updates on a save), else the defaults. */
export function formatPrefs(): FormatPrefs {
	if (typeof document === 'undefined') return DEFAULT_FORMATS;
	const { timeFormat, dateFormat } = document.documentElement.dataset;
	return {
		time: timeFormat === '24' ? '24' : '12',
		date: dateFormat === 'dmy' || dateFormat === 'ymd' ? dateFormat : 'mdy'
	};
}

function parsed(iso: string | null | undefined): Date | null {
	if (!iso) return null;
	const date = new Date(iso);
	return Number.isNaN(date.getTime()) ? null : date;
}

function pad(value: number): string {
	return String(value).padStart(2, '0');
}

/** A calendar date in the chosen format, in `timeZone` (the reader's own by default):
 *  "Dec 20, 2026", "20 Dec 2026", or "2026-12-20". Without the year, the first two drop it
 *  ("Dec 20", "20 Dec"); the third always keeps it. */
export function formatDate(
	date: Date,
	prefs: FormatPrefs = formatPrefs(),
	options: { year?: boolean; timeZone?: string } = {}
): string {
	const { year = true, timeZone } = options;
	if (prefs.date === 'ymd') {
		const parts = new Intl.DateTimeFormat('en-CA', {
			timeZone,
			year: 'numeric',
			month: '2-digit',
			day: '2-digit'
		}).formatToParts(date);
		const get = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
		return `${get('year')}-${get('month')}-${get('day')}`;
	}
	return date.toLocaleDateString(prefs.date === 'dmy' ? 'en-GB' : 'en-US', {
		timeZone,
		month: 'short',
		day: 'numeric',
		...(year ? { year: 'numeric' } : {})
	});
}

/** A time of day to the minute, in the chosen format: "6:47 PM" or "18:47". */
export function formatTime(date: Date, prefs: FormatPrefs = formatPrefs()): string {
	if (prefs.time === '24') {
		return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
	}
	return date.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', hour12: true });
}

/** A moment in the reader's own time zone, to the minute: "Dec 20, 2026, 6:47 PM",
 *  "20 Dec 2026 18:47", "2026-12-20 18:47". */
export function formatWhen(
	iso: string | null | undefined,
	prefs: FormatPrefs = formatPrefs()
): string {
	const date = parsed(iso);
	if (!date) return '—';
	const separator = prefs.date === 'mdy' ? ', ' : ' ';
	return `${formatDate(date, prefs)}${separator}${formatTime(date, prefs)}`;
}

/** The time of day a moment falls at, alone: "6:47 PM" or "18:47". */
export function formatClock(
	iso: string | null | undefined,
	prefs: FormatPrefs = formatPrefs()
): string {
	const date = parsed(iso);
	return date ? formatTime(date, prefs) : '—';
}

/** A text another program wrote (an error, a reason, a stage), as the pages show it: on one
 *  line, with a capital first letter when it begins with an ordinary word. A file, a command,
 *  or a title such as "poster.jpg", "pg_dump", or "eXistenZ" keeps its own letters, and the
 *  text ends as it was written. */
export function phrase(text: string): string {
	const line = text.trim().replace(/\s+/g, ' ');
	const [first = ''] = line.split(' ', 1);
	const ordinary = !/[_.\d]/.test(first) && !/\p{Lu}/u.test(first.slice(1));
	return ordinary ? line.charAt(0).toUpperCase() + line.slice(1) : line;
}

/** Seconds in words, the one way every page writes a duration: "0.3 s", "18 s", "3 min 40 s",
 *  "3 min", "2 h 5 min". */
export function formatSeconds(seconds: number | null | undefined): string {
	if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
		return '—';
	}
	if (seconds < 10) {
		const tenths = Math.round(seconds * 10) / 10;
		return tenths < 10 ? `${tenths} s` : '10 s';
	}
	const whole = Math.round(seconds);
	if (whole < 60) return `${whole} s`;
	const minutes = Math.floor(whole / 60);
	if (minutes < 60) return whole % 60 ? `${minutes} min ${whole % 60} s` : `${minutes} min`;
	const hours = Math.floor(minutes / 60);
	return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
}

/** How long something took, from two moments. */
export function formatDuration(
	start: string | null | undefined,
	end: string | null | undefined
): string {
	if (!start || !end) return '—';
	return formatSeconds((new Date(end).getTime() - new Date(start).getTime()) / 1000);
}

/** An approximate duration in whole minutes (rounded up), for batch and evaluation estimates. */
export function formatEstimate(seconds: number): string {
	const minutes = Math.max(1, Math.ceil(seconds / 60));
	if (minutes < 60) return `~${minutes} min`;
	const hours = Math.floor(minutes / 60);
	const remMin = minutes % 60;
	return remMin > 0 ? `~${hours} h ${remMin} min` : `~${hours} h`;
}

export function formatBytes(bytes: number | null | undefined): string {
	if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return '—';
	const units = ['B', 'KB', 'MB', 'GB', 'TB'];
	let value = bytes;
	let unit = 0;
	while (value >= 1024 && unit < units.length - 1) {
		value /= 1024;
		unit += 1;
	}
	return `${unit === 0 ? value : value.toFixed(1)} ${units[unit]}`;
}

export function formatScore(score: number | null | undefined): string {
	return score === null || score === undefined || !Number.isFinite(score) ? '—' : score.toFixed(3);
}

/** A day, short: "Nov 26", with the year only when it is not this one. */
export function formatDay(
	iso: string | null | undefined,
	prefs: FormatPrefs = formatPrefs(),
	now = new Date()
): string {
	const date = parsed(iso);
	if (!date) return '—';
	return formatDate(date, prefs, { year: date.getFullYear() !== now.getFullYear() });
}

/** A calendar month given as "YYYY-MM": "Nov 2026", or as it is where dates are written year
 *  first. */
export function formatMonth(month: string, prefs: FormatPrefs = formatPrefs()): string {
	const value = new Date(`${month}-01T12:00:00Z`);
	if (Number.isNaN(value.getTime())) return '—';
	if (prefs.date === 'ymd') return month;
	return value.toLocaleDateString('en-US', { timeZone: 'UTC', month: 'short', year: 'numeric' });
}

/** A calendar day given as "YYYY-MM-DD" (no time zone of its own), short like
 *  :func:`formatDay`; with `year`, always with its year. */
export function formatDayKey(
	day: string,
	prefs: FormatPrefs = formatPrefs(),
	options: { year?: boolean } = {}
): string {
	const [year, month, date] = day.split('-').map(Number);
	const value = new Date(Date.UTC(year, month - 1, date, 12));
	if (Number.isNaN(value.getTime())) return '—';
	return formatDate(value, prefs, { year: options.year ?? false, timeZone: 'UTC' });
}
