import { describe, expect, it } from 'vitest';
import type { AppSettings, Connection } from '#lib/api/types.ts';
import {
	AUTOMATION_KEYS,
	BACKUP_KEYS,
	boundsLine,
	changes,
	durationWords,
	GENERAL_KEYS,
	idleLine,
	memoryLine,
	clearedLine,
	intervalLabel,
	intervalOptions,
	insertToken,
	movieFileStem,
	nameChangeMessage,
	needsAllConfirm,
	needsNameConfirm,
	POLICY_LINES,
	posterExample,
	posterNameMode,
	posterPatternProblem,
	previewSummary,
	TABS,
	validNumber,
	canSave,
	formFingerprint,
	isDirty,
	keyRequired,
	needsAttention,
	resultLine,
	sameOrigin,
	keyPlaceholder,
	statusView,
	tabFromParam,
	hostProblem,
	ignoredProblem,
	isHttps,
	passwordNeeded,
	passwordPlaceholder,
	passwordSent,
	proxyAddress,
	proxyTestBody,
	proxyTestLine,
	proxyValid,
	usernameProblem,
	verifySent,
	type ConnectionForm
} from './settings';

function radarr(overrides: Partial<Connection> = {}): Connection {
	return {
		id: 1,
		kind: 'radarr',
		name: 'Radarr',
		address: 'http://radarr.test:7878',
		key_set: true,
		key_hint: '4f2a',
		personal_key_set: false,
		personal_key_hint: null,
		status: 'connected',
		detail: null,
		checked_at: '2026-12-15T10:00:00Z',
		app_version: '7.0.3',
		folders: [],
		env_ignored: false,
		verify_tls: true,
		...overrides
	};
}

describe('the tab in the address', () => {
	it('opens a known tab and falls back to General', () => {
		expect(tabFromParam('system')).toBe('system');
		expect(tabFromParam('connections')).toBe('connections');
		expect(tabFromParam('general')).toBe('general');
		expect(tabFromParam(null)).toBe('general');
		expect(tabFromParam('engine')).toBe('engine');
		expect(tabFromParam('advanced')).toBe('general');
		expect(tabFromParam('SYSTEM')).toBe('general');
	});
});

describe('a status in words', () => {
	it('gives each status a word and a tone', () => {
		expect(statusView('connected')).toEqual({ label: 'Connected', tone: 'good' });
		expect(statusView('unreachable')).toEqual({ label: 'Unreachable', tone: 'bad' });
		expect(statusView('key_refused')).toEqual({ label: 'Key refused', tone: 'bad' });
		expect(statusView('key_unreadable').tone).toBe('bad');
		expect(statusView('not_set')).toEqual({ label: 'Not set', tone: 'muted' });
		expect(statusView('checking')).toEqual({ label: 'Checking…', tone: 'info' });
	});

	it('shows only the last four characters of a secret', () => {
		const stored = { key_set: true, key_hint: '4f2a' };
		expect(keyPlaceholder(stored, false)).toBe('Stored, ends in 4f2a');
		expect(keyPlaceholder({ key_set: true, key_hint: null }, false)).toBe('Stored');
		// A key must be typed: no stored key, or the address moved elsewhere.
		expect(keyPlaceholder({ key_set: false, key_hint: null }, true)).toBe('');
		expect(keyPlaceholder(stored, true)).toBe('');
	});

	it('says a test result in one line', () => {
		expect(
			resultLine({ status: 'connected', detail: null, app_version: '7.0.3', folders: [] })
		).toBe('Connected · Version: 7.0.3');
		expect(
			resultLine({
				status: 'key_refused',
				detail: 'Radarr refused the API key (HTTP 401)',
				app_version: null,
				folders: null
			})
		).toBe('Radarr refused the API key (HTTP 401)');
	});
});

describe('save needs a passed test of the values in the form', () => {
	const form: ConnectionForm = { name: 'Radarr', address: 'http://radarr.test', key: 'k-1234' };

	it('is off until a test passes', () => {
		expect(canSave(form, null, { needsKey: true })).toBe(false);
		expect(canSave(form, formFingerprint(form), { needsKey: true })).toBe(true);
	});

	it('is off again after any field changes', () => {
		const passed = formFingerprint(form);
		expect(canSave({ ...form, address: 'http://other.test' }, passed, { needsKey: true })).toBe(
			false
		);
		expect(canSave({ ...form, key: 'k-12345' }, passed, { needsKey: true })).toBe(false);
		expect(canSave({ ...form, name: 'Home' }, passed, { needsKey: true })).toBe(false);
	});

	it('ignores spaces around the name and the address, not in the key', () => {
		const passed = formFingerprint(form);
		expect(canSave({ ...form, address: ' http://radarr.test ' }, passed, { needsKey: true })).toBe(
			true
		);
		expect(canSave({ ...form, key: ' k-1234' }, passed, { needsKey: true })).toBe(false);
	});

	it('needs a key only where none is stored', () => {
		const noKey = { ...form, key: '' };
		expect(canSave(noKey, formFingerprint(noKey), { needsKey: true })).toBe(false);
		expect(canSave(noKey, formFingerprint(noKey), { needsKey: false })).toBe(true);
	});

	it('knows when the form differs from what is stored', () => {
		const stored = radarr();
		const same = { name: 'Radarr', address: 'http://radarr.test:7878', key: '' };
		expect(isDirty(same, stored)).toBe(false);
		expect(isDirty({ ...same, key: 'x' }, stored)).toBe(true);
		expect(isDirty({ ...same, address: 'http://radarr.test' }, stored)).toBe(true);
	});
});

describe('the side menu mark', () => {
	it('marks Settings when a stored connection failed its last check', () => {
		expect(needsAttention([radarr()])).toBe(false);
		expect(needsAttention([radarr({ status: 'unreachable' })])).toBe(true);
		expect(needsAttention([radarr({ status: 'key_unreadable' })])).toBe(true);
		expect(needsAttention([radarr({ status: 'unchecked' })])).toBe(false);
		// A kind with nothing stored is a fresh install, not a failure.
		expect(needsAttention([radarr({ id: null, status: 'not_set' })])).toBe(false);
	});
});

describe('a stored key is reused only at its own address', () => {
	it('compares scheme, host, and port, not the path', () => {
		expect(sameOrigin('http://radarr.test:7878', 'http://radarr.test:7878/radarr')).toBe(true);
		expect(sameOrigin('http://radarr.test', 'http://radarr.test:80/')).toBe(true);
		expect(sameOrigin('http://radarr.test:7878', 'http://other.test:7878')).toBe(false);
		expect(sameOrigin('http://radarr.test:7878', 'http://radarr.test:7879')).toBe(false);
		expect(sameOrigin('http://radarr.test:7878', 'https://radarr.test:7878')).toBe(false);
		expect(sameOrigin('http://radarr.test', 'not an address')).toBe(false);
	});

	it('asks for the key again when the address moves', () => {
		const stored = radarr();
		const form = { name: 'Radarr', address: 'http://radarr.test:7878/radarr', key: '' };
		expect(keyRequired(form, stored)).toBe(false);
		expect(keyRequired({ ...form, address: 'http://other.test:7878' }, stored)).toBe(true);
		expect(keyRequired(form, { ...stored, key_set: false })).toBe(true);
		expect(keyRequired({ ...form, address: '' }, { ...stored, kind: 'tmdb', address: null })).toBe(
			false
		);
	});
});

describe('the Automation and Backups tabs', () => {
	const stored: AppSettings = {
		run_type: 'ranked',
		deploy_policy: 'off',
		run_new_movies: false,
		poster_file_name: 'poster',
		provider_fanart_enabled: true,
		provider_mediux_enabled: true,
		sync_interval_minutes: 360,
		poster_recovery_interval_hours: 24,
		db_backup_interval_hours: 24,
		db_backup_keep: 14,
		retention_interval_hours: 24,
		retention_days: 90,
		log_level: 'info',
		run_diagnostics: false,
		processor: 'auto',
		gpu_idle_seconds: 300,
		gpu_child_max_rss_mb: 4096,
		developer_mode: false,
		proxy_enabled: false,
		proxy_kind: 'http',
		proxy_host: '',
		proxy_port: 8080,
		proxy_username: '',
		proxy_ignored: '',
		proxy_bypass_local: true,
		theme: 'dark',
		time_format: '12',
		date_format: 'mdy'
	};

	it('opens each new tab from the address', () => {
		expect(tabFromParam('automation')).toBe('automation');
		expect(tabFromParam('backups')).toBe('backups');
		expect(TABS.map((tab) => tab.label)).toEqual([
			'General',
			'Connections',
			'Automation',
			'Engine',
			'Notifications',
			'Backups and storage',
			'System'
		]);
	});

	it('sends only the keys of its own tab that changed', () => {
		const form = { ...stored, deploy_policy: 'missing' as const, retention_days: 30 };
		expect(changes(stored, form, AUTOMATION_KEYS)).toEqual({ deploy_policy: 'missing' });
		expect(changes(stored, form, BACKUP_KEYS)).toEqual({ retention_days: 30 });
		expect(changes(stored, { ...stored }, AUTOMATION_KEYS)).toEqual({});
	});

	it('asks before a save turns the policy to All, and only then', () => {
		expect(needsAllConfirm(stored, { deploy_policy: 'all' })).toBe(true);
		expect(needsAllConfirm(stored, { deploy_policy: 'missing' })).toBe(false);
		expect(needsAllConfirm({ ...stored, deploy_policy: 'all' }, { deploy_policy: 'all' })).toBe(
			false
		);
		expect(needsAllConfirm(stored, { retention_days: 5 })).toBe(false);
	});

	it('names intervals in the units a reader expects', () => {
		expect(intervalLabel('library_sync', 0)).toBe('Off');
		expect(intervalLabel('library_sync', 60)).toBe('Every 1 h');
		expect(intervalLabel('library_sync', 90)).toBe('Every 90 min');
		expect(intervalLabel('poster_recovery', 24)).toBe('Every 24 h');
		expect(intervalLabel('db_backup', 24)).toBe('Every 24 h');
		expect(intervalLabel('db_backup', 48)).toBe('Every 2 days');
		expect(intervalLabel('retention', 168)).toBe('Every 7 days');
	});

	it('keeps a stored interval that is not a preset as one more choice', () => {
		expect(intervalOptions('retention', 24).map((o) => o.label)).toEqual([
			'Off',
			'Every 24 h',
			'Every 7 days'
		]);
		expect(intervalOptions('library_sync', 90).map((o) => o.value)).toEqual([
			0, 60, 90, 180, 360, 720, 1440
		]);
	});

	it('accepts whole numbers within bounds only', () => {
		expect(validNumber('db_backup_keep', 14)).toBe(true);
		expect(validNumber('db_backup_keep', 0)).toBe(false);
		expect(validNumber('db_backup_keep', 366)).toBe(false);
		expect(validNumber('retention_days', 2.5)).toBe(false);
		expect(validNumber('retention_days', null)).toBe(false);
	});

	it('sums up a retention preview, naming only rules that delete', () => {
		const rules = [
			{ rule: 'jobs', count: 4, bytes: 0, rows: 9 },
			{ rule: 'thumbnails', count: 2, bytes: 2048, rows: 0 },
			{ rule: 'deployed_backups', count: 1, bytes: 1024, rows: 0 },
			{ rule: 'runs', count: 0, bytes: 0, rows: 0 }
		];
		expect(previewSummary({ days: 90, rules, count: 7, bytes: 3072, kept: 0 })).toEqual({
			total: 'Deletes: 7 items · Frees: 3.0 KB',
			rules: ['Finished jobs: 4', 'Thumbnails: 2', 'Deployed poster backups of retired movies: 1']
		});
		expect(previewSummary({ days: 90, rules: [], count: 0, bytes: 0, kept: 0 }).total).toBe(
			'Nothing to delete'
		);
	});

	it('names what retention deletes in the words of the pages', () => {
		const rules = ['run_copies', 'residuals'].map((rule) => ({
			rule,
			count: 1,
			bytes: 0,
			rows: 0
		}));
		expect(previewSummary({ days: 90, rules, count: 2, bytes: 0, kept: 0 } as never).rules).toEqual(
			['Duplicate run files: 1', 'Old learned correction files: 1']
		);
	});

	it('words a clear with the button’s verb', () => {
		expect(clearedLine(1, 2048)).toBe('Cleared: 1 thumbnail, 2.0 KB');
		expect(POLICY_LINES.all).toContain('replacing your posters');
	});
});

describe('the poster file name', () => {
	const stored = { poster_file_name: 'poster' } as AppSettings;
	const FILE = 'Die Hard (1988) [Bluray-1080p].mkv';

	it('shows a stored pattern as one of three choices', () => {
		expect(posterNameMode('{filename}')).toBe('filename');
		expect(posterNameMode('poster')).toBe('poster');
		expect(posterNameMode('{filename}-poster')).toBe('custom');
		expect(posterNameMode('cover')).toBe('custom');
	});

	it.each([
		['', 'Name: Required'],
		['x'.repeat(101), '100 characters maximum'],
		['a/b', 'Not allowed in a file name: /'],
		['a\\b', 'Not allowed in a file name: \\'],
		['a<b>:', 'Not allowed in a file name: : < >'],
		['a\tb', 'Not allowed: Control characters'],
		['{filename}{filename}', '{filename}: Once only'],
		['{title}', 'Braces: Only in {filename}'],
		['.poster', 'Not allowed at the start: Dot, space'],
		['poster ', 'Not allowed at the end: Dot, space'],
		['poster.jpg', 'Extension: Added automatically (.jpg)'],
		['cover.PNG', 'Extension: Added automatically (.jpg)']
	])('refuses %j as the server does', (pattern, says) => {
		expect(posterPatternProblem(pattern)).toBe(says);
	});

	it('allows the presets and a pattern around the token', () => {
		for (const pattern of ['{filename}', 'poster', '{filename}-poster', 'x'.repeat(100)])
			expect(posterPatternProblem(pattern)).toBeNull();
	});

	it('builds the example from a real movie file, with .jpg added', () => {
		expect(posterExample('{filename}', FILE)).toBe('Die Hard (1988) [Bluray-1080p].jpg');
		expect(posterExample('{filename}-poster', FILE)).toBe(
			'Die Hard (1988) [Bluray-1080p]-poster.jpg'
		);
		expect(posterExample('poster', FILE)).toBe('poster.jpg');
		expect(posterExample('{filename}', null)).toBe('{filename}.jpg');
		expect(posterExample('poster.jpg', FILE)).toBeNull();
		expect(movieFileStem('Extras/Die Hard.2160p.mkv')).toBe('Die Hard.2160p');
	});

	it('inserts the token at the cursor, once', () => {
		expect(insertToken('-poster', 0)).toEqual({ value: '{filename}-poster', cursor: 10 });
		expect(insertToken('cover ', 6)).toEqual({ value: 'cover {filename}', cursor: 16 });
		expect(insertToken('{filename}', 3)).toEqual({ value: '{filename}', cursor: 3 });
	});

	it('asks before a changed name is saved while posters are recorded, and only then', () => {
		expect(needsNameConfirm(stored, { poster_file_name: '{filename}' }, 59)).toBe(true);
		expect(needsNameConfirm(stored, { poster_file_name: '{filename}' }, 0)).toBe(false);
		expect(needsNameConfirm(stored, { poster_file_name: '{filename}' }, null)).toBe(true);
		expect(needsNameConfirm(stored, { poster_file_name: 'poster' }, 59)).toBe(false);
		expect(needsNameConfirm(stored, { deploy_policy: 'all' }, 59)).toBe(false);
		expect(nameChangeMessage(59, 'Die Hard.jpg')).toBe(
			'Existing files are not renamed. Syncs and deploys use the new name only. ' +
				'Posters recorded: 59 · Example: Die Hard.jpg'
		);
		expect(nameChangeMessage(null, null)).toBe(
			'Existing files are not renamed. Syncs and deploys use the new name only.'
		);
	});
});

describe('fanart.tv and Mediux on the Connections tab', () => {
	it('names fanart.tv key a project key and says how its personal key stands', async () => {
		const { SECRET_LABELS, personalKeyLine, personalPlaceholder } = await import('./settings');
		expect(SECRET_LABELS.fanart).toBe('Project key');
		const none = { personal_key_set: false, personal_key_hint: null };
		const set = { personal_key_set: true, personal_key_hint: '7c8d' };
		expect(personalKeyLine(none)).toBe('Not set');
		expect(personalKeyLine(set)).toBe('Stored, ends in 7c8d');
		expect(personalPlaceholder(none)).toBe('Optional');
		expect(personalPlaceholder(set)).toBe('Stored, ends in 7c8d');
	});

	it('counts a typed or removed personal key as a change that needs a new test', async () => {
		const { formFingerprint, isDirty } = await import('./settings');
		const stored = radarr({ kind: 'fanart', name: 'fanart.tv', address: null });
		const form = { name: 'fanart.tv', address: '', key: '', personal: '', dropPersonal: false };
		expect(isDirty(form, stored)).toBe(false);
		expect(isDirty({ ...form, personal: 'abc' }, stored)).toBe(true);
		expect(isDirty({ ...form, dropPersonal: true }, stored)).toBe(true);
		expect(formFingerprint(form)).not.toBe(formFingerprint({ ...form, dropPersonal: true }));
	});
});

describe('the General tab', () => {
	it('says what an idle timeout of 0 does, else the time', () => {
		expect(idleLine(0)).toBe('Stops: A few seconds after each GPU job');
		expect(idleLine(300)).toBe('Stops: After 5 min idle, freeing GPU memory');
		expect(idleLine(45)).toContain('45 s');
		expect(idleLine(7200)).toContain('2 h');
	});

	it('says 0 is no memory limit', () => {
		expect(memoryLine(0)).toMatch(/^No limit/);
		expect(memoryLine(4096)).toBe('When exceeded: Process replaced after the current GPU job');
	});

	it('gives durations in the largest whole unit', () => {
		expect(durationWords(90)).toBe('90 s');
		expect(durationWords(5400)).toBe('90 min');
		expect(durationWords(86400)).toBe('24 h');
	});

	it('checks both GPU numbers against the server bounds', () => {
		expect(validNumber('gpu_idle_seconds', 0)).toBe(true);
		expect(validNumber('gpu_idle_seconds', 86401)).toBe(false);
		expect(validNumber('gpu_idle_seconds', 1.5)).toBe(false);
		expect(validNumber('gpu_child_max_rss_mb', 65536)).toBe(true);
		expect(validNumber('gpu_child_max_rss_mb', null)).toBe(false);
	});

	it('sends only the General keys that changed', () => {
		const stored = { log_level: 'info', run_diagnostics: false, gpu_idle_seconds: 300 };
		const form = { ...stored, log_level: 'debug', deploy_policy: 'all' };
		expect(changes(stored as never, form as never, GENERAL_KEYS)).toEqual({ log_level: 'debug' });
	});
});

describe("Radarr's certificate validation", () => {
	const form: ConnectionForm = { name: 'Radarr', address: 'https://radarr.test', key: '' };

	it('applies to an https address only', () => {
		expect(isHttps(' HTTPS://radarr.test ')).toBe(true);
		expect(isHttps('http://radarr.test')).toBe(false);
		expect(verifySent({ ...form, verifyTls: false })).toBe(false);
		expect(verifySent({ ...form, address: 'http://radarr.test', verifyTls: false })).toBe(true);
		expect(verifySent(form)).toBe(true);
	});

	it('counts as a change, and as a new test, when turned off', () => {
		const stored = radarr({ address: 'https://radarr.test' });
		expect(isDirty({ ...form, verifyTls: true }, stored)).toBe(false);
		expect(isDirty({ ...form, verifyTls: false }, stored)).toBe(true);
		expect(isDirty({ ...form, verifyTls: false }, { ...stored, verify_tls: false })).toBe(false);
		expect(formFingerprint({ ...form, verifyTls: false })).not.toBe(
			formFingerprint({ ...form, verifyTls: true })
		);
	});
});

describe('the outbound proxy', () => {
	const off = {
		run_type: 'ranked',
		deploy_policy: 'off',
		run_new_movies: false,
		poster_file_name: 'poster',
		provider_fanart_enabled: true,
		provider_mediux_enabled: true,
		sync_interval_minutes: 360,
		poster_recovery_interval_hours: 24,
		db_backup_interval_hours: 24,
		db_backup_keep: 14,
		retention_interval_hours: 24,
		retention_days: 90,
		log_level: 'info',
		run_diagnostics: false,
		processor: 'auto',
		gpu_idle_seconds: 300,
		gpu_child_max_rss_mb: 4096,
		developer_mode: false,
		proxy_enabled: false,
		proxy_kind: 'http',
		proxy_host: '',
		proxy_port: 8080,
		proxy_username: '',
		proxy_ignored: '',
		proxy_bypass_local: true,
		theme: 'dark',
		time_format: '12',
		date_format: 'mdy'
	} satisfies AppSettings;
	const on: AppSettings = { ...off, proxy_enabled: true, proxy_host: 'proxy.example.com' };
	const none = { typed: '', remove: false };

	it('checks the host as the server does', () => {
		expect(hostProblem('')).toBeNull();
		expect(hostProblem('proxy.example.com')).toBeNull();
		expect(hostProblem('10.0.0.2')).toBeNull();
		expect(hostProblem('[fd00::2]')).toBeNull();
		expect(hostProblem('fd00::2')).toBeNull();
		expect(hostProblem('http://proxy')).toContain('without http://');
		expect(hostProblem('proxy/x')).toContain('without a path');
		expect(hostProblem('proxy:8080')).toContain('Separate field');
		expect(hostProblem('pro_xy')).toContain('Host name');
	});

	it('checks the ignored list and the username', () => {
		expect(ignoredProblem('a.example, *.b.example, 10.0.0.2')).toBeNull();
		expect(ignoredProblem('a.example, *.')).toBe('*.: Host name required after *');
		expect(ignoredProblem('a b')).toContain('a b:');
		expect(usernameProblem('marquee')).toBeNull();
		expect(usernameProblem('a:b')).toContain('Colon');
	});

	it('binds a kept password to the address, kind, and port', () => {
		expect(proxyAddress(on)).toBe('http://proxy.example.com:8080');
		expect(proxyAddress({ ...on, proxy_host: 'FD00::2' })).toBe('http://[fd00::2]:8080');
		expect(passwordNeeded(on, on, true, none)).toBe(false);
		expect(passwordNeeded(on, { ...on, proxy_port: 3128 }, true, none)).toBe(true);
		expect(passwordNeeded(on, { ...on, proxy_kind: 'https' }, true, none)).toBe(true);
		expect(passwordNeeded(on, { ...on, proxy_port: 3128 }, false, none)).toBe(false);
		expect(
			passwordNeeded(on, { ...on, proxy_port: 3128 }, true, { typed: 'new', remove: false })
		).toBe(false);
		expect(passwordNeeded(on, { ...on, proxy_port: 3128 }, true, { typed: '', remove: true })).toBe(
			false
		);
	});

	it('sends the password only when it changes', () => {
		expect(passwordSent(none)).toBeNull();
		expect(passwordSent({ typed: 'new', remove: false })).toBe('new');
		expect(passwordSent({ typed: 'new', remove: true })).toBe('');
		expect(passwordPlaceholder({ set: false, hint: '' })).toBe('None');
		expect(passwordPlaceholder({ set: true, hint: '' })).toBe('Stored');
		expect(passwordPlaceholder({ set: true, hint: 'x9' })).toBe('Stored, ends in x9');
	});

	it('allows a save only with a host while on, and valid values', () => {
		expect(proxyValid(off, false)).toBe(true);
		expect(proxyValid({ ...off, proxy_enabled: true }, false)).toBe(false);
		expect(proxyValid(on, false)).toBe(true);
		expect(proxyValid(on, true)).toBe(false);
		expect(proxyValid({ ...on, proxy_port: 0 }, false)).toBe(false);
		expect(proxyValid({ ...on, proxy_ignored: '*.' }, false)).toBe(false);
	});

	it('tests what the form holds, and says how it went', () => {
		expect(proxyTestBody({ ...on, proxy_username: ' m ' }, none)).toEqual({
			kind: 'http',
			host: 'proxy.example.com',
			port: 8080,
			username: 'm',
			password: null
		});
		expect(proxyTestLine({ ok: true })).toBe('Connected: TMDB reached through the proxy');
		expect(proxyTestLine({ ok: false, detail: 'The proxy could not be reached' })).toBe(
			'Failed: The proxy could not be reached'
		);
	});
});

describe('a number field', () => {
	it('says what it allows, for every setting with bounds', () => {
		expect(boundsLine('db_backup_keep')).toBe('Allowed: Whole numbers, 1 to 365');
		expect(boundsLine('retention_days')).toBe('Allowed: Whole numbers, 1 to 3650');
		expect(boundsLine('gpu_idle_seconds')).toBe('Allowed: Whole numbers, 0 to 86400');
	});
});
