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
	LogLevel,
	RetentionPreview,
	ScheduleName,
	SourceCheck
} from '#lib/api/types.ts';
import { formatBytes } from '#lib/format.ts';

export const TABS = [
	{ key: 'general', label: 'General' },
	{ key: 'connections', label: 'Connections' },
	{ key: 'automation', label: 'Automation' },
	{ key: 'engine', label: 'Engine' },
	{ key: 'notifications', label: 'Notifications' },
	{ key: 'backups', label: 'Backups and storage' },
	{ key: 'system', label: 'System' }
] as const;
export type SettingsTab = (typeof TABS)[number]['key'];
export const DEFAULT_TAB: SettingsTab = 'general';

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

/** Mediux's last check as its card shows it (it has no key, so no key states). */
export function sourceStatusView(status: SourceCheck['status'] | 'checking'): {
	label: string;
	tone: Tone;
} {
	return statusView(status);
}

/** What the secret is called on a kind's card. */
export function secretLabel(kind: ConnectionKind): string {
	if (kind === 'fanart') return 'Project key';
	return kind === 'radarr' ? 'API key' : 'Read access token';
}

/** fanart.tv's optional personal key at rest: "Set, ends in 7c8d" or "Not set". */
export function personalKeyLine(
	connection: Pick<Connection, 'personal_key_set' | 'personal_key_hint'>
): string {
	if (!connection.personal_key_set) return 'Not set';
	return connection.personal_key_hint ? `Set, ends in ${connection.personal_key_hint}` : 'Set';
}

/** The personal key field's placeholder: which one is stored, or that it is optional. */
export function personalPlaceholder(
	connection: Pick<Connection, 'personal_key_set' | 'personal_key_hint'>
): string {
	if (!connection.personal_key_set) return 'Optional';
	return connection.personal_key_hint
		? `Unchanged, ends in ${connection.personal_key_hint}`
		: 'Unchanged';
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
	/** fanart.tv only: a new personal key; empty keeps the stored one. */
	personal?: string;
	/** fanart.tv only: remove the stored personal key. */
	dropPersonal?: boolean;
	/** Radarr only: check its certificate (applies to an https address only). */
	verifyTls?: boolean;
}

/** Whether an address has a certificate to check: only https has. */
export function isHttps(address: string): boolean {
	return /^https:\/\//i.test(address.trim());
}

/** Radarr's certificate validation as the API takes it: what the switch says for an https
 *  address; for any other there is no certificate, so it is always on. */
export function verifySent(form: ConnectionForm): boolean {
	return isHttps(form.address) ? (form.verifyTls ?? true) : true;
}

/** A fingerprint of the form's values, to match a passed test with the values it tested.
 *  Held in memory only, and it holds the typed key, so it is never stored or shown. */
export function formFingerprint(form: ConnectionForm): string {
	return JSON.stringify([
		form.name.trim(),
		form.address.trim(),
		form.key,
		form.personal ?? '',
		form.dropPersonal ?? false,
		verifySent(form)
	]);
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
		(form.personal ?? '') !== '' ||
		(form.dropPersonal ?? false) ||
		form.name.trim() !== connection.name ||
		(connection.kind === 'radarr' &&
			(form.address.trim() !== (connection.address ?? '') ||
				verifySent(form) !== (connection.verify_tls ?? true)))
	);
}

/** A test's outcome in one line: "Connected" with the version, else the reason,
 *  which says by itself what the status word would. */
export function resultLine(result: ConnectionTestResult): string {
	const { label } = statusView(result.status);
	if (result.status === 'connected') {
		return result.app_version ? `${label}. Version: ${result.app_version}` : label;
	}
	return result.detail || label;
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
	'poster_file_name',
	'sync_interval_minutes',
	'poster_recovery_interval_hours',
	'db_backup_interval_hours',
	'retention_interval_hours'
] as const satisfies readonly (keyof AppSettings)[];
export const GENERAL_KEYS = [
	'theme',
	'time_format',
	'date_format',
	'log_level',
	'run_diagnostics',
	'gpu_idle_seconds',
	'gpu_child_max_rss_mb',
	'proxy_enabled',
	'proxy_kind',
	'proxy_host',
	'proxy_port',
	'proxy_username',
	'proxy_ignored',
	'proxy_bypass_local'
] as const satisfies readonly (keyof AppSettings)[];
export const BACKUP_KEYS = [
	'db_backup_keep',
	'retention_days'
] as const satisfies readonly (keyof AppSettings)[];
export type SettingKey = keyof AppSettings;

/** The bounds of the numbers typed on the page (the server holds the same ones). */
export const NUMBER_BOUNDS = {
	db_backup_keep: { min: 1, max: 365 },
	retention_days: { min: 1, max: 3650 },
	gpu_idle_seconds: { min: 0, max: 86400 },
	gpu_child_max_rss_mb: { min: 0, max: 65536 },
	proxy_port: { min: 1, max: 65535 }
} as const;

export const LOG_LEVELS: readonly { value: LogLevel; label: string }[] = [
	{ value: 'error', label: 'Error' },
	{ value: 'warning', label: 'Warning' },
	{ value: 'info', label: 'Info' },
	{ value: 'debug', label: 'Debug' }
];
/** What each level writes, one line under the choice. */
export const LOG_LEVEL_LINES: Record<LogLevel, string> = {
	error: 'Writes failures only.',
	warning: 'Writes failures and warnings.',
	info: 'Writes what each job and request did.',
	debug: 'Writes everything, including each step of a run. The log grows quickly.'
};

/** The idle timeout in words: what 0 does, else the time. */
export function idleLine(seconds: number): string {
	if (seconds === 0) return 'Stops after each GPU job, within a few seconds.';
	return `Stops after ${durationWords(seconds)} without a GPU job, freeing its GPU memory.`;
}

/** The memory limit in words: 0 is no limit. */
export function memoryLine(mib: number): string {
	if (mib === 0) return 'No limit: the process is kept however much memory it holds.';
	return 'Replaced after a GPU job once it holds more than this.';
}

/** 300 → "5 min", 90 → "90 s", 7200 → "2 h", 5400 → "90 min". */
export function durationWords(seconds: number): string {
	if (seconds % 3600 === 0) return `${seconds / 3600} h`;
	if (seconds % 60 === 0) return `${seconds / 60} min`;
	return `${seconds} s`;
}

export const POLICIES: readonly DeployPolicy[] = ['off', 'missing', 'all'];
export const POLICY_LABELS: Record<DeployPolicy, string> = {
	off: 'Off',
	missing: 'Missing',
	all: 'All'
};
export const POLICY_LINES: Record<DeployPolicy, string> = {
	off: 'Writes nothing until you answer in Review.',
	missing:
		'Writes the top pick only when a movie has no poster, or has one written by this policy.',
	all: 'Writes the top pick after every run, replacing your posters.'
};

export const SCHEDULE_LABELS: Record<ScheduleName, string> = {
	library_sync: 'Library sync',
	poster_recovery: 'Poster restoration',
	db_backup: 'Database backup',
	retention: 'Retention'
};

/** Each schedule's interval presets, in its setting's unit: minutes for the sync, hours for
 *  the other three. 0 is off. */
export const INTERVAL_PRESETS: Record<ScheduleName, readonly number[]> = {
	library_sync: [0, 60, 180, 360, 720, 1440],
	poster_recovery: [0, 6, 12, 24, 48, 168],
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

// ── The poster file name ──────────────────────────────────────────────────

/** The one token a pattern may hold: the movie file's name without its extension. */
export const POSTER_TOKEN = '{filename}';
export const POSTER_EXTENSION = '.jpg';
export const POSTER_PATTERN_MAX = 100;

export type PosterNameMode = 'filename' | 'poster' | 'custom';
export const POSTER_NAME_CHOICES: readonly { mode: PosterNameMode; label: string }[] = [
	{ mode: 'filename', label: 'Movie file name' },
	{ mode: 'poster', label: 'poster' },
	{ mode: 'custom', label: 'Custom' }
];
export const POSTER_PRESETS: Record<Exclude<PosterNameMode, 'custom'>, string> = {
	filename: POSTER_TOKEN,
	poster: 'poster'
};

/** Which choice a stored pattern shows as. */
export function posterNameMode(pattern: string): PosterNameMode {
	if (pattern === POSTER_TOKEN) return 'filename';
	if (pattern === 'poster') return 'poster';
	return 'custom';
}

const FORBIDDEN = '/\\:*?"<>|';

/** Why a pattern is refused, or `null`: the server's rules (`library/poster_name.py`), word
 *  for word, so the page says why before Save. */
export function posterPatternProblem(pattern: string): string | null {
	if (pattern === '') return 'Enter a name.';
	if (pattern.length > POSTER_PATTERN_MAX) return `At most ${POSTER_PATTERN_MAX} characters.`;
	const found = [...new Set([...pattern].filter((c) => FORBIDDEN.includes(c)))].sort();
	if (found.length > 0) return `Not allowed in a file name: ${found.join(' ')}`;
	if ([...pattern].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127))
		return 'Control characters are not allowed.';
	if (pattern.split(POSTER_TOKEN).length > 2) return `${POSTER_TOKEN} may appear once.`;
	if (/[{}]/.test(pattern.replace(POSTER_TOKEN, '')))
		return `Braces are allowed only as ${POSTER_TOKEN}.`;
	if (/^[. ]/.test(pattern)) return 'Must not start with a dot or a space.';
	if (/[. ]$/.test(pattern)) return 'Must not end with a dot or a space.';
	if (/\.(jpe?g|png|webp)$/i.test(pattern))
		return `Leave out the extension; ${POSTER_EXTENSION} is added.`;
	return null;
}

/** The movie file's name without its extension, from Radarr's relative path. */
export function movieFileStem(movieFile: string): string {
	const name = movieFile.split(/[\\/]/).pop() ?? movieFile;
	const dot = name.lastIndexOf('.');
	return dot > 0 ? name.slice(0, dot) : name;
}

/** The poster's name for one real movie, or `null` when the pattern is refused. Without an
 *  example movie the token is shown as it is. */
export function posterExample(pattern: string, movieFile: string | null): string | null {
	if (posterPatternProblem(pattern) !== null) return null;
	const stem = movieFile ? movieFileStem(movieFile) : POSTER_TOKEN;
	return `${pattern.replace(POSTER_TOKEN, stem)}${POSTER_EXTENSION}`;
}

/** `value` with the token put in at `at` (the cursor), unless it is there already. */
export function insertToken(value: string, at: number): { value: string; cursor: number } {
	if (value.includes(POSTER_TOKEN)) return { value, cursor: at };
	const position = Math.max(0, Math.min(at, value.length));
	return {
		value: value.slice(0, position) + POSTER_TOKEN + value.slice(position),
		cursor: position + POSTER_TOKEN.length
	};
}

/** A Save that changes the poster's name while posters are recorded asks first: the files
 *  already in the library keep their names. */
export function needsNameConfirm(
	stored: AppSettings,
	update: AppSettingsUpdate,
	recorded: number | null
): boolean {
	return (
		update.poster_file_name !== undefined &&
		update.poster_file_name !== stored.poster_file_name &&
		(recorded === null || recorded > 0)
	);
}

/** The confirmation's message for a changed poster name; `recorded` is `null` when the count
 *  could not be read. */
export function nameChangeMessage(recorded: number | null, example: string | null): string {
	const lines = [
		...(recorded === null ? [] : [`Posters recorded: ${recorded}.`]),
		'Files in the library are not renamed; the sync looks for, and a deploy writes, the new name from now on.'
	];
	if (example) lines.push(`New example: ${example}`);
	return lines.join(' ');
}

export const DUMP_KINDS: Record<BackupDump['kind'], string> = {
	scheduled: 'Scheduled',
	manual: 'Manual',
	'pre-restore': 'Pre-restore'
};

/** How many dumps the card lists before "Show all". */
export const DUMPS_SHOWN = 5;

export const RETENTION_RULES: Record<string, string> = {
	jobs: 'Finished jobs',
	runs: 'Old runs',
	run_copies: 'Stage folder copies',
	run_slim: 'Large poster copies',
	run_folders: 'Orphan run folders',
	thumbnails: 'Thumbnails',
	embeddings: 'Embeddings',
	leftovers: 'Leftover files',
	profiles: 'Old profile copies',
	residuals: 'Old residual files',
	deployed_backups: 'Retired movie backups',
	notifications: 'Old notifications'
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

// ── The outbound proxy (General tab, Network) ───────────────────────────────

export const PROXY_KINDS: readonly { value: AppSettings['proxy_kind']; label: string }[] = [
	{ value: 'http', label: 'HTTP' },
	{ value: 'https', label: 'HTTPS' }
];

export const PROXY_KIND_LINES: Record<AppSettings['proxy_kind'], string> = {
	http: 'The connection to the proxy is not encrypted. Secure sites stay encrypted through it.',
	https: 'The connection to the proxy is encrypted, and its certificate is checked.'
};

const HOST_LABEL = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i;
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/;

/** Whether text is an IPv6 address, as far as the page can tell (the server decides). */
function looksIpv6(text: string): boolean {
	return text.includes(':') && /^[0-9a-f:.]+$/i.test(text) && text.split(':').length >= 3;
}

/** Why a host is not a host name or an IP address, in the server's words and order; null
 *  when it is one or is empty (the caller decides whether one is needed). */
export function hostProblem(host: string): string | null {
	const value = host.trim();
	if (value === '') return null;
	if (value.includes('://')) return 'The host alone, without http:// or https://.';
	if (/[\s/@?#]/.test(value)) return 'The host alone, without a path, a user, or spaces.';
	const bare = value.replace(/^\[/, '').replace(/\]$/, '');
	if (IPV4.test(bare) || looksIpv6(bare)) return null;
	if (value.includes(':')) return 'The host alone: the port has its own box.';
	if (value.length > 253 || !value.split('.').every((label) => HOST_LABEL.test(label))) {
		return 'A host name (letters, digits, hyphens, and dots) or an IP address.';
	}
	return null;
}

/** Why the ignored addresses are not a list of hosts; null when they are. */
export function ignoredProblem(text: string): string | null {
	if (text.length > 2000) return 'At most 2000 characters.';
	for (const item of text.split(',')) {
		const entry = item.trim();
		if (entry === '') continue;
		const host = entry.startsWith('*.') ? entry.slice(2) : entry;
		const problem = host === '' ? 'A host after *.' : hostProblem(host);
		if (problem !== null) return `${entry}: ${problem}`;
	}
	return null;
}

/** Why a proxy username will not do; null when it will. */
export function usernameProblem(name: string): string | null {
	if (name.trim().length > 255) return 'At most 255 characters.';
	// eslint-disable-next-line no-control-regex
	if (/[:\u0000-\u001f\u007f]/.test(name)) return 'No colon and no control character.';
	return null;
}

/** The proxy address a kept password belongs to, as the server binds it. */
export function proxyAddress(
	values: Pick<AppSettings, 'proxy_kind' | 'proxy_host' | 'proxy_port'>
): string {
	const host = values.proxy_host.trim().toLowerCase().replace(/^\[/, '').replace(/\]$/, '');
	return `${values.proxy_kind}://${host.includes(':') ? `[${host}]` : host}:${values.proxy_port}`;
}

/** The password as the form holds it: a new one typed, or the kept one removed. */
export interface ProxyPasswordForm {
	typed: string;
	remove: boolean;
}

/** The password as `PUT /api/settings` takes it: null leaves the kept one, empty removes it. */
export function passwordSent(form: ProxyPasswordForm): string | null {
	if (form.remove) return '';
	return form.typed === '' ? null : form.typed;
}

/** A kept password is sent only to the address it was entered for: a move needs it again,
 *  or its removal. */
export function passwordNeeded(
	stored: AppSettings,
	values: AppSettings,
	kept: boolean,
	form: ProxyPasswordForm
): boolean {
	return (
		values.proxy_enabled &&
		kept &&
		!form.remove &&
		form.typed === '' &&
		proxyAddress(stored) !== proxyAddress(values)
	);
}

/** The password field's placeholder: what is kept, by its last characters when shown. */
export function passwordPlaceholder(state: { set: boolean; hint: string }): string {
	if (!state.set) return 'None';
	return state.hint ? `Stored, ending in ${state.hint}` : 'Stored';
}

/** Whether the Network card's values can be saved; the server checks again. */
export function proxyValid(values: AppSettings, needsPassword: boolean): boolean {
	if (values.proxy_enabled && values.proxy_host.trim() === '') return false;
	return (
		hostProblem(values.proxy_host) === null &&
		validNumber('proxy_port', values.proxy_port) &&
		usernameProblem(values.proxy_username) === null &&
		ignoredProblem(values.proxy_ignored) === null &&
		!needsPassword
	);
}

/** A proxy test's outcome in one line. */
export function proxyTestLine(result: { ok: boolean; detail?: string | null }): string {
	return result.ok
		? 'Connected: TMDB answered through the proxy.'
		: `Failed: ${result.detail ?? 'Unknown'}`;
}

/** What the test sends: the form's proxy, and its password (null: the kept one). */
export function proxyTestBody(values: AppSettings, password: ProxyPasswordForm) {
	return {
		kind: values.proxy_kind,
		host: values.proxy_host.trim(),
		port: values.proxy_port,
		username: values.proxy_username.trim() || null,
		password: passwordSent(password)
	};
}

/** A fingerprint of what a test tested, to clear its result once the form moves on. */
export function proxyFingerprint(values: AppSettings, password: ProxyPasswordForm): string {
	return JSON.stringify(proxyTestBody(values, password));
}
