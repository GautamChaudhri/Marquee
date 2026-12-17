/** What the Settings page decides without the browser: which tab, a connection's status in
 *  words, the rule that a save needs a passed test of exactly the values in the form,
 *  whether the side menu marks Settings, and the Automation and Backups tabs' values. */
import type {
	AppSettings,
	AppSettingsUpdate,
	BackupDump,
	Connection,
	ConnectionKind,
	ConnectionStatus,
	ConnectionTestResult,
	DeployPolicy,
	RetentionPreview,
	ScheduleName
} from '#lib/api/types.ts';
import { formatBytes } from '#lib/format.ts';

export const TABS = [
	{ key: 'connections', label: 'Connections' },
	{ key: 'automation', label: 'Automation' },
	{ key: 'engine', label: 'Engine' },
	{ key: 'notifications', label: 'Notifications' },
	{ key: 'backups', label: 'Backups and storage' },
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

// ── Automation and Backups and storage ────────────────────────────────────

/** The settings each tab edits; a tab's Save sends only its own keys that changed. */
export const AUTOMATION_KEYS = [
	'deploy_policy',
	'run_new_movies',
	'sync_interval_minutes',
	'db_backup_interval_hours',
	'retention_interval_hours'
] as const satisfies readonly (keyof AppSettings)[];
export const BACKUP_KEYS = [
	'db_backup_keep',
	'retention_days'
] as const satisfies readonly (keyof AppSettings)[];
export type SettingKey = keyof AppSettings;

/** The bounds of the two numbers typed on the page (the server holds the same ones). */
export const NUMBER_BOUNDS = {
	db_backup_keep: { min: 1, max: 365 },
	retention_days: { min: 1, max: 3650 }
} as const;

export const POLICIES: readonly DeployPolicy[] = ['off', 'missing', 'all'];
export const POLICY_LABELS: Record<DeployPolicy, string> = {
	off: 'Off',
	missing: 'Missing',
	all: 'All'
};
export const POLICY_LINES: Record<DeployPolicy, string> = {
	off: 'No poster is written without an answer on the Review page.',
	missing: 'Writes the top pick only where a movie has no poster, or has one Marquee wrote.',
	all: 'Writes the top pick after every run, replacing posters chosen by the owner.'
};

export const SCHEDULE_LABELS: Record<ScheduleName, string> = {
	library_sync: 'Library sync',
	db_backup: 'Database backup',
	retention: 'Retention'
};

/** Each schedule's interval presets, in its setting's unit: minutes for the sync, hours for
 *  the other two. 0 is off. */
export const INTERVAL_PRESETS: Record<ScheduleName, readonly number[]> = {
	library_sync: [0, 60, 180, 360, 720, 1440],
	db_backup: [0, 12, 24, 48, 168],
	retention: [0, 24, 168]
};

/** An interval in words: "Off", "Every 6 h", "Every 2 days", "Every 90 min". */
export function intervalLabel(name: ScheduleName, value: number): string {
	if (value <= 0) return 'Off';
	const minutes = name === 'library_sync' ? value : value * 60;
	if (minutes % 60 !== 0) return `Every ${minutes} min`;
	const hours = minutes / 60;
	if (hours >= 48 && hours % 24 === 0) return `Every ${hours / 24} days`;
	return `Every ${hours} h`;
}

/** The select's choices: the presets, and a current value that is not one of them, so
 *  opening the page never changes it silently. */
export function intervalOptions(
	name: ScheduleName,
	current: number
): { value: number; label: string }[] {
	const values = INTERVAL_PRESETS[name].includes(current)
		? [...INTERVAL_PRESETS[name]]
		: [...INTERVAL_PRESETS[name], current].sort((a, b) => a - b);
	return values.map((value) => ({ value, label: intervalLabel(name, value) }));
}

/** The keys among `keys` whose form value differs from the stored one, with the form's value:
 *  exactly what a Save sends. */
export function changes(
	stored: AppSettings,
	form: AppSettings,
	keys: readonly SettingKey[]
): AppSettingsUpdate {
	const found: Record<string, unknown> = {};
	for (const key of keys) if (form[key] !== stored[key]) found[key] = form[key];
	return found as AppSettingsUpdate;
}

/** Whether a typed number is a whole number within its bounds. */
export function validNumber(key: keyof typeof NUMBER_BOUNDS, value: unknown): boolean {
	const { min, max } = NUMBER_BOUNDS[key];
	return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max;
}

/** A Save that turns the deploy policy to "All" asks first: from then on every run replaces
 *  posters the owner chose. */
export function needsAllConfirm(stored: AppSettings, update: AppSettingsUpdate): boolean {
	return update.deploy_policy === 'all' && stored.deploy_policy !== 'all';
}

export const DUMP_KINDS: Record<BackupDump['kind'], string> = {
	scheduled: 'Scheduled',
	manual: 'Manual',
	'pre-restore': 'Before a restore'
};

/** How many dumps the card lists before "Show all". */
export const DUMPS_SHOWN = 5;

export const RETENTION_RULES: Record<string, string> = {
	jobs: 'Finished jobs',
	runs: 'Old runs',
	run_copies: 'Stage folder copies',
	run_slim: 'Large poster copies',
	run_folders: 'Run folders with no run',
	thumbnails: 'Thumbnails',
	embeddings: 'Embeddings',
	leftovers: 'Leftover files',
	profiles: 'Old profile copies',
	residuals: 'Old residual files',
	notifications: 'Notifications sent over 30 days ago'
};

/** The preview's total in one line, and each rule that would delete something. */
export function previewSummary(preview: RetentionPreview): { total: string; rules: string[] } {
	if (preview.count === 0) return { total: 'Nothing to delete', rules: [] };
	const items = preview.count === 1 ? '1 item' : `${preview.count} items`;
	return {
		total: `Deletes: ${items} · Frees: ${formatBytes(preview.bytes)}`,
		rules: preview.rules
			.filter((rule) => rule.count > 0)
			.map((rule) => `${RETENTION_RULES[rule.rule] ?? rule.rule}: ${rule.count}`)
	};
}

/** The toast after "Clear": the same word as the button. */
export function clearedLine(count: number, bytes: number): string {
	const files = count === 1 ? '1 thumbnail' : `${count} thumbnails`;
	return `Cleared: ${files}, ${formatBytes(bytes)}`;
}
