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
	RunType,
	ScheduleName,
	SourceCheck
} from '#lib/api/types.ts';
import { formatBytes, formatWhen } from '#lib/format.ts';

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

export type Tone = 'good' | 'info' | 'bad' | 'muted';

/** How wide the tabs' text fields are: one figure, so fields line up from card to card. */
export const ENTRY_WIDTH = 'min(100%, 420px)';
export const NUMBER_WIDTH = '96px';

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
			return { label: 'Checking…', tone: 'info' };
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

/** The line beside a service's status: when it was last checked. */
export function lastCheckLine(at: string | null | undefined): string {
	return `Last check: ${at ? formatWhen(at) : 'Never'}`;
}

/** What the form calls each service's key, and fanart.tv's optional second one. The API names
 *  the field by the same words when it refuses a key (`SECRET_LABELS` in
 *  `marquee/library/connections.py`); a backend test holds the two together. */
export const SECRET_LABELS: Record<ConnectionKind, string> = {
	radarr: 'API key',
	tmdb: 'Read access token',
	fanart: 'Project key'
};
export const PERSONAL_KEY_LABEL = 'Personal key';

/** Whether a service's key is stored, without saying which one: the form tells that. */
export function storedKeyLine(connection: Pick<Connection, 'key_set'>): string {
	return connection.key_set ? 'Stored' : 'Not set';
}

/** Which secret is stored, by its last characters when they are known. */
function storedLine(hint: string | null | undefined): string {
	return hint ? `Stored, ends in ${hint}` : 'Stored';
}

/** fanart.tv's optional personal key at rest: "Stored, ends in 7c8d" or "Not set". */
export function personalKeyLine(
	connection: Pick<Connection, 'personal_key_set' | 'personal_key_hint'>
): string {
	if (!connection.personal_key_set) return 'Not set';
	return storedLine(connection.personal_key_hint);
}

/** The personal key field's placeholder: which one is stored, or that it is optional. */
export function personalPlaceholder(
	connection: Pick<Connection, 'personal_key_set' | 'personal_key_hint'>
): string {
	if (!connection.personal_key_set) return 'Optional';
	return storedLine(connection.personal_key_hint);
}

/** The key field's placeholder in the edit form, which tells which key is stored:
 *  "Stored, ends in 4f2a". Empty when a key must be typed. Never the secret itself. */
export function keyPlaceholder(
	connection: Pick<Connection, 'key_set' | 'key_hint'>,
	needsKey: boolean
): string {
	if (needsKey || !connection.key_set) return '';
	return storedLine(connection.key_hint);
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
		return result.app_version ? `${label} · Version: ${result.app_version}` : label;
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
	'run_type',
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
	error: 'Logged: Failures',
	warning: 'Logged: Failures and warnings',
	info: 'Logged: Failures, warnings, jobs, and requests',
	debug: 'Logged: Everything, including each run step · Log growth: Fast'
};

/** The idle timeout in words: what 0 does, else the time. */
export function idleLine(seconds: number): string {
	if (seconds === 0) return 'Stops: A few seconds after each GPU job';
	return `Stops: After ${durationWords(seconds)} idle, freeing GPU memory`;
}

/** The memory limit in words: 0 is no limit. */
export function memoryLine(mib: number): string {
	if (mib === 0) return 'No limit';
	return 'When exceeded: Process replaced after the current GPU job';
}

/** 300 → "5 min", 90 → "90 s", 7200 → "2 h", 5400 → "90 min". */
export function durationWords(seconds: number): string {
	if (seconds % 3600 === 0) return `${seconds / 3600} h`;
	if (seconds % 60 === 0) return `${seconds / 60} min`;
	return `${seconds} s`;
}

export const RUN_TYPES: readonly { value: RunType; label: string }[] = [
	{ value: 'ranked', label: 'Ranked' },
	{ value: 'unranked', label: 'Unranked' }
];
export const RUN_TYPE_TIP =
	'Ranked: Posters are checked and ranked, and a top pick is named. ' +
	'Unranked: Every fetched poster is shown, grouped by design.';

export const POLICIES: readonly DeployPolicy[] = ['off', 'missing', 'all'];
export const POLICY_LABELS: Record<DeployPolicy, string> = {
	off: 'Off',
	missing: 'Missing',
	all: 'All'
};
export const POLICY_LINES: Record<DeployPolicy, string> = {
	off: 'Posters written: Only after an answer in Review',
	missing: 'Posters written: Top pick, if a movie has no poster or one written by this policy',
	all: 'Posters written: Top pick after every run, replacing your posters'
};

/** What the policy's row says while runs are unranked. */
export const POLICY_UNUSED = 'Not used: Unranked runs have no top pick';

export const SCHEDULE_LABELS: Record<ScheduleName, string> = {
	library_sync: 'Library sync',
	poster_recovery: 'Missing poster recovery',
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

/** What a number field out of its bounds says. */
export function boundsLine(key: keyof typeof NUMBER_BOUNDS): string {
	const { min, max } = NUMBER_BOUNDS[key];
	return `Allowed: Whole numbers, ${min} to ${max}`;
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

/** Why a pattern is refused, or `null`: the server's rules (`library/poster_name.py`),
 *  in the same order, so the page says why before Save. */
export function posterPatternProblem(pattern: string): string | null {
	if (pattern === '') return 'Name: Required';
	if (pattern.length > POSTER_PATTERN_MAX) return `${POSTER_PATTERN_MAX} characters maximum`;
	const found = [...new Set([...pattern].filter((c) => FORBIDDEN.includes(c)))].sort();
	if (found.length > 0) return `Not allowed in a file name: ${found.join(' ')}`;
	if ([...pattern].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127))
		return 'Not allowed: Control characters';
	if (pattern.split(POSTER_TOKEN).length > 2) return `${POSTER_TOKEN}: Once only`;
	if (/[{}]/.test(pattern.replace(POSTER_TOKEN, ''))) return `Braces: Only in ${POSTER_TOKEN}`;
	if (/^[. ]/.test(pattern)) return 'Not allowed at the start: Dot, space';
	if (/[. ]$/.test(pattern)) return 'Not allowed at the end: Dot, space';
	if (/\.(jpe?g|png|webp)$/i.test(pattern))
		return `Extension: Added automatically (${POSTER_EXTENSION})`;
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
	const facts = [
		...(recorded === null ? [] : [`Posters recorded: ${recorded}`]),
		...(example ? [`Example: ${example}`] : [])
	];
	return `Existing files are not renamed. Syncs and deploys use the new name only. ${facts.join(' · ')}`.trim();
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
	run_copies: 'Duplicate run files',
	run_slim: 'Large poster copies',
	run_folders: 'Orphaned run folders',
	thumbnails: 'Thumbnails',
	embeddings: 'Embeddings',
	leftovers: 'Leftover files',
	profiles: 'Old profile copies',
	residuals: 'Old learned correction files',
	deployed_backups: 'Deployed poster backups of retired movies',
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
	http: 'Connection to proxy: Not encrypted · HTTPS sites: Still encrypted',
	https: 'Connection to proxy: Encrypted, certificate checked'
};

const HOST_LABEL = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i;
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/;

/** Whether text is an IPv6 address, as far as the page can tell (the server decides). */
function looksIpv6(text: string): boolean {
	return text.includes(':') && /^[0-9a-f:.]+$/i.test(text) && text.split(':').length >= 3;
}

/** Why a host is not a host name or an IP address, in the server's order; null
 *  when it is one or is empty (the caller decides whether one is needed). */
export function hostProblem(host: string): string | null {
	const value = host.trim();
	if (value === '') return null;
	if (value.includes('://')) return 'Host only, without http:// or https://';
	if (/[\s/@?#]/.test(value)) return 'Host only, without a path, user, or spaces';
	const bare = value.replace(/^\[/, '').replace(/\]$/, '');
	if (IPV4.test(bare) || looksIpv6(bare)) return null;
	if (value.includes(':')) return 'Host only · Port: Separate field';
	if (value.length > 253 || !value.split('.').every((label) => HOST_LABEL.test(label))) {
		return 'Allowed: Host name (letters, digits, hyphens, dots) or IP address';
	}
	return null;
}

/** Why the ignored addresses are not a list of hosts; null when they are. */
export function ignoredProblem(text: string): string | null {
	if (text.length > 2000) return '2000 characters maximum';
	for (const item of text.split(',')) {
		const entry = item.trim();
		if (entry === '') continue;
		const host = entry.startsWith('*.') ? entry.slice(2) : entry;
		const problem = host === '' ? 'Host name required after *' : hostProblem(host);
		if (problem !== null) return `${entry}: ${problem}`;
	}
	return null;
}

/** Why a proxy username will not do; null when it will. */
export function usernameProblem(name: string): string | null {
	if (name.trim().length > 255) return '255 characters maximum';
	// eslint-disable-next-line no-control-regex
	if (/[:\u0000-\u001f\u007f]/.test(name)) return 'Not allowed: Colon, control characters';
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
	return state.hint ? `Stored, ends in ${state.hint}` : 'Stored';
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
		? 'Connected: TMDB reached through the proxy'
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
