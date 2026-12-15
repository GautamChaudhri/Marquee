/** What the Settings page decides without the browser: which tab, a connection's status in
 *  words, the rule that a save needs a passed test of exactly the values in the form, and
 *  whether the side menu marks Settings. */
import type {
	Connection,
	ConnectionKind,
	ConnectionStatus,
	ConnectionTestResult
} from '#lib/api/types.ts';

export const TABS = [
	{ key: 'connections', label: 'Connections' },
	{ key: 'system', label: 'System' }
] as const;
export type SettingsTab = (typeof TABS)[number]['key'];
export const DEFAULT_TAB: SettingsTab = 'connections';

/** The tab a `?tab=` value names; anything else is the default. */
export function tabFromParam(value: string | null): SettingsTab {
	return TABS.some((tab) => tab.key === value) ? (value as SettingsTab) : DEFAULT_TAB;
}

export type Tone = 'good' | 'bad' | 'muted';

/** A status as the card shows it: its word and its dot's colour. */
export function statusView(status: ConnectionStatus | 'checking'): { label: string; tone: Tone } {
	switch (status) {
		case 'connected':
			return { label: 'Connected', tone: 'good' };
		case 'unreachable':
			return { label: 'Unreachable', tone: 'bad' };
		case 'key_refused':
			return { label: 'Key refused', tone: 'bad' };
		case 'error':
			return { label: 'Error', tone: 'bad' };
		case 'key_unreadable':
			return { label: 'Key unreadable', tone: 'bad' };
		case 'checking':
			return { label: 'Checking', tone: 'muted' };
		case 'unchecked':
			return { label: 'Not checked', tone: 'muted' };
		case 'not_set':
			return { label: 'Not set', tone: 'muted' };
	}
}

export function folderWord(state: 'readable' | 'not_readable' | 'not_mapped'): string {
	return state === 'readable'
		? 'Readable'
		: state === 'not_readable'
			? 'Not readable'
			: 'Not mapped';
}

/** What the secret is called on a kind's card. */
export function secretLabel(kind: ConnectionKind): string {
	return kind === 'radarr' ? 'API key' : 'Read access token';
}

/** The key field's placeholder in the edit form, which tells which key is stored:
 *  "Unchanged, ends in 4f2a". Empty when a key must be typed. Never the secret itself. */
export function keyPlaceholder(
	connection: Pick<Connection, 'key_set' | 'key_hint'>,
	needsKey: boolean
): string {
	if (needsKey || !connection.key_set) return '';
	return connection.key_hint ? `Unchanged, ends in ${connection.key_hint}` : 'Unchanged';
}

/** The environment lines a kind no longer reads, named for the card's note. */
export function envNote(kind: ConnectionKind): string {
	return kind === 'radarr'
		? 'RADARR_URL and RADARR_API_KEY in .env are no longer read.'
		: 'TMDB_READ_ACCESS_TOKEN in .env is no longer read.';
}

/** The values in an edit form. `key` is what is typed; empty keeps a stored key. */
export interface ConnectionForm {
	name: string;
	address: string;
	key: string;
}

/** A fingerprint of the form's values, to match a passed test with the values it tested.
 *  Held in memory only, and it holds the typed key, so it is never stored or shown. */
export function formFingerprint(form: ConnectionForm): string {
	return JSON.stringify([form.name.trim(), form.address.trim(), form.key]);
}

/** Save is allowed only when a test passed for exactly the values now in the form. */
export function canSave(
	form: ConnectionForm,
	passed: string | null,
	options: { needsKey: boolean }
): boolean {
	if (passed === null || passed !== formFingerprint(form)) return false;
	if (options.needsKey && form.key === '') return false;
	return true;
}

/** Whether two addresses have the same scheme, host, and port (the path may differ). A
 *  stored key is sent only to the origin it was saved for, as the server rules. */
export function sameOrigin(first: string, second: string): boolean {
	try {
		const a = new URL(first.trim());
		const b = new URL(second.trim());
		return a.protocol === b.protocol && a.hostname === b.hostname && a.port === b.port;
	} catch {
		return false;
	}
}

/** Whether the key must be typed: none is stored, or Radarr's address now points at another
 *  scheme, host, or port than the one the stored key was saved for. */
export function keyRequired(
	form: ConnectionForm,
	connection: Pick<Connection, 'kind' | 'key_set' | 'address'>
): boolean {
	if (!connection.key_set) return true;
	if (connection.kind !== 'radarr') return false;
	return !sameOrigin(form.address, connection.address ?? '');
}

/** Whether the form differs from what is stored. */
export function isDirty(form: ConnectionForm, connection: Connection): boolean {
	return (
		form.key !== '' ||
		form.name.trim() !== connection.name ||
		(connection.kind === 'radarr' && form.address.trim() !== (connection.address ?? ''))
	);
}

/** A test's outcome in one line: the status word, then the version or the reason. */
export function resultLine(result: ConnectionTestResult): string {
	const { label } = statusView(result.status);
	if (result.status === 'connected') {
		return result.app_version ? `${label}. Version: ${result.app_version}` : label;
	}
	return result.detail ? `${label}: ${result.detail}` : label;
}

/** Whether the side menu marks Settings: a stored connection whose last check failed. */
export function needsAttention(items: Pick<Connection, 'id' | 'status'>[]): boolean {
	return items.some(
		(item) => item.id !== null && item.status !== 'connected' && item.status !== 'unchecked'
	);
}
