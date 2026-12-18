/** What the Notifications tab decides without the browser: the events' rows and words,
 *  what a save of the switches sends, when an address may be saved, and how a destination's
 *  state reads. The messages' own words come from the API (one sample an event). */
import type {
	NotificationEvent,
	NotificationEvents,
	NotificationEventsUpdate,
	NotificationTarget,
	NotificationTargetKind
} from '#lib/api/types.ts';
import { formatWhen } from '#lib/format.ts';

export interface EventRow {
	key: NotificationEvent;
	label: string;
	note?: string;
}

export const PROBLEM_ROWS: readonly EventRow[] = [
	{ key: 'failed_run', label: 'Failed run', note: 'One message per batch' },
	{ key: 'failed_write', label: 'Failed poster write' },
	{ key: 'failed_backup', label: 'Failed backup' },
	{ key: 'lost_connection', label: 'Lost connection', note: 'Radarr or TMDB' },
	{ key: 'worker_stopped', label: 'Worker stopped', note: 'After 5 minutes' }
];

export const ACTIVITY_ROWS: readonly EventRow[] = [
	{ key: 'ready_for_review', label: 'Ready for review', note: 'One message per batch' },
	{ key: 'policy_write', label: 'Poster written by the deploy policy' }
];

export const EVENT_KEYS: readonly NotificationEvent[] = [...PROBLEM_ROWS, ...ACTIVITY_ROWS].map(
	(row) => row.key
);

export function eventLabel(key: NotificationEvent): string {
	return [...PROBLEM_ROWS, ...ACTIVITY_ROWS].find((row) => row.key === key)?.label ?? key;
}

export const KIND_LABELS: Record<NotificationTargetKind, string> = {
	webhook: 'Webhook'
};

export const KIND_NOTES: Record<NotificationTargetKind, string> = {
	webhook: 'Sends each message as JSON to any address, such as Home Assistant.'
};

/** Shown on each card: the webhook has been proven only against a receiver on the
 *  development machine, and finishing it is deferred. */
export const KIND_STATUS: Record<NotificationTargetKind, string> = {
	webhook: 'Status: Untested with a real receiver. Deferred.'
};

export const KIND_PLACEHOLDERS: Record<NotificationTargetKind, string> = {
	webhook: 'https://…'
};

/** The switches a save sends: only those that differ from what is stored. */
export function eventChanges(
	stored: NotificationEvents,
	form: NotificationEvents
): NotificationEventsUpdate {
	const update: NotificationEventsUpdate = {};
	for (const key of EVENT_KEYS) if (form[key] !== stored[key]) update[key] = form[key];
	return update;
}

/** Save is allowed only after a delivered test of exactly the address in the field. */
export function canSaveAddress(typed: string, delivered: string | null): boolean {
	const address = typed.trim();
	return address !== '' && delivered === address;
}

export type TargetState = { label: string; tone: 'good' | 'bad' | 'muted' };

export function targetState(target: NotificationTarget): TargetState {
	if (!target.set) return { label: 'Not set', tone: 'muted' };
	if (!target.readable) return { label: 'Address unreadable', tone: 'bad' };
	return { label: 'On', tone: 'good' };
}

/** "Last message: <time> · <outcome>", or "Last message: None". */
export function lastLine(target: NotificationTarget): string {
	if (!target.last_at) return 'Last message: None';
	return `Last message: ${formatWhen(target.last_at)} · ${target.last_outcome ?? 'Unknown'}`;
}

/** The key-field placeholder: which address is stored, by its last four characters. */
export function addressPlaceholder(target: NotificationTarget): string {
	if (target.set && target.hint) return `Unchanged, ends in ${target.hint}`;
	return KIND_PLACEHOLDERS[target.kind];
}
