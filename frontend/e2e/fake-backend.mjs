// A small stand-in for the Marquee API, for the end-to-end tests only. It answers the routes
// the web app calls, in the shapes of frontend/openapi.json, and refuses any request that
// presents neither the test key nor a session made with it, as the real API does. Jobs
// created through it advance from queued to running to succeeded on their own; the jobs it
// starts with stay as they are.
//
// Test hooks under /__fake/ need no key: `health`, `last` (what the last /api request
// carried: which kind of credential and whether a cookie came through, never a value),
// `sessions` (how many sessions are signed in), and `reset` (which also puts the test key
// and the administrator account back; sessions survive it).
//
// The administrator account exists and setup is finished unless a reset says otherwise
// (`setup=fresh`: neither; `incomplete`: the account only; `updated`: set up before
// accounts existed, so no account).
import { createServer } from 'node:http';
import { crc32, deflateSync } from 'node:zlib';
import { fixtureImage, makePoints, mapAnswer, STALE } from './fake-map.mjs';

const PORT = Number(process.env.FAKE_API_PORT ?? 3199);
const KEY = process.env.FAKE_API_KEY ?? '';
if (!KEY) throw new Error('FAKE_API_KEY must be set');
const USERNAME = process.env.FAKE_USERNAME ?? 'owner';
const PASSWORD = process.env.FAKE_PASSWORD ?? '';
if (!PASSWORD) throw new Error('FAKE_PASSWORD must be set');

/** The administrator account (null until setup makes it) and when setup finished. */
let account = null;
let setupCompletedAt = null;
function resetAccount(mode) {
	const at = new Date(Date.parse('2026-11-20T09:30:00Z')).toISOString();
	account =
		mode === 'fresh' || mode === 'updated'
			? null
			: { username: USERNAME, password: PASSWORD, password_changed_at: at };
	setupCompletedAt = mode === 'fresh' || mode === 'incomplete' ? null : at;
}
resetAccount('complete');

/** The account's rules, as the API words them; null when the values pass. */
function accountProblem(username, password) {
	const name = typeof username === 'string' ? username.trim() : '';
	if (!name) return 'Username: Required';
	if ([...name].length > 64) return 'Username: 64 characters maximum';
	if (password === undefined) return null;
	if (typeof password !== 'string' || [...password].length < 8)
		return 'Password: 8 characters minimum';
	if ([...password].length > 256) return 'Password: 256 characters maximum';
	if (password.toLowerCase() === name.toLowerCase())
		return 'Password: Must differ from the username';
	return null;
}

// The key in effect (a regenerate replaces it until the next reset) and the signed-in
// sessions' tokens.
let apiKey = KEY;
const sessions = new Set();
const TOKEN_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
function randomToken(length = 43) {
	let out = '';
	for (let i = 0; i < length; i += 1) out += TOKEN_CHARS[Math.floor(Math.random() * 64)];
	return out;
}
/** The credential a request presented, as the real API reads it. */
function presented(req) {
	const auth = req.headers['authorization'] ?? '';
	if (auth.startsWith('Bearer ') && auth.slice(7).trim()) return auth.slice(7).trim();
	const header = req.headers['x-api-key'];
	return typeof header === 'string' && header.trim() ? header.trim() : null;
}
function credentialKind(value) {
	if (value === null) return 'none';
	if (value === apiKey) return 'key';
	if (sessions.has(value)) return 'session';
	return 'wrong';
}
const NO_STORE = { 'cache-control': 'no-store' };
/** The sign-in routes; true when it answered. */
function routeAuth(req, res, url, value) {
	const path = url.pathname;
	const kind = credentialKind(value);
	if (path === '/api/auth/sessions' && req.method === 'POST') {
		const { username, password } = req.body ?? {};
		if (typeof username !== 'string' || !username || typeof password !== 'string' || !password) {
			send(res, 422, { detail: [{ loc: ['body', 'password'], msg: 'Field required' }] });
		} else if (account === null) {
			send(res, 409, { detail: 'No account exists. Finish setup first.' });
		} else if (
			username.trim().toLowerCase() !== account.username.toLowerCase() ||
			password !== account.password
		) {
			send(res, 401, { detail: 'Invalid username or password' });
		} else {
			send(res, 201, newSession());
		}
		return true;
	}
	if (path === '/api/auth/state' && req.method === 'GET') {
		send(res, 200, {
			required: !state.appSettings.developer_mode,
			valid: kind === 'key' || kind === 'session',
			account_exists: account !== null,
			setup_complete: setupCompletedAt !== null
		});
		return true;
	}
	if (!path.startsWith('/api/auth/')) return false;
	if (kind !== 'key' && kind !== 'session') {
		send(res, 401, { detail: 'Missing or invalid API key' });
		return true;
	}
	if (path === '/api/auth/sessions/current' && req.method === 'DELETE') {
		sessions.delete(value);
		send(res, 204, null);
		return true;
	}
	if (path === '/api/auth/api-key' && req.method === 'GET') {
		send(res, 200, { key: apiKey }, NO_STORE);
		return true;
	}
	if (path === '/api/auth/api-key/regenerate' && req.method === 'POST') {
		apiKey = `regenerated-${randomToken(32)}`;
		for (const token of [...sessions]) if (token !== value) sessions.delete(token);
		send(res, 200, { key: apiKey }, NO_STORE);
		return true;
	}
	send(res, 404, { detail: 'Not Found' });
	return true;
}

/** The newest library sync, as `GET /api/system` reports it; null before the first. */
function lastSync() {
	const job = state.jobs.filter((j) => j.kind === 'library_sync').sort((a, b) => b.id - a.id)[0];
	if (!job) return null;
	const shown = publicJob(job);
	return {
		job_id: shown.id,
		state: shown.state,
		created_at: shown.created_at,
		started_at: shown.started_at,
		finished_at: shown.finished_at
	};
}

function newSession() {
	const token = `mqs_${randomToken()}`;
	sessions.add(token);
	return { token, expires_at: new Date(Date.now() + 30 * 86_400_000).toISOString() };
}

const SETUP_WORDS = {
	account: 'account',
	radarr: 'Radarr connection',
	library_folders: 'library folders',
	tmdb: 'TMDB connection'
};

/** Which of setup's four requirements are not met. */
function setupMissing() {
	const stored = (kind) => state.connections.some((c) => c.kind === kind && c.id !== null);
	const missing = [];
	if (account === null) missing.push('account');
	if (!stored('radarr')) missing.push('radarr');
	if (state.folders.source === 'none') missing.push('library_folders');
	if (!stored('tmdb')) missing.push('tmdb');
	return missing;
}

function setupState() {
	return {
		complete: setupCompletedAt !== null,
		completed_at: setupCompletedAt,
		missing: setupMissing()
	};
}

/** The setup and account routes; true when it answered. The credential checks that the
 *  real API makes before an account exists are made here. */
function routeSetup(req, res, url, value) {
	const path = url.pathname;
	const kind = credentialKind(value);
	const credentialed = kind === 'key' || kind === 'session';
	if (path === '/api/setup/checks' && req.method === 'GET') {
		send(res, 200, {
			checks: state.setupChecks,
			ready: state.setupChecks.every((c) => !c.blocking || c.state === 'passed')
		});
		return true;
	}
	if (path === '/api/setup/account' && req.method === 'POST') {
		if (account !== null) {
			send(res, 409, { detail: 'Account: Already exists' });
		} else if (setupCompletedAt !== null && !credentialed) {
			send(res, 401, {
				detail: 'Existing installation. Enter the API key.'
			});
		} else {
			const problem = accountProblem(req.body?.username, req.body?.password ?? '');
			if (problem) {
				send(res, 422, { detail: problem });
			} else {
				account = {
					username: req.body.username.trim(),
					password: req.body.password,
					password_changed_at: new Date().toISOString()
				};
				send(res, 201, newSession(), NO_STORE);
			}
		}
		return true;
	}
	if (path === '/api/setup/state' && req.method === 'GET') {
		send(res, 200, setupState());
		return true;
	}
	if (path === '/api/setup/complete' && req.method === 'POST') {
		const missing = setupMissing();
		if (missing.length) {
			const words = missing.map((m) => SETUP_WORDS[m]).join(', ');
			send(res, 409, { detail: `Missing: ${words[0].toUpperCase()}${words.slice(1)}` });
			return true;
		}
		setupCompletedAt ??= new Date().toISOString();
		send(res, 200, setupState());
		return true;
	}
	if (path === '/api/account' && (req.method === 'GET' || req.method === 'PUT')) {
		if (account === null) {
			send(res, 404, { detail: 'No account' });
			return true;
		}
		if (req.method === 'PUT') {
			const problem = accountProblem(req.body?.username);
			if (problem) return (send(res, 422, { detail: problem }), true);
			account.username = req.body.username.trim();
		}
		send(res, 200, {
			username: account.username,
			password_changed_at: account.password_changed_at
		});
		return true;
	}
	if (path === '/api/account/password' && req.method === 'PUT') {
		if (account === null) return (send(res, 404, { detail: 'No account' }), true);
		const { current_password: current, new_password: next } = req.body ?? {};
		if (current !== account.password) {
			send(res, 401, { detail: 'Current password: Invalid' });
			return true;
		}
		const problem = accountProblem(account.username, next);
		if (problem) return (send(res, 422, { detail: problem }), true);
		account.password = next;
		account.password_changed_at = new Date().toISOString();
		let signedOut = 0;
		for (const token of [...sessions])
			if (token !== value) {
				sessions.delete(token);
				signedOut += 1;
			}
		send(res, 200, { signed_out: signedOut });
		return true;
	}
	return false;
}

/** The Welcome page's system check rows: all passing, or the problems a reset asks for. */
function setupChecksState(mode) {
	const row = (name, state, line, blocking) => ({ name, state, line, blocking });
	if (mode === 'problems') {
		return [
			row('Database', 'passed', 'Connected', true),
			row('Worker', 'failed', 'Not running. Restart the Marquee container.', true),
			row('Model files', 'warning', 'Missing. Restart the Marquee container.', false),
			row('Processor', 'warning', 'Unknown until the worker starts', false),
			row('Library mount', 'warning', 'Not set. Step 2 sets the library folders.', false)
		];
	}
	return [
		row('Database', 'passed', 'Connected', true),
		row('Worker', 'passed', 'Running', true),
		row('Model files', 'passed', 'Present', false),
		row('Processor', 'passed', 'NVIDIA GPU (GeForce RTX 3070)', false),
		row('Library mount', 'passed', 'Readable', false)
	];
}

// A 2x3 grey PNG: the browser draws it scaled into each poster frame.
const IMAGE = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAFElEQVR4nGPMK6hgYGBgYmBgQFAAGawBXM4IhbAAAAAASUVORK5CYII=',
	'base64'
);
/** A plain PNG of the given size, as a run's large copy is: far taller than any window. */
function png(width, height) {
	const chunk = (type, data) => {
		const body = Buffer.concat([Buffer.from(type), data]);
		const out = Buffer.alloc(8 + data.length + 4);
		out.writeUInt32BE(data.length, 0);
		body.copy(out, 4);
		out.writeUInt32BE(crc32(body), 8 + data.length);
		return out;
	};
	const header = Buffer.alloc(13);
	header.writeUInt32BE(width, 0);
	header.writeUInt32BE(height, 4);
	header.set([8, 0, 0, 0, 0], 8); // 8-bit greyscale
	const row = Buffer.alloc(1 + width, 0x66);
	row[0] = 0;
	const pixels = Buffer.concat(Array.from({ length: height }, () => row));
	return Buffer.concat([
		Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
		chunk('IHDR', header),
		chunk('IDAT', deflateSync(pixels)),
		chunk('IEND', Buffer.alloc(0))
	]);
}
const LARGE_IMAGE = png(1000, 1500);
const NOW = Date.parse('2026-11-24T12:00:00Z');
const iso = (ms) => new Date(ms).toISOString();

function movieRow(id, title, year, extra = {}) {
	const sha = (id.toString(16).padStart(2, '0') + 'ab').repeat(16);
	return {
		id,
		radarr_id: id,
		tmdb_id: 1000 + id,
		imdb_id: `tt${String(id).padStart(7, '0')}`,
		title,
		sort_title: title.toLowerCase().replace(/^the /, ''),
		year,
		genres: ['Drama'],
		has_file: true,
		file_size_bytes: 20_000_000_000 + id,
		added_at: iso(NOW - id * 86_400_000),
		director: 'A. Director',
		production_companies: ['A Studio'],
		tagline: null,
		poster: {
			file_name: 'poster.jpg',
			sha256: sha,
			size_bytes: 500_000,
			origin: 'library',
			url: `/api/movies/${id}/poster`,
			version: sha.slice(0, 12)
		},
		poster_origin: 'library',
		poster_unranked: false,
		latest_run_id: null,
		awaiting_review: false,
		...extra
	};
}

function initialState() {
	const movies = [
		movieRow(1, 'Heat', 1995, { latest_run_id: 11, tagline: 'A Los Angeles crime saga.' }),
		movieRow(2, 'Alien', 1979),
		movieRow(3, 'Arrival', 2016),
		movieRow(4, 'Moon', 2009)
	];
	movies[1].poster.origin = 'marquee';
	movies[1].poster_origin = 'marquee';
	movies[3].poster = null;
	movies[3].poster_origin = null;
	for (let n = 5; n <= 60; n += 1)
		movies.push(movieRow(n, `Film ${String(n).padStart(2, '0')}`, 1950 + n));

	const candidates = [1, 2, 3, 4].map((rank) => ({
		id: 100 + rank,
		source_file: `c${rank}.jpg`,
		sha256: 'c'.repeat(63) + rank,
		stage_reached: 'ranked',
		gate_decision: 'pass',
		rejection_reason: null,
		rank,
		final_score: 0.9 - rank / 100,
		stack: `${rank}A`,
		is_pick: rank === 1,
		image_url: `/api/runs/11/candidates/${100 + rank}/image`,
		large_image_url: null,
		score_parts: null,
		group: 'ranked',
		reason: null
	}));
	candidates.push({
		...candidates[0],
		id: 105,
		source_file: 'x.jpg',
		rank: null,
		final_score: null,
		stack: null,
		is_pick: false,
		rejection_reason: 'text_heavy',
		gate_decision: 'reject',
		group: 'other_text',
		reason: 'Excess text'
	});
	const runs = {
		11: {
			id: 11,
			movie_id: 1,
			job_id: 21,
			run_type: 'ranked',
			state: 'completed',
			run_folder: '00000011-heat',
			engine_run_id: 'r11',
			engine_status: 'completed',
			scorer_name: 'weighted',
			ai_model: 'clip-vit-b-32',
			profile_sha256: 'e'.repeat(64),
			counts: {},
			stages: [],
			candidate_count: 5,
			ranked_count: 4,
			error: null,
			started_at: iso(NOW - 3_600_000),
			finished_at: iso(NOW - 3_580_000),
			blind: false,
			reviewed: false,
			candidates
		}
	};
	const deployments = [
		{
			id: 2,
			movie_id: 1,
			action: 'deploy',
			run_type: 'ranked',
			initiated_by: 'owner',
			run_id: 11,
			candidate_id: 102,
			source_file: 'c2.jpg',
			job_id: 23,
			file_name: 'poster.jpg',
			new_sha256: 'b'.repeat(64),
			new_size_bytes: 400_000,
			previous_sha256: 'a'.repeat(64),
			previous_origin: 'marquee',
			backup_file: 'posters/1/' + 'a'.repeat(64) + '.jpg',
			restores_deployment_id: null,
			created_at: iso(NOW - 1_800_000)
		},
		{
			id: 1,
			movie_id: 1,
			action: 'deploy',
			run_type: 'ranked',
			initiated_by: 'owner',
			run_id: 11,
			candidate_id: 101,
			source_file: 'c1.jpg',
			job_id: 22,
			file_name: 'poster.jpg',
			new_sha256: 'a'.repeat(64),
			new_size_bytes: 400_000,
			previous_sha256: 'f'.repeat(64),
			previous_origin: 'library',
			backup_file: 'posters/1/' + 'f'.repeat(64) + '.jpg',
			restores_deployment_id: null,
			created_at: iso(NOW - 2_400_000)
		},
		{
			// Alien's poster: the deploy policy wrote it (reset with deployedBy=owner to make it
			// the owner's choice instead).
			id: 3,
			movie_id: 2,
			action: 'deploy',
			run_type: 'ranked',
			initiated_by: 'policy',
			run_id: null,
			candidate_id: null,
			source_file: 'a1.jpg',
			job_id: 24,
			file_name: 'poster.jpg',
			new_sha256: 'd'.repeat(64),
			new_size_bytes: 410_000,
			previous_sha256: null,
			previous_origin: null,
			backup_file: null,
			restores_deployment_id: null,
			created_at: iso(NOW - 1_200_000)
		}
	];
	Object.assign(runs, reviewRuns());
	const jobs = [];
	const events = [];
	const state = {
		movies,
		runs,
		deployments,
		jobs,
		events,
		nextJob: 30,
		nextRun: 40,
		nextEvent: 1,
		last: {},
		// What the review routes keep: answers, exemplars, keys used, request bodies received,
		// and requests told to fail once.
		feedback: [],
		nextFeedback: 1,
		exemplars: seedExemplars(movies),
		nextExemplar: 1000,
		keys: {},
		received: {},
		failNext: {},
		systemProblems: false,
		evaluations: [],
		evaluationResults: {},
		residual: 'none',
		map: { mode: 'ready', count: 60 },
		// How many liked posters a rebuild needs (the real TASTE_SEEDING_MIN_POSTERS), and the
		// movies of map points the fake library does not have, by id.
		minLiked: 1,
		otherMovies: {},
		// Jump start: what the API stores (the state, the answer about the library's posters, the
		// batches it queued) and how many liked posters a first profile needs.
		/** How many answers the newest rebuild learned from. */
		taught: 0,
		jump: { state: 'off', handPicked: null, batches: [] },
		target: 30,
		// The connections: what is stored (never a key: the hint only), what the next test,
		// save, or check of a connection finds, and every answer the connection routes sent.
		connections: connectionsState('connected'),
		folders: foldersState('found'),
		connectionOutcome: 'connected',
		answered: {},
		// The Settings page's store: the values in effect, each schedule's next due time, the
		// database dumps, and the thumbnail cache's bytes.
		appSettings: { ...DEFAULT_SETTINGS },
		processorHost: 'gpu',
		// The proxy's stored password: its last characters and the address it belongs to.
		proxyPassword: null,
		// The Engine tab's values, and the ones the newest blind evaluation ran with.
		engineValues: structuredClone(DEFAULT_ENGINE),
		engineMeasured: structuredClone(DEFAULT_ENGINE),
		// The text profiles: the two built-ins, Title only active, and any made in a test.
		textProfiles: builtInTextProfiles(),
		textProfileSeq: 2,
		// Each movie's own text settings ({profile_id, extra_allowed}), the policy each run is
		// sorted with ({profile_id, extra}; Title only with no text when not set), and whether
		// a run can be re-sorted from its record (`?rerunRequired=1` says none can).
		movieText: {},
		runPolicy: {},
		rerunRequired: false,
		// The Notifications tab: the switches and the two destinations.
		notifyEvents: { ...DEFAULT_NOTIFY_EVENTS },
		notifyTargets: { webhook: null },
		// The System tab's health check: the last one, and how many reads until it ends.
		healthCheck: null,
		healthReadsLeft: 0,
		engineEvaluation: true,
		engineQueued: null,
		scheduleDue: {
			library_sync: iso(NOW + 2 * 3_600_000),
			poster_recovery: iso(NOW + 6 * 3_600_000),
			db_backup: iso(NOW + 10 * 3_600_000),
			retention: iso(NOW + 10 * 3_600_000)
		},
		dumps: fakeDumps(),
		thumbBytes: 6_000_000
	};
	const run = addJob(
		state,
		'poster_run',
		{ movie_id: 1 },
		{ state: 'succeeded', auto: false, finished: true }
	);
	run.result = {
		run_id: 11,
		counts: { downloaded: 12, ranked: 3 },
		stages: [
			{ stage: 'fetch', seconds: 1.7, survivors: 12 },
			{ stage: 'sha256', seconds: 0.01, survivors: 12 },
			{ stage: 'gate-resolution', seconds: 0, survivors: 12 },
			{ stage: 'style-features', seconds: 0.6, survivors: 12 },
			{ stage: 'gate-style', seconds: 0, survivors: 9 },
			{ stage: 'ocr', seconds: 4.8, survivors: 3 },
			{ stage: 'detail-features', seconds: 0.9, survivors: 3 },
			{ stage: 'rank', seconds: 0.01, survivors: 3 },
			{ stage: 'output', seconds: 0.3, survivors: 3 }
		]
	};
	addJob(
		state,
		'library_sync',
		{},
		{ state: 'failed', auto: false, error: 'Radarr answered HTTP 503' }
	);
	addJob(state, 'poster_run', { movie_id: 3 }, { state: 'queued', auto: false });
	return state;
}

// ── Settings store ────────────────────────────────────────────────────────

const DEFAULT_SETTINGS = {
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
const DEFAULT_NOTIFY_EVENTS = {
	failed_run: true,
	failed_write: true,
	failed_backup: true,
	lost_connection: true,
	worker_stopped: true,
	ready_for_review: false,
	policy_write: false
};
const NOTIFY_SAMPLES = {
	failed_run: {
		tone: 'problem',
		title: 'Run failed: Dune (2021)',
		body: 'Reason: TMDB did not answer'
	},
	failed_write: {
		tone: 'problem',
		title: 'Poster not deployed: Signs (2002)',
		body: 'Reason: The library share did not answer'
	},
	failed_backup: {
		tone: 'problem',
		title: 'Database backup failed',
		body: 'Last successful backup: 2026-12-15 17:42 UTC'
	},
	lost_connection: {
		tone: 'problem',
		title: 'Radarr: Unreachable',
		body: 'Since: 2026-12-15 17:42 UTC'
	},
	worker_stopped: {
		tone: 'problem',
		title: 'Worker: Stopped',
		body: 'Since: 2026-12-15 17:42 UTC · Queued: 2'
	},
	ready_for_review: {
		tone: 'info',
		title: 'Ready for review: 5 movies',
		body: 'Movies: Dune (2021), Signs (2002), Heat (1995), Arrival (2016), Sicario (2015)'
	},
	policy_write: {
		tone: 'info',
		title: 'Poster deployed: Heat (1995)',
		body: 'Deploy policy: Missing'
	}
};

function notifyInfo() {
	return {
		events: { ...state.notifyEvents },
		defaults: { ...DEFAULT_NOTIFY_EVENTS },
		targets: ['webhook'].map((kind) => {
			const t = state.notifyTargets[kind];
			return {
				kind,
				set: t !== null,
				hint: t ? t.address.slice(-4) : null,
				readable: t ? t.readable !== false : true,
				last_at: t ? t.last_at : null,
				last_outcome: t ? t.last_outcome : null
			};
		}),
		samples: NOTIFY_SAMPLES
	};
}

/** The server's shape check of an address; its words never repeat the address. */
function notifyAddressRefusal(kind, address) {
	if (!/^https?:\/\//.test(address)) return 'Address: Must start with http:// or https://';
	return null;
}

/** A test is delivered unless the address says "fail". */
function notifyDeliver(address) {
	return address.includes('fail')
		? { delivered: false, outcome: 'Refused (HTTP 404)' }
		: { delivered: true, outcome: 'Delivered' };
}

const HEALTH_ORDER = [
	['Python', 'Python'],
	['Settings', 'Settings'],
	['Data directory', 'Data folder'],
	['Backups', 'Poster backups'],
	['Core models', 'Model files'],
	['Style models', 'Style models'],
	['Model manifest', 'Model checksums'],
	['Taste profile', 'Taste profile'],
	['ONNX Runtime', 'Model inference'],
	['GPU', 'GPU'],
	['OCR', 'Text reader'],
	['CUDA kernel cache', 'CUDA kernel cache'],
	['Database', 'Database'],
	['Backup tools', 'Backup tools'],
	['Database dumps', 'Database backups'],
	['Worker', 'Worker'],
	['Media roots', 'Movie folders'],
	['TMDB', 'TMDB'],
	['Radarr', 'Radarr'],
	['Path mapping', 'Path mapping']
];
const GPU_CHECKS = new Set(['ONNX Runtime', 'GPU', 'OCR', 'CUDA kernel cache']);
const RANK = { failed: 0, warning: 1, not_checked: 2, waiting: 3, passed: 4 };

/** The health check as the API answers it: running until its reads run out, then done; the
 *  kernel cache warns, and without a worker the GPU rows are not checked. */
function healthView() {
	const check = state.healthCheck;
	if (!check) return null;
	const running = state.healthReadsLeft > 0;
	const workerUp = !state.systemProblems;
	const rows = HEALTH_ORDER.map(([key, name]) => {
		let rowState = 'passed';
		let line = null;
		if (key === 'Worker') {
			rowState = workerUp ? 'passed' : 'failed';
			line = workerUp ? null : 'Stopped · Runs, syncs, and backups: Paused';
		} else if (GPU_CHECKS.has(key) && !workerUp) {
			rowState = 'not_checked';
			line = 'Worker stopped';
		} else if (running) {
			rowState = 'waiting';
			line = GPU_CHECKS.has(key) ? `Job ${check.job}` : null;
		} else if (key === 'CUDA kernel cache') {
			rowState = 'warning';
			line = 'Near driver cache limit. Increase CUDA_CACHE_MAXSIZE to avoid slowdowns.';
		}
		return { check: key, name, state: rowState, line };
	}).sort((a, b) => RANK[a.state] - RANK[b.state]);
	return {
		id: check.id,
		started_at: check.started_at,
		finished_at: running ? null : check.started_at,
		running,
		rows,
		passed: rows.filter((r) => r.state === 'passed').length,
		total: rows.length
	};
}

function routeHealth(req, res, path, method) {
	if (path !== '/api/health/check') return null;
	if (method === 'GET') {
		const found = healthView();
		if (state.healthReadsLeft > 0) state.healthReadsLeft -= 1;
		return send(res, 200, { check: found });
	}
	if (method === 'POST') {
		if (state.healthCheck && state.healthReadsLeft > 0) return send(res, 200, healthView());
		const id = (state.healthCheck?.id ?? 0) + 1;
		state.healthCheck = { id, job: 900 + id, started_at: new Date().toISOString() };
		state.healthReadsLeft = 1;
		return send(res, 202, healthView());
	}
	return null;
}

function routeNotifications(req, res, path, method) {
	let m;
	if (path === '/api/notifications' && method === 'GET') return send(res, 200, notifyInfo());
	if (path === '/api/notifications/events' && method === 'PUT') {
		for (const [key, value] of Object.entries(req.body ?? {})) {
			if (!(key in DEFAULT_NOTIFY_EVENTS)) return send(res, 422, { detail: unknownField(key) });
			if (typeof value !== 'boolean')
				return send(res, 422, {
					detail: invalid(['body', key], 'bool_type', 'Input should be a valid boolean')
				});
		}
		Object.assign(state.notifyEvents, req.body);
		return send(res, 200, notifyInfo());
	}
	if ((m = path.match(/^\/api\/notifications\/targets\/(webhook)\/test$/)) && method === 'POST') {
		const typed = (req.body?.address ?? '').trim();
		const stored = state.notifyTargets[m[1]];
		if (!typed && !stored) return send(res, 409, { detail: 'Address not set' });
		const address = typed || stored.address;
		if (typed) {
			const refusal = notifyAddressRefusal(m[1], typed);
			if (refusal) return send(res, 422, { detail: refusal });
		}
		const outcome = notifyDeliver(address);
		if (!typed) {
			stored.last_at = new Date().toISOString();
			stored.last_outcome = outcome.outcome;
		}
		return send(res, 200, outcome);
	}
	if ((m = path.match(/^\/api\/notifications\/targets\/(webhook)$/))) {
		if (method === 'PUT') {
			const address = (req.body?.address ?? '').trim();
			const refusal = notifyAddressRefusal(m[1], address);
			if (refusal) return send(res, 422, { detail: refusal });
			state.notifyTargets[m[1]] = { address, last_at: null, last_outcome: null };
			return send(res, 200, notifyInfo());
		}
		if (method === 'DELETE') {
			if (!state.notifyTargets[m[1]]) return send(res, 404, { detail: 'Address not set' });
			state.notifyTargets[m[1]] = null;
			return send(res, 200, notifyInfo());
		}
	}
	return null;
}

const DEFAULT_ENGINE = {
	learned_correction: 'auto',
	weights: {
		knn_sim: 0.2,
		taste_typicality: 0.18,
		dino_knn: 0.03,
		aesthetic: 0.1,
		quality_artifacts: 0.1,
		sharpness: 0.06,
		title_colorfulness: 0.04,
		face_area: 0.19,
		text_residual: 0.14,
		official_family: 0.18,
		provenance: 0.04
	},
	min_width: 500,
	min_aesthetic: 4.5,
	min_aesthetic_rescued: 2,
	group_similarity: 0.88,
	small_copy_retry: true,
	second_read_rule: true,
	title_piece_rule: false
};
const ENGINE_BOUNDS = {
	min_width: [500, 2000],
	min_aesthetic: [0, 10],
	min_aesthetic_rescued: [0, 10],
	group_similarity: [0.8, 0.95]
};
const EVALUATION_FIGURES = { top_pick: 77, first_three: 109, first_five: 121, total: 147 };

function sameEngine(a, b) {
	return JSON.stringify(a) === JSON.stringify(b);
}

/** The Processor row as GET /api/settings/processor gives it. `state.processorHost`:
 *  `gpu` (a usable GeForce RTX 3070, the default), `cpu` (none found), or `unreported` (no
 *  worker has said yet). */
function processorInfo() {
	const host = state.processorHost;
	const gpu = host === 'gpu';
	const value = state.appSettings.processor;
	const choices = [
		{ value: 'auto', label: 'Automatic', available: true },
		{
			value: 'nvidia',
			label: gpu ? 'NVIDIA GPU (GeForce RTX 3070)' : 'NVIDIA GPU',
			available: gpu
		},
		{ value: 'cpu', label: 'CPU', available: true }
	];
	const reported = host !== 'unreported';
	const unusable = reported && value === 'nvidia' && !gpu;
	const backend = value === 'auto' ? (gpu ? 'nvidia' : 'cpu') : value;
	return {
		value,
		choices,
		effective: reported && !unusable ? choices.find((c) => c.value === backend).label : null,
		error: unusable ? 'No NVIDIA GPU found' : null,
		gpu_name: gpu ? 'GeForce RTX 3070' : null,
		reported,
		checked_at: reported ? iso(NOW) : null
	};
}

function engineInfo() {
	// An evaluation queued from the page measures the values it was queued with once it ends.
	const running = state.evaluations.map(publicEvaluation).some((e) => e.state === 'running');
	if (!running && state.engineQueued) {
		state.engineMeasured = state.engineQueued;
		state.engineQueued = null;
	}
	return {
		values: structuredClone(state.engineValues),
		defaults: structuredClone(DEFAULT_ENGINE),
		measured: state.engineEvaluation && sameEngine(state.engineValues, state.engineMeasured),
		evaluation: state.engineEvaluation ? { id: 5, figures: { ...EVALUATION_FIGURES } } : null,
		learned_correction: { answered: 3, needed: 25, in_use: false }
	};
}

const ENGINE_LABELS = {
	learned_correction: 'Learned correction',
	weights: 'Ranking weights',
	min_width: 'Minimum width',
	min_aesthetic: 'Minimum aesthetic score',
	min_aesthetic_rescued: 'Minimum aesthetic score, strong taste match',
	group_similarity: 'Design grouping',
	small_copy_retry: 'Smaller-copy retry',
	second_read_rule: 'Second-read rule',
	title_piece_rule: 'Title-piece rule'
};

/** The server's rule: all or nothing; bounds, unknown keys, and the joined aesthetic bound. */
function engineRefusal(body) {
	for (const [key, value] of Object.entries(body ?? {})) {
		if (!(key in DEFAULT_ENGINE)) return unknownField(key);
		const bounds = ENGINE_BOUNDS[key];
		if (bounds && !(typeof value === 'number' && value >= bounds[0] && value <= bounds[1]))
			return `${ENGINE_LABELS[key]}: ${bounds[0]} to ${bounds[1]}`;
		if (key === 'weights') {
			const values = Object.values(value ?? {});
			if (values.length !== 11 || values.some((w) => typeof w !== 'number' || w < 0 || w > 0.4))
				return 'Ranking weights: 0 to 0.4 each';
			if (!values.some((w) => w > 0)) return 'Ranking weights: At least one above 0';
		}
	}
	const after = { ...state.engineValues, ...body };
	if (after.min_aesthetic_rescued > after.min_aesthetic)
		return 'The minimum for a strong taste match must not exceed the minimum aesthetic score.';
	return null;
}

/** A made-up estimate that moves with Faces and Official artwork, so a test can see it. */
function estimateFor(weights) {
	const delta =
		Math.round(100 * (weights.face_area - 0.19)) +
		Math.round(100 * (weights.official_family - 0.18));
	const clamp = (n) => Math.max(0, Math.min(147, n));
	return {
		top_pick: clamp(77 + delta),
		first_three: clamp(109 + Math.round(delta / 2)),
		first_five: clamp(121 + Math.round(delta / 3)),
		total: 147
	};
}

const SETTING_BOUNDS = {
	sync_interval_minutes: [0, 10080],
	poster_recovery_interval_hours: [0, 720],
	db_backup_interval_hours: [0, 720],
	db_backup_keep: [1, 365],
	retention_interval_hours: [0, 720],
	retention_days: [1, 3650],
	gpu_idle_seconds: [0, 86400],
	gpu_child_max_rss_mb: [0, 65536],
	proxy_port: [1, 65535]
};
const SCHEDULE_SETTING = {
	library_sync: ['sync_interval_minutes', 60_000],
	poster_recovery: ['poster_recovery_interval_hours', 3_600_000],
	db_backup: ['db_backup_interval_hours', 3_600_000],
	retention: ['retention_interval_hours', 3_600_000]
};

/** Seven dumps, newest first: more than the card lists before "Show all". */
function fakeDumps() {
	const dumps = [];
	for (let n = 0; n < 6; n += 1) {
		const at = new Date(NOW - n * 86_400_000);
		dumps.push({ kind: 'scheduled', at, revision: '0010', size: 3_100_000 - n * 10_000 });
	}
	dumps.push({
		kind: 'manual',
		at: new Date(NOW - 9 * 86_400_000),
		revision: '0009',
		size: 3_000_000
	});
	return dumps.map(({ kind, at, revision, size }) => {
		const stamp = at
			.toISOString()
			.replace(/[-:]/g, '')
			.replace(/\.\d+Z$/, 'Z');
		const prefix = kind === 'scheduled' ? 'marquee' : kind;
		return {
			name: `${prefix}-${stamp}-${revision}.dump`,
			kind,
			made_at: at.toISOString(),
			size_bytes: size,
			revision
		};
	});
}

function settingsInfo() {
	const schedules = Object.entries(SCHEDULE_SETTING).map(([name, [key]]) => {
		const newest = state.jobs.filter((j) => j.kind === name).sort((a, b) => b.id - a.id)[0] ?? null;
		const interval = state.appSettings[key];
		return {
			name,
			setting: key,
			interval,
			next_due_at: interval > 0 ? state.scheduleDue[name] : null,
			last_job: newest && {
				job_id: newest.id,
				state: newest.state,
				created_at: newest.created_at,
				finished_at: newest.finished_at
			}
		};
	});
	const developer = state.appSettings.developer_mode;
	const hint = developer ? '' : apiKey.slice(-4);
	const kept = state.proxyPassword;
	return {
		values: { ...state.appSettings },
		schedules,
		api_key_hint: hint,
		proxy_password: { set: Boolean(kept), hint: kept && !developer ? kept.hint : '' }
	};
}

/** The server's rule for a proxy host (marquee/integrations/http_proxy.py): null when fine. */
function proxyHostProblem(host) {
	if (typeof host !== 'string') return 'text';
	const value = host.trim().toLowerCase();
	if (value === '') return null;
	if (value.includes('://')) return 'Host only, without http:// or https://';
	if (/[\s/@?#]/.test(value)) return 'Host only, without a path, user, or spaces';
	const bare = value.replace(/^\[/, '').replace(/\]$/, '');
	if (/^[0-9.]+$/.test(bare) || (bare.includes(':') && /^[0-9a-f:.]+$/.test(bare))) return null;
	if (value.includes(':')) return 'Host only · Port: Separate field';
	if (!value.split('.').every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)))
		return 'Allowed: Host name (letters, digits, hyphens, dots) or IP address';
	return null;
}

/** The address a kept proxy password belongs to, as the server binds it. */
function proxyAddress(values) {
	const host = values.proxy_host.trim().toLowerCase().replace(/^\[/, '').replace(/\]$/, '');
	return `${values.proxy_kind}://${host.includes(':') ? `[${host}]` : host}:${values.proxy_port}`;
}

/** The fake proxy test: a host with "down" in it does not answer, "auth" wants a password. */
function proxyTestOutcome(body) {
	if (body.host.includes('down')) return { ok: false, detail: 'The proxy could not be reached' };
	const kept =
		state.proxyPassword?.address ===
		proxyAddress({
			proxy_kind: body.kind,
			proxy_host: body.host,
			proxy_port: body.port
		});
	const password = body.password === null || body.password === undefined ? kept : body.password;
	if (body.host.includes('auth') && !password)
		return {
			ok: false,
			detail: 'The proxy asked for a username and password, or refused them (HTTP 407)'
		};
	return { ok: true, detail: null };
}

/** The server's rule for a poster file name pattern (marquee/library/poster_name.py). */
function posterNameProblem(pattern) {
	const token = '{filename}';
	if (typeof pattern !== 'string' || pattern === '') return 'Name: Required';
	if (pattern.length > 100) return '100 characters maximum';
	const bad = [...new Set([...pattern].filter((c) => '/\\:*?"<>|'.includes(c)))].sort();
	if (bad.length) return `Not allowed in a file name: ${bad.join(' ')}`;
	if ([...pattern].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127))
		return 'Not allowed: Control characters';
	if (pattern.split(token).length > 2) return `${token}: Once only`;
	if (/[{}]/.test(pattern.replace(token, ''))) return `Braces: Only in ${token}`;
	if (/^[. ]/.test(pattern)) return 'Not allowed at the start: Dot, space';
	if (/[. ]$/.test(pattern)) return 'Not allowed at the end: Dot, space';
	if (/\.(jpe?g|png|webp)$/i.test(pattern)) return 'Extension: Added automatically (.jpg)';
	return null;
}

const SETTING_LABELS = {
	proxy_enabled: 'Use proxy',
	proxy_bypass_local: 'Bypass for local addresses',
	proxy_port: 'Port',
	run_new_movies: 'Run new movies',
	run_diagnostics: 'Run diagnostics',
	sync_interval_minutes: 'Library sync',
	poster_recovery_interval_hours: 'Missing poster recovery',
	db_backup_interval_hours: 'Database backup',
	db_backup_keep: 'Backups kept',
	retention_interval_hours: 'Retention',
	retention_days: 'Jobs, blind runs, and caches kept',
	gpu_idle_seconds: 'Idle timeout',
	gpu_child_max_rss_mb: 'Memory limit'
};

/** What the API answers when a request does not have the shape its schema asks for: a list, as
 *  marquee/api/app.py sends it. */
function invalid(loc, type, msg) {
	return [{ type, loc, msg }];
}
function unknownField(...loc) {
	return invalid(['body', ...loc], 'extra_forbidden', 'Extra inputs are not permitted');
}
function oneOfThese(loc, words) {
	const quoted = words.map((word) => `'${word}'`);
	const last = quoted.pop();
	return invalid(loc, 'literal_error', `Input should be ${quoted.join(', ')} or ${last}`);
}
const NOT_AN_OBJECT = invalid(
	['body'],
	'model_attributes_type',
	'Input should be a valid dictionary or object to extract fields from'
);
const RUN_SCOPES = ['never-run', 'no-poster', 'needs-poster', 'all'];

/** A refused value's message behind the setting's name, unless it names its own subject, as
 *  a poster name's and a proxy host's do (marquee/library/app_settings.py). */
function labelled(label, problem) {
	return problem.includes(': ') ? problem : `${label}: ${problem}`;
}

/** The server's rule: all or nothing, unknown keys and bad values refused. */
function settingsRefusal(body) {
	for (const [key, value] of Object.entries(body ?? {})) {
		if (key === 'proxy_password') {
			if (value !== null && typeof value !== 'string')
				return invalid(['body', key], 'string_type', 'Input should be a valid string');
			continue;
		}
		if (!(key in DEFAULT_SETTINGS)) return unknownField(key);
		if (['proxy_enabled', 'proxy_bypass_local'].includes(key) && typeof value !== 'boolean')
			return `${SETTING_LABELS[key]}: On or off`;
		if (key === 'proxy_kind' && !['http', 'https'].includes(value))
			return 'Type: One of HTTP, HTTPS';
		if (key === 'proxy_host' && proxyHostProblem(value))
			return labelled('Address', proxyHostProblem(value));
		if (key === 'run_type' && !['ranked', 'unranked'].includes(value))
			return 'Run type: One of Ranked, Unranked';
		if (key === 'deploy_policy' && !['off', 'missing', 'all'].includes(value))
			return 'Deploy policy: One of Off, Missing, All';
		if (['run_new_movies', 'run_diagnostics'].includes(key) && typeof value !== 'boolean')
			return `${SETTING_LABELS[key]}: On or off`;
		if (key === 'log_level' && !['error', 'warning', 'info', 'debug'].includes(value))
			return 'Log level: One of Error, Warning, Info, Debug';
		if (key === 'theme' && !['dark', 'light', 'auto'].includes(value))
			return 'Theme: One of Dark, Light, Auto';
		if (key === 'time_format' && !['12', '24'].includes(value))
			return 'Time format: One of 12-hour, 24-hour';
		if (key === 'date_format' && !['mdy', 'dmy', 'ymd'].includes(value))
			return 'Date format: One of Month first, Day first, Year first';
		if (key === 'poster_file_name' && posterNameProblem(value))
			return labelled('Poster file name', posterNameProblem(value));
		const bounds = SETTING_BOUNDS[key];
		if (bounds && !(Number.isInteger(value) && value >= bounds[0] && value <= bounds[1]))
			return `${SETTING_LABELS[key]}: ${bounds[0]} to ${bounds[1]}`;
	}
	return null;
}

const TEXT_ELEMENTS = [
	['title', null],
	['tagline', { fit: 9, sample: 25 }],
	['billing', { fit: 12, sample: 25 }],
	['director', { fit: 21, sample: 25 }],
	['studio', { fit: 24, sample: 25 }],
	['rating', null],
	['format', null],
	['other', null]
];
const TEXT_RULES = ['required', 'optional', 'not_allowed'];

function textRules(given = {}) {
	return Object.fromEntries(TEXT_ELEMENTS.map(([key]) => [key, given[key] ?? 'not_allowed']));
}

function builtInTextProfiles() {
	return [
		{
			id: 1,
			key: 'title_only',
			name: 'Title only',
			builtin: true,
			active: true,
			rules: textRules({ title: 'required' }),
			reliability: null
		},
		{
			id: 2,
			key: 'textless',
			name: 'Textless',
			builtin: true,
			active: false,
			rules: textRules(),
			reliability: { fit: 31, sample: 36 }
		}
	];
}

function textProfileList() {
	const built = state.textProfiles.filter((p) => p.builtin);
	const custom = state.textProfiles
		.filter((p) => !p.builtin)
		.sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || a.id - b.id);
	return {
		profiles: structuredClone([...built, ...custom]).map((p) => ({
			...p,
			movies: Object.values(state.movieText).filter((t) => t.profile_id === p.id).length
		})),
		elements: TEXT_ELEMENTS.map(([key, reliability]) => ({
			key,
			rules: key === 'other' ? ['optional', 'not_allowed'] : [...TEXT_RULES],
			reliability
		}))
	};
}

/** The server's checks: a name of 1 to 64 characters, unique without regard to case, and a
 *  rule an element takes (other text is never required). */
function textProfileRefusal(body, id, { needName }) {
	if (body === null || typeof body !== 'object') return [422, NOT_AN_OBJECT];
	const extra = Object.keys(body).filter((key) => key !== 'name' && key !== 'rules');
	if (extra.length) return [422, unknownField(extra[0])];
	if (needName || body.name !== undefined) {
		const name = typeof body.name === 'string' ? body.name.trim() : '';
		if (!name) return [422, 'Name: Required'];
		if (name.length > 64) return [422, 'Name: 64 characters maximum'];
		const lower = name.toLowerCase();
		if (state.textProfiles.some((p) => p.id !== id && p.name.toLowerCase() === lower))
			return [409, 'Name: Already in use'];
	}
	if (needName && (body.rules === undefined || body.rules === null))
		return [422, invalid(['body', 'rules'], 'missing', 'Field required')];
	for (const [key, rule] of Object.entries(body.rules ?? {})) {
		if (!TEXT_ELEMENTS.some(([k]) => k === key)) return [422, unknownField('rules', key)];
		if (!TEXT_RULES.includes(rule) || (key === 'other' && rule === 'required'))
			return [
				422,
				oneOfThese(['body', 'rules', key], key === 'other' ? TEXT_RULES.slice(1) : TEXT_RULES)
			];
	}
	return null;
}

function routeTextProfiles(req, res, path, method) {
	const own = routeMovieText(req, res, path, method);
	if (own !== null) return own;
	if (path === '/api/text-profiles' && method === 'GET') return send(res, 200, textProfileList());
	if (path === '/api/text-profiles' && method === 'POST') {
		const refusal = textProfileRefusal(req.body, null, { needName: true });
		if (refusal) return send(res, refusal[0], { detail: refusal[1] });
		const id = ++state.textProfileSeq;
		const profile = {
			id,
			key: `custom-${id}`,
			name: req.body.name.trim(),
			builtin: false,
			active: false,
			rules: textRules(req.body.rules),
			reliability: null
		};
		state.textProfiles.push(profile);
		return send(res, 201, structuredClone(profile));
	}
	const m = path.match(/^\/api\/text-profiles\/(\d+)(\/activate)?$/);
	if (!m) return null;
	const profile = state.textProfiles.find((p) => p.id === Number(m[1]));
	if (!profile) return send(res, 404, { detail: 'Text profile not found' });
	if (m[2] && method === 'POST') {
		for (const p of state.textProfiles) p.active = p === profile;
		return send(res, 200, textProfileList());
	}
	if (m[2]) return null;
	if (method === 'PUT') {
		if (profile.builtin)
			return send(res, 409, { detail: 'Built-in text profiles cannot be changed' });
		const refusal = textProfileRefusal(req.body, profile.id, { needName: false });
		if (refusal) return send(res, refusal[0], { detail: refusal[1] });
		if (req.body.name !== undefined) profile.name = req.body.name.trim();
		if (req.body.rules) profile.rules = textRules(req.body.rules);
		return send(res, 200, structuredClone(profile));
	}
	if (method === 'DELETE') {
		if (profile.builtin)
			return send(res, 409, { detail: 'Built-in text profiles cannot be deleted' });
		if (profile.active)
			return send(res, 409, { detail: 'The text profile in use cannot be deleted' });
		state.textProfiles = state.textProfiles.filter((p) => p !== profile);
		// Movies that overrode with it return to the active profile.
		for (const [movieId, own] of Object.entries(state.movieText)) {
			if (own.profile_id !== profile.id) continue;
			own.profile_id = null;
			if (own.extra_allowed.length === 0) delete state.movieText[movieId];
		}
		return send(res, 204, null);
	}
	return null;
}

// ── A movie's own text settings and the instant re-sort ─────────────────────────────

function activeTextProfile() {
	return state.textProfiles.find((p) => p.active);
}

function hasOwnText(movieId) {
	const own = state.movieText[movieId];
	return !!own && (own.profile_id !== null || own.extra_allowed.length > 0);
}

/** What a movie's runs are sorted with now: its override or the active profile, and its text. */
function effectiveTextPolicy(movieId) {
	const own = state.movieText[movieId];
	return {
		profile_id: own?.profile_id ?? activeTextProfile().id,
		extra: [...(own?.extra_allowed ?? [])]
	};
}

function runPolicyOf(runId) {
	return state.runPolicy[runId] ?? { profile_id: 1, extra: [] };
}

function sameTextPolicy(a, b) {
	const words = (p) =>
		p.extra
			.map((w) => w.toLowerCase())
			.sort()
			.join('\n');
	return a.profile_id === b.profile_id && words(a) === words(b);
}

function profileEntry(id) {
	const entry = textProfileList().profiles.find((p) => p.id === id);
	return entry ?? null;
}

/** The movie's run awaiting review, as the server describes it beside the settings. */
function textRunState(movieId) {
	const pending = pendingReviews().find((p) => p.movie_id === movieId);
	if (!pending) return { state: 'none', run_id: null, sorted_with: null, reason: null };
	const policy = runPolicyOf(pending.run_id);
	const sortedWith = profileEntry(policy.profile_id)?.name ?? 'a deleted profile';
	if (sameTextPolicy(policy, effectiveTextPolicy(movieId)))
		return { state: 'current', run_id: pending.run_id, sorted_with: sortedWith, reason: null };
	if (state.rerunRequired)
		return {
			state: 'rerun_required',
			run_id: pending.run_id,
			sorted_with: sortedWith,
			reason: 'The run was made by an earlier version'
		};
	return { state: 'stale', run_id: pending.run_id, sorted_with: sortedWith, reason: null };
}

function movieTextInfo(movieId) {
	const own = state.movieText[movieId];
	const policy = effectiveTextPolicy(movieId);
	return {
		movie_id: movieId,
		profile_id: own?.profile_id ?? null,
		extra_allowed: [...(own?.extra_allowed ?? [])],
		effective: profileEntry(policy.profile_id),
		active: profileEntry(activeTextProfile().id),
		run: textRunState(movieId)
	};
}

/** Re-sort a run with its movie's policy now; the line under the run's title follows. */
function resortRun(run) {
	const policy = effectiveTextPolicy(run.movie_id);
	state.runPolicy[run.id] = policy;
	run.text_profile = profileEntry(policy.profile_id)?.name ?? null;
	run.resorted_at = iso(NOW);
	return {
		run_id: run.id,
		ranked_before: run.ranked_count,
		ranked_after: run.ranked_count,
		large_job_id: null
	};
}

/** The server's checks on a save: a known profile, and at most 10 phrases of 1 to 80
 *  characters, no two the same without regard to case. */
function movieTextRefusal(body) {
	if (body === null || typeof body !== 'object') return NOT_AN_OBJECT;
	const extra = Object.keys(body).filter((k) => k !== 'profile_id' && k !== 'extra_allowed');
	if (extra.length) return unknownField(extra[0]);
	if (body.profile_id !== null && !state.textProfiles.some((p) => p.id === body.profile_id))
		return 'Text profile not found';
	if (!Array.isArray(body.extra_allowed)) return 'Additional allowed text: Required';
	const seen = new Set();
	for (const raw of body.extra_allowed) {
		const phrase = String(raw).trim();
		if (!phrase) return 'Additional allowed text: Required';
		if (phrase.length > 80) return 'Additional allowed text: 80 characters maximum per phrase';
		if (seen.has(phrase.toLowerCase())) return 'Additional allowed text: Already listed';
		seen.add(phrase.toLowerCase());
	}
	if (seen.size > 10) return 'Additional allowed text: 10 phrases maximum';
	return null;
}

/** The movies awaiting review that follow the active profile and whose run is sorted with
 *  another policy. */
function reviewToApply() {
	return pendingReviews().filter(
		(p) =>
			(state.movieText[p.movie_id]?.profile_id ?? null) === null &&
			!sameTextPolicy(runPolicyOf(p.run_id), effectiveTextPolicy(p.movie_id))
	);
}

function routeMovieText(req, res, path, method) {
	let m;
	if ((m = path.match(/^\/api\/movies\/(\d+)\/text-settings$/))) {
		const movieId = Number(m[1]);
		if (!state.movies.some((movie) => movie.id === movieId))
			return send(res, 404, { detail: 'Movie not found' });
		if (method === 'GET') return send(res, 200, movieTextInfo(movieId));
		if (method !== 'PUT') return null;
		const refusal = movieTextRefusal(req.body);
		if (refusal) return send(res, 422, { detail: refusal });
		const phrases = req.body.extra_allowed.map((p) => String(p).trim());
		if (req.body.profile_id === null && phrases.length === 0) delete state.movieText[movieId];
		else state.movieText[movieId] = { profile_id: req.body.profile_id, extra_allowed: phrases };
		const before = textRunState(movieId);
		let result = 'nothing';
		let counts = null;
		if (before.state === 'stale') {
			counts = resortRun(state.runs[before.run_id]);
			result = 'resorted';
		} else if (before.state === 'rerun_required') result = 'rerun_required';
		return send(res, 200, {
			...movieTextInfo(movieId),
			result,
			ranked_before: counts?.ranked_before ?? null,
			ranked_after: counts?.ranked_after ?? null
		});
	}
	if ((m = path.match(/^\/api\/runs\/(\d+)\/resort$/)) && method === 'POST') {
		const run = state.runs[Number(m[1])];
		if (!run) return send(res, 404, { detail: 'Run not found' });
		const pending = pendingReviews().find((p) => p.run_id === run.id);
		if (!pending) return send(res, 409, { detail: 'Only a run awaiting review can be re-sorted' });
		if (state.rerunRequired)
			return send(res, 409, { detail: 'The run was made by an earlier version. Rerun required.' });
		return send(res, 200, resortRun(run));
	}
	if (path === '/api/review/text-profile' && method === 'GET') {
		const active = activeTextProfile();
		return send(res, 200, {
			active: { id: active.id, name: active.name },
			count: reviewToApply().length
		});
	}
	if (path === '/api/review/text-profile/apply' && method === 'POST') {
		let resorted = 0;
		let queued = 0;
		for (const p of reviewToApply()) {
			if (state.rerunRequired) queued += 1;
			else {
				resortRun(state.runs[p.run_id]);
				resorted += 1;
			}
		}
		return send(res, 200, { resorted, queued, batch_job_id: null });
	}
	return null;
}

function routeSettings(req, res, path, method) {
	let m;
	const profiled = routeTextProfiles(req, res, path, method);
	if (profiled !== null) return profiled;
	const notified = routeNotifications(req, res, path, method);
	if (notified !== null) return notified;
	const health = routeHealth(req, res, path, method);
	if (health !== null) return health;
	if (path === '/api/settings/processor' && method === 'GET')
		return send(res, 200, processorInfo());
	if (path === '/api/settings/processor' && method === 'PUT') {
		const wanted = req.body?.processor;
		const choice = processorInfo().choices.find((c) => c.value === wanted);
		if (!choice) return send(res, 422, { detail: 'Processor: One of Auto, NVIDIA GPU, CPU' });
		if (!choice.available)
			return send(res, 422, { detail: `${choice.label} is not usable on this host` });
		state.appSettings.processor = wanted;
		return send(res, 200, processorInfo());
	}
	if (path === '/api/settings/engine' && method === 'GET') return send(res, 200, engineInfo());
	if (path === '/api/settings/engine' && method === 'PUT') {
		const refusal = engineRefusal(req.body);
		if (refusal) return send(res, 422, { detail: refusal });
		Object.assign(state.engineValues, structuredClone(req.body));
		return send(res, 200, engineInfo());
	}
	if (path === '/api/settings/engine/estimate' && method === 'POST') {
		if (!state.engineEvaluation)
			return send(res, 409, { detail: 'No blind evaluation has finished yet' });
		return send(res, 200, {
			evaluation_id: 5,
			weights: estimateFor(req.body.weights),
			defaults: { ...EVALUATION_FIGURES },
			missing: 0
		});
	}
	if (path === '/api/settings' && method === 'GET') return send(res, 200, settingsInfo());
	if (path === '/api/settings/poster-sources' && method === 'GET')
		return send(res, 200, posterSources());
	if (path === '/api/settings/poster-sources/mediux/check' && method === 'POST') {
		state.mediuxCheck = {
			status: 'connected',
			detail: null,
			checked_at: iso(Date.now())
		};
		return send(res, 200, posterSources());
	}
	if (path === '/api/settings/poster-name' && method === 'GET')
		return send(res, 200, {
			example_movie_file: 'Die Hard (1988) [Bluray-1080p].mkv',
			posters_recorded: 59
		});
	if (path === '/api/settings/proxy/test' && method === 'POST') {
		const body = req.body ?? {};
		const problem = proxyHostProblem(body.host ?? '');
		if (!body.host || problem)
			return send(res, 422, { detail: labelled('Address', problem ?? 'Required') });
		return send(res, 200, proxyTestOutcome(body));
	}
	if (path === '/api/settings' && method === 'PUT') {
		const refusal = settingsRefusal(req.body);
		if (refusal) return send(res, 422, { detail: refusal });
		if (req.body.run_type === 'ranked' && jumpStatus().locked) return send(res, 409, LOCKED);
		const { proxy_password: password, ...values } = req.body;
		const after = { ...state.appSettings, ...values };
		if (after.proxy_enabled && after.proxy_host.trim() === '')
			return send(res, 422, { detail: 'Address: Required' });
		const kept = state.proxyPassword;
		if (
			kept &&
			(password === null || password === undefined) &&
			kept.address !== proxyAddress(after)
		)
			return send(res, 422, {
				detail: 'Proxy address changed: enter the password again, or remove it'
			});
		if (password === '') state.proxyPassword = null;
		else if (password)
			state.proxyPassword = { hint: password.slice(-4), address: proxyAddress(after) };
		req.body = values;
		for (const [name, [key, unit]] of Object.entries(SCHEDULE_SETTING)) {
			const value = req.body[key];
			if (value !== undefined && state.appSettings[key] <= 0 && value > 0)
				state.scheduleDue[name] = new Date(Date.now() + value * unit).toISOString();
		}
		Object.assign(state.appSettings, req.body);
		if (req.body.run_type && jumpStatus().phase === 'ready') state.jump.state = 'complete';
		return send(res, 200, settingsInfo());
	}
	if ((m = path.match(/^\/api\/schedules\/([a-z_]+)\/run$/)) && method === 'POST') {
		if (!(m[1] in SCHEDULE_SETTING)) return send(res, 404, { detail: 'Unknown schedule' });
		const active = state.jobs.find(
			(j) => j.kind === m[1] && ['queued', 'running'].includes(j.state)
		);
		if (active) return send(res, 200, publicJob(active));
		return send(res, 202, publicJob(addJob(state, m[1], {})));
	}
	if (path === '/api/backups' && method === 'GET') return send(res, 200, { dumps: state.dumps });
	if (path === '/api/retention/preview' && method === 'GET') {
		if (state.retentionRefused)
			return send(res, 409, {
				detail:
					'The data folder is inside a library folder, so retention does not run. Move one of them.'
			});
		const rules = [
			'jobs',
			'runs',
			'run_copies',
			'run_slim',
			'run_folders',
			'thumbnails',
			'embeddings',
			'leftovers',
			'profiles',
			'residuals',
			'deployed_backups',
			'notifications'
		].map((rule) => ({ rule, count: 0, bytes: 0, rows: 0 }));
		rules[0] = { rule: 'jobs', count: 4, bytes: 0, rows: 9 };
		rules[5] = { rule: 'thumbnails', count: 212, bytes: 34_000_000, rows: 0 };
		return send(res, 200, {
			days: state.appSettings.retention_days,
			rules,
			count: 216,
			bytes: 34_000_000,
			kept: 1
		});
	}
	if (path === '/api/storage/thumbnails/clear' && method === 'POST') {
		const cleared = { count: state.thumbBytes > 0 ? 180 : 0, bytes: state.thumbBytes };
		state.thumbBytes = 0;
		return send(res, 200, cleared);
	}
	return null;
}

// ── Connections ───────────────────────────────────────────────────────────

const RADARR_FOLDERS = [
	{ path: '/movies/1080p', state: 'readable' },
	{ path: '/movies/4K', state: 'readable' }
];

/** The stored connections. `mode`: `connected` (both checked and connected), `not_set` (no
 *  Radarr yet), or `unreachable` (Radarr's last check found nothing at its address). */
function connectionsState(mode) {
	const checked = iso(NOW - 600_000);
	const radarr = {
		id: 1,
		kind: 'radarr',
		name: 'Radarr',
		address: 'http://radarr.example:7878',
		key_set: true,
		key_hint: '4f2a',
		status: mode === 'unreachable' ? 'unreachable' : 'connected',
		detail: mode === 'unreachable' ? 'No answer at this address' : null,
		checked_at: checked,
		app_version: '7.0.3',
		folders: RADARR_FOLDERS,
		env_ignored: true,
		verify_tls: true
	};
	const tmdb = {
		id: 2,
		kind: 'tmdb',
		name: 'TMDB',
		address: null,
		key_set: true,
		key_hint: '9c1e',
		status: 'connected',
		detail: null,
		checked_at: checked,
		app_version: null,
		folders: null,
		env_ignored: false,
		verify_tls: true
	};
	return mode === 'not_set' ? [tmdb] : [radarr, tmdb];
}

const NOT_SET = (kind) => ({
	id: null,
	kind,
	name: { radarr: 'Radarr', tmdb: 'TMDB', fanart: 'fanart.tv' }[kind],
	address: null,
	key_set: false,
	key_hint: null,
	personal_key_set: false,
	personal_key_hint: null,
	status: 'not_set',
	detail: null,
	checked_at: null,
	app_version: null,
	folders: null,
	env_ignored: false,
	verify_tls: true
});

const OUTCOME_DETAIL = {
	connected: null,
	key_refused: 'Radarr refused the API key (HTTP 401)',
	unreachable: 'No answer at this address',
	error: 'Radarr answered HTTP 500'
};
function connectionOutcome(kind) {
	const status = state.connectionOutcome;
	return {
		status,
		detail: OUTCOME_DETAIL[status],
		app_version: status === 'connected' && kind === 'radarr' ? '7.0.3' : null,
		folders: status === 'connected' && kind === 'radarr' ? RADARR_FOLDERS : null
	};
}

/** The two poster-source switches and Mediux's last check, as the real API answers them. */
function posterSources() {
	return {
		fanart_enabled: state.appSettings.provider_fanart_enabled,
		mediux_enabled: state.appSettings.provider_mediux_enabled,
		mediux: state.mediuxCheck ?? { status: 'unchecked', detail: null, checked_at: null }
	};
}

function connectionList() {
	return ['radarr', 'tmdb', 'fanart'].map(
		(kind) => state.connections.find((c) => c.kind === kind) ?? NOT_SET(kind)
	);
}

/** Answer a connection route, and keep what was answered so a test can look at it. */
function answerConnection(res, path, status, body) {
	(state.answered[path] ??= []).push(JSON.stringify(body));
	return send(res, status, body);
}

/** What the form calls each key, as the real API names it in a refusal. */
const KEY_LABELS = { radarr: 'API key', tmdb: 'Read access token', fanart: 'Project key' };

/** The typed values, checked as the real API checks them; an error message, or null. */
function connectionRefusal(body, needsKey) {
	if (body?.kind === 'radarr' && !/^https?:\/\/[^\s/@]+/.test(body.address ?? ''))
		return 'Address: Must start with http:// or https://';
	const label = KEY_LABELS[body?.kind];
	if ((needsKey || body?.api_key) && !body?.api_key?.trim()) return `${label}: Required`;
	if (/\s/.test(body?.api_key?.trim() ?? '')) return `${label}: Invalid`;
	if (/\s/.test(body?.personal_key?.trim() ?? '')) return 'Personal key: Invalid';
	return null;
}

/** The real API's rule: a stored key is reused only for the same scheme, host, and port. */
function sameOrigin(first, second) {
	try {
		const a = new URL(first);
		const b = new URL(second);
		return a.protocol === b.protocol && a.hostname === b.hostname && a.port === b.port;
	} catch {
		return false;
	}
}
const ADDRESS_CHANGED = 'Address changed. Enter the API key again.';

// ── Library folders ─────────────────────────────────────────────────────────
// Radarr reports two root folders; the machine has a small tree of folders. Modes, from
// /__fake/reset?folders=: found (both saved and found), missing (4K found with two movie
// folders missing and not writable, 1080p's folder gone), none (nothing saved), environment
// (MOVIE_ROOTS=/media paired with /data, with two mappings saved on the page: 4K to
// /media/uhd, used, and 3D to /mnt/share/Movies, outside MOVIE_ROOTS and so not used),
// noradarr (Radarr does not answer).
const RADARR_ROOTS = [
	{ radarr: '/data/movies/1080p', total: 62 },
	{ radarr: '/data/movies/4K', total: 94 }
];
const FOLDER_TREE = {
	'/': ['media', 'mnt', 'srv'],
	'/media': ['movies', 'uhd'],
	'/media/movies': ['1080p', '4K'],
	'/media/movies/1080p': ['Alien (1979)', 'Heat (1995)'],
	'/media/movies/4K': ['Arrival (2016)', 'Moon (2009)'],
	'/media/uhd': ['Arrival (2016)', 'Moon (2009)'],
	'/mnt': ['share'],
	'/mnt/share': ['Movies'],
	'/mnt/share/Movies': [],
	'/srv': []
};
const ENV_ROOTS = ['/media'];
const ENV_PAIRS = [{ radarr: '/data', local: '/media' }];
const EXAMPLE_MOVIE = '/data/movies/1080p/Heat (1995)';

function foldersState(mode) {
	const both = [
		{ radarr: '/data/movies/1080p', local: '/media/movies/1080p' },
		{ radarr: '/data/movies/4K', local: '/media/movies/4K' }
	];
	return {
		mode,
		source: mode === 'none' ? 'none' : mode === 'environment' ? 'environment' : 'settings',
		pairs:
			mode === 'none' || mode === 'environment'
				? []
				: mode === 'missing'
					? [{ ...both[0], local: '/mnt/gone' }, both[1]]
					: both,
		mappings:
			mode === 'environment'
				? [
						{ radarr: '/data/movies/4K', local: '/media/uhd' },
						{ radarr: '/data/movies/3D', local: '/mnt/share/Movies' }
					]
				: [],
		radarr: mode !== 'noradarr'
	};
}

const isUnder = (path, root) => path === root || path.startsWith(root === '/' ? '/' : `${root}/`);
const insideRoots = (local) => ENV_ROOTS.some((root) => isUnder(local, root));

/** The most specific pair that covers a Radarr path, as PathMapper picks it. */
function covering(pairs, radarr) {
	return pairs
		.filter((pair) => isUnder(radarr, pair.radarr))
		.sort((a, b) => b.radarr.length - a.radarr.length)[0];
}

function translate(pairs, radarr) {
	const pair = covering(pairs, radarr);
	return pair ? pair.local + radarr.slice(pair.radarr.length) : null;
}

/** The pairs that apply, and under the environment which mappings are used. */
function appliedFolders() {
	const folders = state.folders;
	if (folders.source !== 'environment') return { pairs: folders.pairs, used: [], ignored: [] };
	const used = folders.mappings.filter((pair) => insideRoots(pair.local));
	const ignored = folders.mappings.filter((pair) => !insideRoots(pair.local));
	const pairs = [...ENV_PAIRS.filter((e) => !used.some((u) => u.radarr === e.radarr)), ...used];
	return { pairs, used, ignored };
}

function folderAnswer() {
	const folders = state.folders;
	const environment = folders.source === 'environment';
	const { pairs, used, ignored } = appliedFolders();
	const roots = folders.radarr
		? RADARR_ROOTS.map(({ radarr, total }) => {
				const local = translate(pairs, radarr);
				const found = local !== null && local in FOLDER_TREE;
				const missing = folders.mode === 'missing' && found ? 2 : 0;
				const pair = covering(pairs, radarr);
				return {
					radarr,
					local,
					state: local === null ? 'not_set' : found ? 'found' : 'not_found',
					movies_total: total,
					movies_found: found ? total - missing : null,
					writable: found ? folders.mode !== 'missing' : null,
					origin: !pair ? null : environment && !used.includes(pair) ? 'environment' : 'page',
					environment_local: environment ? translate(ENV_PAIRS, radarr) : null
				};
			})
		: null;
	const example = translate(pairs, EXAMPLE_MOVIE);
	const page = environment ? used : folders.pairs;
	return {
		source: folders.source,
		pairs,
		movie_roots: environment ? ENV_ROOTS : [],
		roots,
		radarr_note: folders.radarr ? null : 'Radarr did not answer. Showing saved folders only.',
		unreported: page.filter((pair) => !RADARR_ROOTS.some((r) => isUnder(r.radarr, pair.radarr))),
		ignored,
		example: { radarr: EXAMPLE_MOVIE, local: example },
		in_container: Boolean(state.production)
	};
}

function routeFolders(req, res, path, method, query) {
	if (path === '/api/library-folders' && method === 'GET') return send(res, 200, folderAnswer());
	if (path === '/api/library-folders' && method === 'PUT') {
		const environment = state.folders.source === 'environment';
		const pairs = (req.body?.pairs ?? []).map((pair) => ({
			radarr: pair.radarr,
			local: String(pair.local).replace(/(.)\/+$/, '$1')
		}));
		for (const [index, pair] of pairs.entries()) {
			const refuse = (reason) =>
				send(res, 422, { detail: `Row ${index + 1}: Folder in Marquee: ${reason}` });
			if (!pair.local.startsWith('/')) return refuse('Must start with /');
			if (environment && !insideRoots(pair.local)) return refuse('Outside MOVIE_ROOTS');
			if (!(pair.local in FOLDER_TREE)) return refuse('Not found on this machine');
		}
		if (environment) {
			// A mapping that says what the environment already says is not stored.
			state.folders = {
				...state.folders,
				mode: 'saved',
				mappings: pairs.filter((pair) => translate(ENV_PAIRS, pair.radarr) !== pair.local)
			};
			return send(res, 200, folderAnswer());
		}
		state.folders = {
			mode: 'saved',
			source: pairs.length ? 'settings' : 'none',
			pairs,
			mappings: [],
			radarr: state.folders.radarr
		};
		return send(res, 200, folderAnswer());
	}
	if (path === '/api/library-folders/detect' && method === 'POST') {
		if (!state.folders.radarr)
			return send(res, 200, {
				proposals: [],
				complete: true,
				note: 'Radarr did not answer. Showing saved folders only.'
			});
		const open = folderAnswer().roots.filter((root) => root.state !== 'found');
		return send(res, 200, {
			proposals: open.map((root) => ({
				radarr: root.radarr,
				local: root.radarr.replace('/data/movies', '/media/movies')
			})),
			complete: true,
			note: null
		});
	}
	if (path === '/api/filesystem' && method === 'GET') {
		const wanted = query.get('path') ?? '/';
		if (!wanted.startsWith('/'))
			return send(res, 200, {
				path: wanted,
				parent: null,
				children: [],
				truncated: false,
				error: 'not_absolute'
			});
		const folder = wanted.length > 1 ? wanted.replace(/\/+$/, '') : wanted;
		const parent = folder === '/' ? null : folder.slice(0, folder.lastIndexOf('/')) || '/';
		if (!(folder in FOLDER_TREE))
			return send(res, 200, {
				path: wanted,
				parent,
				children: [],
				truncated: false,
				error: 'not_found'
			});
		const children = FOLDER_TREE[folder].map((name) => ({
			name,
			path: folder === '/' ? `/${name}` : `${folder}/${name}`
		}));
		return send(res, 200, { path: wanted, parent, children, truncated: false, error: null });
	}
	return null;
}

function routeConnections(req, res, path, method) {
	const body = req.body ?? {};
	if (path === '/api/connections' && method === 'GET')
		return answerConnection(res, path, 200, { items: connectionList() });
	if (path === '/api/connections/test' && method === 'POST') {
		const refusal = connectionRefusal(body, body.id == null);
		if (refusal) return answerConnection(res, path, 422, { detail: refusal });
		const stored = state.connections.find((c) => c.id === body.id);
		if (stored?.kind === 'radarr' && !body.api_key && !sameOrigin(stored.address, body.address))
			return answerConnection(res, path, 422, { detail: ADDRESS_CHANGED });
		return answerConnection(res, path, 200, connectionOutcome(body.kind));
	}
	const saved = (entry, outcome, status) => {
		Object.assign(entry, {
			status: outcome.status,
			detail: outcome.detail,
			checked_at: iso(Date.now()),
			app_version: outcome.app_version,
			folders: outcome.folders
		});
		return answerConnection(res, path, status, entry);
	};
	const refused = (outcome) =>
		answerConnection(res, path, 409, {
			detail: `Not saved: ${outcome.detail}`,
			outcome
		});
	if (path === '/api/connections' && method === 'POST') {
		if (state.connections.some((c) => c.kind === body.kind))
			return answerConnection(res, path, 409, {
				detail: 'Radarr connections: 1 maximum'
			});
		const refusal = connectionRefusal(body, true);
		if (refusal) return answerConnection(res, path, 422, { detail: refusal });
		const outcome = connectionOutcome(body.kind);
		if (outcome.status !== 'connected') return refused(outcome);
		const entry = {
			...NOT_SET(body.kind),
			id: 10 + state.connections.length,
			name: body.name?.trim() || NOT_SET(body.kind).name,
			address: body.kind === 'radarr' ? body.address.trim().replace(/\/+$/, '') : null,
			key_set: true,
			key_hint: body.api_key.slice(-4),
			personal_key_set: body.kind === 'fanart' && Boolean(body.personal_key),
			personal_key_hint:
				body.kind === 'fanart' && body.personal_key ? body.personal_key.slice(-4) : null,
			verify_tls: !(
				body.kind === 'radarr' &&
				/^https:/i.test(body.address.trim()) &&
				body.verify_tls === false
			)
		};
		state.connections.push(entry);
		return saved(entry, outcome, 201);
	}
	const match = path.match(/^\/api\/connections\/(\d+)(\/check)?$/);
	if (!match) return null;
	const entry = state.connections.find((c) => c.id === Number(match[1]));
	if (!entry) return answerConnection(res, path, 404, { detail: 'Connection not found' });
	if (match[2] && method === 'POST') return saved(entry, connectionOutcome(entry.kind), 200);
	if (!match[2] && method === 'PUT') {
		const refusal = connectionRefusal(body, false);
		if (refusal) return answerConnection(res, path, 422, { detail: refusal });
		if (entry.kind === 'radarr' && !body.api_key && !sameOrigin(entry.address, body.address))
			return answerConnection(res, path, 422, { detail: ADDRESS_CHANGED });
		const outcome = connectionOutcome(entry.kind);
		if (outcome.status !== 'connected') return refused(outcome);
		entry.name = body.name?.trim() || entry.name;
		if (entry.kind === 'radarr') {
			entry.address = body.address.trim().replace(/\/+$/, '');
			const verify = body.verify_tls ?? entry.verify_tls;
			entry.verify_tls = !(/^https:/i.test(entry.address) && verify === false);
		}
		if (body.api_key) entry.key_hint = body.api_key.slice(-4);
		if (entry.kind === 'fanart' && body.personal_key === '') {
			entry.personal_key_set = false;
			entry.personal_key_hint = null;
		} else if (entry.kind === 'fanart' && body.personal_key) {
			entry.personal_key_set = true;
			entry.personal_key_hint = body.personal_key.slice(-4);
		}
		return saved(entry, outcome, 200);
	}
	return null;
}

// ── Review: runs to answer ────────────────────────────────────────────────

/** A ranked candidate's score in parts that sum to it: taste, look, content, and source. */
function scoreParts(score) {
	return [
		{ feature: 'knn_sim', contribution: score * 0.4, value: 0.9 },
		{ feature: 'aesthetic', contribution: score * 0.2, value: 0.5 },
		{ feature: 'face_area', contribution: score * 0.25, value: 1 },
		{ feature: 'official_family', contribution: score * 0.15, value: 0.8 },
		{ feature: 'lang_match', contribution: 0, value: 1 }
	];
}

/** The same score in eleven parts, more than the eight a breakdown shows before "Show all".
 *  Their values run against their contributions (Title colour did best and added little), so
 *  a bar that follows its value and one that follows its contribution look different. */
function manyScoreParts(score) {
	const parts = [
		['knn_sim', 0.3, 0.4],
		['face_area', 0.2, 0.5],
		['aesthetic', 0.14, 0.3],
		['official_family', 0.1, 0.9],
		['taste_typicality', 0.08, 0.6],
		['dino_knn', 0.06, 0.7],
		['text_residual', 0.045, 0.8],
		['sharpness', 0.035, 0.2],
		['title_colorfulness', 0.03, 1],
		['quality_artifacts', 0.015, 0.9],
		['residual', -0.005, null]
	];
	return [
		...parts.map(([feature, share, value]) => ({
			feature,
			contribution: score * share,
			value
		})),
		{ feature: 'lang_match', contribution: 0, value: 1 }
	];
}

// ── Why a poster was removed: made-up sections and evidence, in the API's shape ──

/** The sections the fake knows, in the API's order: key, heading, and each reason
 *  code's short tag. Made up for the tests; the web app never sees a code. */
const SECTIONS = [
	['duplicate', 'Duplicate'],
	['no_title', 'No title found'],
	['other_text', 'Excess text'],
	['quality_floor', 'Low aesthetic score'],
	['not_processed', 'Processing failed'],
	['other', 'Other']
];
const REASONS = {
	dedup_sha256: ['duplicate', 'Same file'],
	no_title: ['no_title', 'No title found'],
	text_heavy: ['other_text', 'Excess text'],
	aesthetic_floor: ['quality_floor', 'Low aesthetic score'],
	download_error: ['not_processed', 'Download failed']
};

function groupOf(rank, reason) {
	if (rank !== null) return ['ranked', null];
	const code = (reason ?? '').split(':')[0];
	return REASONS[code] ?? ['other', code || 'Reason not recorded'];
}

function groupsOf(candidates) {
	return SECTIONS.map(([key, label]) => ({
		key,
		label,
		count: candidates.filter((c) => c.group === key).length
	})).filter((g) => g.count > 0);
}

const BOX = (x, y, w, h) => [
	[x, y],
	[x + w, y],
	[x + w, y + h],
	[x, y + h]
];
const TITLE_AREA = BOX(60, 560, 380, 90);

/** A candidate's evidence, made up from its group. `oldReader`: the run's reader turned
 *  posters, so nothing is drawable; `lookedFor`: the title the run's text gate looked for. */
function evidenceOf(candidate, oldReader, lookedFor) {
	const base = {
		candidate_id: candidate.id,
		group: candidate.group,
		heading:
			candidate.group === 'ranked'
				? 'Ranked'
				: (SECTIONS.find(([key]) => key === candidate.group)?.[1] ?? 'Other'),
		reason: candidate.reason,
		sentence: null,
		lines: [],
		regions: [],
		text_summary: [],
		title_area: null,
		drawable: !oldReader,
		drawable_note: null,
		frame: candidate.sha256 ? { width: 500, height: 750 } : null,
		same_as: null,
		missing: []
	};
	const title = {
		text: 'ZEPHYR QUILL',
		confidence: 0.97,
		kind: 'Title',
		counted: false,
		note: null,
		polygon: null
	};
	// A removed poster's lines are its reason's own values; what was read is in the regions.
	let found;
	if (candidate.group === 'ranked') {
		found = {
			sentence:
				candidate.rank === 1
					? "It passed the text check and is the run's top pick."
					: `It passed the text check and ranked ${candidate.rank}.`,
			lines: [],
			regions: [title],
			title_area: TITLE_AREA
		};
	} else if (candidate.id === 1701) {
		// A long real-looking list: 18 pieces, some long, most counted against the poster.
		const read = (text, kind, confidence, counted, note = null) => ({
			text,
			confidence,
			kind,
			counted,
			note,
			polygon: null
		});
		found = {
			sentence: 'More text than the profile allows.',
			regions: [
				read('ZEPHYR QUILL', 'Title', 0.97, false),
				read('a brass and copper tale from the makers of the night garden', 'Tagline', 0.91, true),
				read('STARRING ADA MERIDIAN OTTO VANCE LIN BRAMBLE', 'Billing', 0.88, true),
				read('BRASSWORKS PICTURES', 'Studio', 0.93, true),
				read('directed by Imre Holt', 'Director', 0.86, true),
				read('IN CINEMAS SPRING', 'Unclassified', 0.79, true),
				read('PG-13', 'Rating', 0.95, true),
				read('QUIL', 'Unclassified', 0.61, false, 'Repeated title reading · Ignored'),
				read('music by Sorrel Pike', 'Billing', 0.74, true),
				read('written by Imre Holt and Dana Coyle', 'Billing', 0.7, true),
				read('produced by Halden Fry, Mira Toft, Joss Abernathy-Kettering', 'Billing', 0.66, true),
				read('a', 'Unclassified', 0.52, false),
				read('NIGHT GARDEN', 'Unclassified', 0.68, true),
				read('www.zephyrquill-the-movie.example', 'Unclassified', 0.72, true),
				read('IMAX', 'Unclassified', 0.9, true),
				read('#ZephyrQuill', 'Unclassified', 0.77, true),
				read('soundtrack available', 'Unclassified', 0.64, true),
				read('Q', 'Unclassified', 0.55, false)
			],
			text_summary: [
				{ label: 'Counted', value: '14' },
				{ label: 'Allowed', value: '0' }
			]
		};
	} else if (candidate.group === 'other_text') {
		found = {
			sentence: 'More text than the profile allows.',
			text_summary: [
				{ label: 'Counted', value: '2' },
				{ label: 'Allowed', value: '0' }
			],
			regions: [
				title,
				{
					text: 'a brass and copper tale',
					confidence: 0.93,
					kind: 'Tagline',
					counted: true,
					note: null,
					polygon: BOX(70, 60, 360, 40)
				},
				{
					text: 'studio mark',
					confidence: 0.88,
					kind: 'Studio',
					counted: true,
					note: null,
					polygon: BOX(180, 690, 140, 28)
				},
				{
					text: 'QUIL',
					confidence: 0.61,
					kind: 'Unclassified',
					counted: false,
					note: 'Repeated title reading · Ignored',
					polygon: BOX(250, 575, 150, 60)
				}
			],
			title_area: TITLE_AREA
		};
	} else if (candidate.group === 'quality_floor') {
		found = {
			sentence:
				'Aesthetic score below the minimum, and the taste match is not strong enough for the lower minimum.',
			lines: [
				{ label: 'Aesthetic score', value: '3.88' },
				{ label: 'Minimum aesthetic score', value: '4.5' }
			],
			missing: ['Minimum for a strong taste match']
		};
	} else if (candidate.group === 'no_title') {
		found = {
			sentence: 'Text was detected, but none matched the title.',
			lines: [{ label: 'Expected title', value: lookedFor }],
			regions: [
				{
					text: 'copper',
					confidence: 0.9,
					kind: 'Unclassified',
					counted: null,
					note: null,
					polygon: BOX(100, 100, 120, 30)
				}
			]
		};
	} else if (candidate.group === 'duplicate') {
		found = {
			sentence: 'Identical file to another poster, which was kept.',
			lines: [{ label: 'Same as', value: 'r12-1201.jpg' }],
			same_as: 1201
		};
	} else if (candidate.group === 'not_processed') {
		found = {
			sentence: 'Download failed.',
			lines: [{ label: 'Error', value: 'made-up timeout' }]
		};
	} else {
		found = {
			sentence: 'Unknown reason.',
			lines: [{ label: 'Reason code', value: candidate.reason }]
		};
	}
	const evidence = { ...base, ...found };
	if (oldReader) {
		evidence.regions = evidence.regions.map((r) => ({ ...r, polygon: null }));
		if (evidence.title_area || found.regions?.some((r) => r.polygon))
			evidence.drawable_note = 'Text positions: Unavailable (earlier text reader)';
		evidence.title_area = null;
	}
	return evidence;
}

/** `large`: the run kept a large copy of it; `parts`: its archive still says what its score
 *  is made of (`'many'`: in eleven parts); `reason`: why a candidate with no rank was removed. */
function candidateRow(
	runId,
	id,
	rank,
	stack,
	{
		sha = true,
		pick = false,
		large = false,
		parts = true,
		reason = 'text_heavy',
		provider = 'tmdb',
		creator = null
	} = {}
) {
	const score = rank === null ? null : 0.95 - rank / 50;
	const [group, short] = groupOf(rank, rank === null ? reason : null);
	return {
		id,
		source_file: provider === 'tmdb' ? `r${runId}-${id}.jpg` : `${provider}-r${runId}-${id}.jpg`,
		provider,
		creator,
		sha256: sha ? String(id).padStart(64, 'c') : null,
		stage_reached: rank === null ? 'style_gate' : 'ranked',
		gate_decision: rank === null ? 'reject' : 'pass',
		rejection_reason: rank === null ? reason : null,
		rank,
		final_score: score,
		stack,
		is_pick: pick,
		image_url: sha ? `/api/runs/${runId}/candidates/${id}/image` : null,
		large_image_url: sha && large ? `/api/runs/${runId}/candidates/${id}/image/large` : null,
		score_parts:
			score === null || !parts
				? null
				: parts === 'many'
					? manyScoreParts(score)
					: scoreParts(score),
		group,
		reason: short
	};
}

function runRow(id, movieId, state, candidates, extra = {}) {
	const ranked = candidates.filter((c) => c.rank !== null).length;
	return {
		id,
		movie_id: movieId,
		job_id: 200 + id,
		run_type: 'ranked',
		state,
		run_folder: `000000${id}-film`,
		engine_run_id: `r${id}`,
		engine_status: ranked ? 'completed' : 'flagged_manual',
		scorer_name: 'weighted',
		ai_model: 'clip-vit-b-32',
		profile_sha256: 'e'.repeat(64),
		counts: {},
		stages: [],
		candidate_count: candidates.length,
		ranked_count: ranked,
		error: null,
		started_at: iso(NOW - (100 - id) * 60_000),
		finished_at: state === 'running' ? null : iso(NOW - (100 - id) * 60_000 + 20_000),
		masked: false,
		residual_id: null,
		blind: true,
		reviewed: false,
		policy_deployed: false,
		candidates,
		...extra
	};
}

/** Run 12 (Film 05) has six designs: three stacks of two, one never downloaded, and two
 *  alone. Its rank 4 (1204, design 3) has eleven score parts, the others five. It kept a large copy of both variants of its first design and of no other, and
 *  its last design has no score breakdown. Run 13 (Film 06) has three, and the deploy policy wrote its pick. Run 10 is Film
 *  05's older run, 16 is still running, and 17 ranked nothing. */
function reviewRuns() {
	return {
		10: runRow(10, 5, 'completed', [candidateRow(10, 1001, 1, '1A', { pick: true })]),
		12: runRow(12, 5, 'completed', [
			candidateRow(12, 1201, 1, '1A', { pick: true, large: true }),
			candidateRow(12, 1202, 2, '2A'),
			candidateRow(12, 1203, 3, '1B', { large: true }),
			candidateRow(12, 1204, 4, '3A', { parts: 'many' }),
			candidateRow(12, 1205, 5, '2B'),
			candidateRow(12, 1206, 6, '4A', { sha: false }),
			candidateRow(12, 1207, 7, '5A'),
			candidateRow(12, 1208, 8, '3B'),
			candidateRow(12, 1209, 9, null, { parts: false }),
			candidateRow(12, 1210, null, null),
			candidateRow(12, 1211, null, null),
			candidateRow(12, 1212, null, null, { reason: 'aesthetic_floor' }),
			candidateRow(12, 1213, null, null, { reason: 'aesthetic_floor' }),
			candidateRow(12, 1214, null, null, { reason: 'no_title' }),
			candidateRow(12, 1215, null, null, { reason: 'dedup_sha256' }),
			candidateRow(12, 1216, null, null, { reason: 'download_error: timed out', sha: false }),
			candidateRow(12, 1217, null, null, { reason: 'brand_new_gate' })
		]),
		13: runRow(
			13,
			6,
			'completed',
			[
				candidateRow(13, 1301, 1, '1A', { pick: true }),
				candidateRow(13, 1302, 2, '2A', { provider: 'mediux', creator: 'sexten' }),
				candidateRow(13, 1303, 3, '3A', { provider: 'fanart' })
			],
			{
				blind: false,
				policy_deployed: true,
				providers: {
					tmdb: { state: 'asked', reason: null, found: 1, downloaded: 1, errors: 0 },
					fanart: { state: 'asked', reason: null, found: 1, downloaded: 1, errors: 0 },
					mediux: { state: 'asked', reason: null, found: 1, downloaded: 1, errors: 0 }
				}
			}
		),
		16: runRow(16, 7, 'running', []),
		17: runRow(17, 8, 'completed', [candidateRow(17, 1701, null, null)]),
		// A blind evaluation's masked run of Heat: read-only, never the latest run.
		20: runRow(
			20,
			1,
			'completed',
			[
				candidateRow(20, 2001, 1, '1A', { pick: true }),
				candidateRow(20, 2002, 2, '2A'),
				candidateRow(20, 2003, 3, '2B')
			],
			{ masked: true }
		)
	};
}

/** A poster an unranked run shows, by its design and place ("3B"): nothing checked or ranked it.
 *  Without a design it is one the sources gave and the run skipped. */
function shownRow(runId, id, stack, { size = [2000, 3000], ...rest } = {}) {
	const row = candidateRow(runId, id, null, stack, { reason: 'too_small', ...rest });
	return stack === null
		? { ...row, sha256: null, image_url: null, size: null }
		: {
				...row,
				stage_reached: 'designs',
				gate_decision: null,
				rejection_reason: null,
				group: 'shown',
				reason: null,
				size: { width: size[0], height: size[1] }
			};
}

function unrankedRow(id, movieId, candidates) {
	const shown = candidates.filter((c) => c.group === 'shown');
	const source = (provider) => {
		const found = shown.filter((c) => c.provider === provider).length;
		return { state: 'asked', reason: null, found, downloaded: found, errors: 0 };
	};
	return runRow(id, movieId, 'completed', candidates, {
		run_type: 'unranked',
		engine_status: 'completed',
		scorer_name: null,
		ai_model: null,
		profile_sha256: null,
		counts: {
			posters: shown.length,
			designs: new Set(shown.map((c) => parseInt(c.stack, 10))).size
		},
		ranked_count: null,
		blind: null,
		providers: { tmdb: source('tmdb'), fanart: source('fanart'), mediux: source('mediux') }
	});
}

/** `?unranked=1`: run 18 (Film 09) is unranked and awaits a choice: nine posters in six
 *  designs from three sources, and one skipped. Film 10's poster was chosen from its
 *  unranked run 19. Runs are unranked from now on. */
function seedUnranked() {
	state.appSettings.run_type = 'unranked';
	const mediux = { provider: 'mediux', creator: 'sexten' };
	state.runs[18] = unrankedRow(18, 9, [
		shownRow(18, 1801, '1A'),
		shownRow(18, 1802, '1B', { size: [1000, 1500] }),
		shownRow(18, 1803, '1C', mediux),
		shownRow(18, 1804, '2A'),
		shownRow(18, 1805, '3A', { provider: 'fanart', size: [1000, 1426] }),
		shownRow(18, 1806, '3B', mediux),
		shownRow(18, 1807, '4A'),
		shownRow(18, 1808, '5A'),
		shownRow(18, 1809, '6A', mediux),
		shownRow(18, 1810, null)
	]);
	state.runs[19] = unrankedRow(19, 10, [
		shownRow(19, 1901, '1A'),
		shownRow(19, 1902, '2A', mediux)
	]);
	state.movies.find((m) => m.id === 9).latest_run_id = 18;
	const film = state.movies.find((m) => m.id === 10);
	Object.assign(film, { latest_run_id: 19, poster_origin: 'marquee', poster_unranked: true });
	film.poster.origin = 'marquee';
	const { status } = recordFeedback(state.runs[19], {
		action: 'select',
		candidate_id: 1902,
		idempotency_key: 'seeded-select',
		deploy: false
	});
	if (status !== 201) throw new Error('The seeded choice was refused');
	// Its rebuild is long over.
	state.jobs = state.jobs.filter((j) => j.kind !== 'taste_rebuild');
	state.deployments.unshift({
		...state.deployments[0],
		id: 4,
		movie_id: 10,
		run_type: 'unranked',
		run_id: 19,
		candidate_id: 1902,
		source_file: 'mediux-r19-1902.jpg',
		provider: 'mediux',
		creator: 'sexten',
		new_sha256: film.poster.sha256,
		previous_sha256: 'f'.repeat(64),
		previous_origin: 'library'
	});
	const job = addJob(state, 'poster_run', { movie_id: 9 }, { state: 'succeeded', auto: false });
	job.result = {
		run_id: 18,
		run_type: 'unranked',
		posters: 9,
		designs: 6,
		counts: { posters: 9, designs: 6 },
		stages: [
			{ stage: 'fetch', seconds: 3.1, survivors: 9 },
			{ stage: 'sha256', seconds: 0.01, survivors: 9 },
			{ stage: 'designs', seconds: 1.2, survivors: 9 }
		]
	};
}

// ── Blind evaluations and the residual ────────────────────────────────────

function evalTally(values = {}) {
	return {
		evaluated: 0,
		ranked: 0,
		gated: 0,
		gated_by: {},
		not_offered: 0,
		failed: 0,
		exact: 0,
		same_design: 0,
		top3: 0,
		top5: 0,
		median_card: null,
		mean_reciprocal_card: null,
		...values
	};
}

function evaluationRow(id, jobId, values = {}) {
	return {
		id,
		job_id: jobId,
		state: 'succeeded',
		profile_id: 2,
		profile_sha256: '670b7c07'.padEnd(64, '0'),
		residual_id: null,
		scorer: 'weighted',
		movies: 4,
		queued: 4,
		results: 4,
		not_run: 0,
		progress: { succeeded: 4 },
		created_at: iso(NOW - (10 - id) * 3_600_000),
		finished_at: iso(NOW - (10 - id) * 3_600_000 + 1_800_000),
		summary: { seed: evalTally(), feedback: evalTally(), all: evalTally() },
		...values
	};
}

/** The four results the fake gives an evaluation: Heat (its masked run is run 20), Alien,
 *  Arrival, and Moon, one of each outcome, and a feedback exemplar for Film 05. */
function evaluationResults(evaluationId) {
	const base = {
		exemplar_source: 'seed',
		matched_by: 'cosine',
		match_cosine: null,
		best_cosine: null,
		best_file: null,
		unembedded: 0,
		rank: null,
		ranked_count: null,
		card: null,
		cards: null,
		pick_file: null,
		pick_is_match: null,
		same_design: null,
		stage: null,
		reason: null,
		match_file: null,
		match_image_url: null,
		pick_image_url: null,
		run_id: null
	};
	const row = (movieId, title, year, values) => ({
		...base,
		movie_id: movieId,
		title,
		year,
		exemplar_id: movieId,
		exemplar_image_url: `/api/taste/exemplars/${movieId}/image`,
		...values
	});
	return [
		row(3, 'Arrival', 2016, {
			outcome: 'gated',
			match_file: 'g.jpg',
			match_cosine: 0.99,
			stage: 'ocr',
			reason: 'text_heavy'
		}),
		row(5, 'Film 05', 1955, {
			exemplar_source: 'feedback',
			matched_by: 'file',
			outcome: 'ranked',
			match_file: 'f.jpg',
			rank: 1,
			ranked_count: 9,
			card: 1,
			cards: 6,
			pick_file: 'f.jpg',
			pick_is_match: true,
			same_design: true
		}),
		row(1, 'Heat', 1995, {
			outcome: 'ranked',
			run_id: evaluationId === 2 ? 20 : null,
			match_file: 'r20-2003.jpg',
			match_cosine: 0.97,
			rank: 3,
			ranked_count: 3,
			card: 2,
			cards: 2,
			pick_file: 'r20-2001.jpg',
			pick_is_match: false,
			same_design: false,
			match_image_url: evaluationId === 2 ? '/api/runs/20/candidates/2003/image' : null,
			pick_image_url: evaluationId === 2 ? '/api/runs/20/candidates/2001/image' : null
		}),
		row(4, 'Moon', 2009, { outcome: 'not_offered', matched_by: null, best_cosine: 0.81 })
	];
}

function summarize(rows) {
	const tally = (subset) => {
		const t = evalTally({ evaluated: subset.length });
		const cards = [];
		for (const r of subset) {
			if (r.outcome === 'ranked') {
				t.ranked += 1;
				if (r.pick_is_match) t.exact += 1;
				if (r.same_design) t.same_design += 1;
				if (r.card <= 3) t.top3 += 1;
				if (r.card <= 5) t.top5 += 1;
				cards.push(r.card);
			} else if (r.outcome === 'gated') {
				t.gated += 1;
				const key = `${r.stage}: ${r.reason}`;
				t.gated_by[key] = (t.gated_by[key] ?? 0) + 1;
			} else if (r.outcome === 'not_offered') t.not_offered += 1;
			else t.failed += 1;
		}
		return t;
	};
	return {
		seed: tally(rows.filter((r) => r.exemplar_source === 'seed')),
		feedback: tally(rows.filter((r) => r.exemplar_source === 'feedback')),
		all: tally(rows)
	};
}

/** A "Rerun all" batch of 60 movies' runs: `running` has 12 succeeded, one running (auto: it
 *  moves on by itself, and the next queued one after it), and the rest queued; `done` has
 *  every child succeeded but one failed. Its children are movies 1 to 60 (Heat, Alien,
 *  Arrival, Moon, then Film 05 to Film 60). */
function seedBatch(state, how) {
	const batch = addJob(
		state,
		'batch',
		{ movies: 60, rerun: true },
		{ state: how === 'done' ? 'failed' : 'running', auto: false }
	);
	batch.started_at = iso(Date.now() - 220_000);
	const films = state.movies.filter((m) => m.id <= 60).slice(0, 60);
	films.forEach((movie, index) => {
		let jobState = 'queued';
		if (how === 'done') jobState = index === 0 ? 'failed' : 'succeeded';
		else if (index < 12) jobState = 'succeeded';
		else if (index === 12) jobState = 'running';
		const child = addJob(
			state,
			'poster_run',
			{ movie_id: movie.id },
			{
				state: jobState,
				auto: how !== 'done' && index >= 12 && index <= 13,
				error: jobState === 'failed' ? 'TMDB did not answer' : null
			}
		);
		child.parent_id = batch.id;
		// The failed one was allowed one attempt: its issue line says nothing about attempts.
		if (jobState === 'failed') child.max_attempts = 1;
		if (jobState === 'succeeded')
			child.result = { run_id: 11, counts: { downloaded: 40 + index, ranked: 10 + index } };
		if (jobState === 'running')
			child.progress = { current: null, total: null, message: 'ocr progress' };
	});
	if (how === 'done') Object.assign(batch, { finished_at: iso(Date.now()) });
}

/** Give the fake's evaluations: none, two finished ones, those and one running, or those and
 * a newer cancelled one and a newer failed one (`stopped`). */
function seedEvaluations(state, how) {
	if (how === 'finished' || how === 'running' || how === 'stopped') {
		const first = addJob(state, 'batch', { evaluation_id: 1 }, { state: 'succeeded', auto: false });
		const second = addJob(
			state,
			'batch',
			{ evaluation_id: 2 },
			{ state: 'succeeded', auto: false }
		);
		const firstRows = evaluationResults(1).slice(0, 3);
		state.evaluationResults[1] = firstRows;
		state.evaluationResults[2] = evaluationResults(2);
		state.evaluations.push(
			evaluationRow(1, first.id, {
				movies: 3,
				queued: 3,
				results: 3,
				summary: summarize(firstRows)
			}),
			evaluationRow(2, second.id, { summary: summarize(state.evaluationResults[2]) })
		);
	}
	if (how === 'stopped') {
		for (const [id, jobState] of [
			[3, 'cancelled'],
			[4, 'failed']
		]) {
			const batch = addJob(state, 'batch', { evaluation_id: id }, { state: jobState, auto: false });
			state.evaluationResults[id] = evaluationResults(id).slice(0, 1);
			state.evaluations.push(evaluationRow(id, batch.id, { results: 1 }));
		}
	}
	if (how === 'running') {
		const batch = addJob(state, 'batch', { evaluation_id: 3 }, { state: 'running', auto: false });
		const child = addJob(
			state,
			'poster_run_masked',
			{ movie_id: 1, evaluation_id: 3 },
			{ state: 'running', auto: false }
		);
		child.parent_id = batch.id;
		state.evaluationResults[3] = evaluationResults(3).slice(0, 1);
		state.evaluations.push(
			evaluationRow(3, batch.id, {
				state: 'running',
				results: 1,
				finished_at: null,
				progress: { succeeded: 1, running: 1, queued: 2 },
				summary: summarize(state.evaluationResults[3])
			})
		);
	}
}

function publicEvaluation(row) {
	const job = state.jobs.find((j) => j.id === row.job_id);
	const rows = state.evaluationResults[row.id] ?? [];
	const jobState = job?.state ?? 'unknown';
	return {
		...row,
		state: jobState,
		finished_at: job?.finished_at ?? null,
		results: rows.length,
		not_run: jobState === 'running' ? 0 : Math.max(0, row.queued - rows.length),
		summary: summarize(rows)
	};
}

function residualState(how) {
	const base = {
		subjects: 0,
		pairs: 0,
		min_subjects: 25,
		min_pairs: 200,
		trained: false,
		scorer: 'auto',
		in_use: false,
		why: 'Not trained yet · Next training: Next rebuild',
		active: null,
		last_training: null,
		missing: { subjects: 25, pairs: 200 }
	};
	if (how === 'refused')
		return {
			...base,
			subjects: 30,
			pairs: 840,
			missing: { subjects: 0, pairs: 0 },
			trained: true,
			why: 'Last training: No change (No better than the ranking weights on held-out movies)',
			last_training: {
				id: 2,
				at: iso(NOW - 600_000),
				outcome: 'no_change',
				reason: 'no_held_out_improvement',
				subjects: 30,
				pairs: 840,
				profile_id: 2
			}
		};
	if (how !== 'active') return base;
	return {
		...base,
		subjects: 30,
		pairs: 840,
		trained: true,
		in_use: true,
		why: 'Trained for the taste profile in use',
		active: {
			id: 4,
			trained_at: iso(NOW - 600_000),
			profile_id: 2,
			subjects: 30,
			pairs: 840,
			baseline_accuracy: 0.62,
			candidate_accuracy: 0.81,
			held_out_subjects: 6,
			held_out_pairs: 168,
			weights: { title_colorfulness: 2.4, knn_sim: -0.3, aesthetic: 0.1 }
		},
		last_training: {
			id: 4,
			at: iso(NOW - 600_000),
			outcome: 'activate',
			reason: null,
			subjects: 30,
			pairs: 840,
			profile_id: 2
		},
		missing: { subjects: 0, pairs: 0 }
	};
}

function seedExemplars(movies) {
	return movies.map((movie, i) => ({
		id: i + 1,
		movie_id: movie.id,
		title: movie.title,
		year: movie.year,
		polarity: 'positive',
		weight: 1,
		source: 'seed',
		event_id: null,
		state: i === 1 ? 'superseded' : 'active',
		sha256: String(i + 1).padStart(64, 'd'),
		staged_name: `${movie.title} (${movie.year})`,
		source_file: null,
		replaced_exemplar_id: null,
		created_at: iso(NOW - 86_400_000),
		updated_at: iso(NOW - 86_400_000),
		ended_at: i === 1 ? iso(NOW - 3_600_000) : null,
		ended_by_event_id: null,
		image_url: `/api/taste/exemplars/${i + 1}/image`
	}));
}

/** The run a movie's feedback goes to: its latest completed one. */
function latestCompleted(movieId) {
	const ids = Object.values(state.runs)
		.filter((r) => r.movie_id === movieId && r.state === 'completed')
		.map((r) => r.id);
	return ids.length ? Math.max(...ids) : null;
}

function standing(runId) {
	return state.feedback.some(
		(e) => e.run_id === runId && e.action !== 'revoke' && e.revoked_by === null
	);
}

/** What a run has to choose from: its ranked posters, or all an unranked run shows. */
const offered = (run) => run.candidates.filter((c) => c.rank !== null || c.group === 'shown');

/** How many designs a run's ranked candidates make: one per stack, one per poster in none. */
function designsOf(run) {
	const keys = offered(run).map((c) => /^(\d+)/.exec(c.stack ?? '')?.[1] ?? `c${c.id}`);
	return new Set(keys).size;
}

/** Movies with a run of the product loop queued or running: the review list leaves them out
 *  until the run finishes. */
function moviesBeingRun() {
	return new Set(
		state.jobs
			.filter((j) => j.kind === 'poster_run' && ['queued', 'running'].includes(j.state))
			.map((j) => j.payload.movie_id)
	);
}

/** The movies with a run running, and queued: what the review list and its summary count. */
function runsInPipeline() {
	const movies = (jobState) =>
		new Set(
			state.jobs
				.filter((j) => j.kind === 'poster_run' && j.state === jobState)
				.map((j) => j.payload.movie_id)
		).size;
	return { running: movies('running'), queued: movies('queued') };
}

/** What a finished run leaves: a completed one that awaits a review, ranked or unranked as the
 *  run type said when it started. It takes the place of the one the movie had. */
function leaveRun(job, now) {
	const movie = state.movies.find((m) => m.id === job.payload.movie_id);
	if (!movie) return;
	const id = state.nextRun++;
	const unranked = job.runType === 'unranked';
	const candidates = ['1A', '2A', '2B', '3A', '4A'].map((stack, i) =>
		unranked
			? shownRow(id, id * 100 + i + 1, stack)
			: candidateRow(id, id * 100 + i + 1, i + 1, stack, { pick: i === 0 })
	);
	const run = unranked
		? unrankedRow(id, movie.id, candidates)
		: runRow(id, movie.id, 'completed', candidates);
	state.runs[id] = {
		...run,
		job_id: job.id,
		started_at: job.started_at,
		finished_at: now,
		blind: unranked ? null : true
	};
	movie.latest_run_id = id;
}

// ── Jump start ─────────────────────────────────────────────────────────────

const LOCKED = {
	detail: 'Run type: Locked to Unranked until jump start is complete',
	code: 'jump_start_active'
};

/** No profile was ever built: one built now would be the installation's first. */
const isFirstProfile = () => Boolean(state.noProfile) && !state.lostProfile;
const likedNow = () =>
	state.exemplars.filter((x) => x.polarity === 'positive' && x.state === 'active').length;
const underWay = (kind, more = () => true) =>
	state.jobs.some((j) => j.kind === kind && ['queued', 'running'].includes(j.state) && more(j));
const isRead = (job) => job.payload.build === false;
const newestOf = (kind, more = () => true) =>
	state.jobs.filter((j) => j.kind === kind && more(j)).sort((a, b) => b.id - a.id)[0];

/** Movies that can be run: Moon (4) has no TMDB details. */
const runnable = () => state.movies.filter((m) => m.has_file && m.id !== 4);

/** The movies the queue may take: never run, none liked, none on its way, and none that holds a
 *  library poster when the owner said those are their own. */
function openMovies() {
	const busy = moviesBeingRun();
	const liked = new Set(
		state.exemplars
			.filter((x) => x.polarity === 'positive' && x.state === 'active')
			.map((x) => x.movie_id)
	);
	return runnable().filter(
		(m) =>
			!busy.has(m.id) &&
			!liked.has(m.id) &&
			latestCompleted(m.id) === null &&
			!(state.jump.handPicked && m.poster_origin === 'library')
	);
}

/** Why a finished job left nothing behind, as the API words it. */
function leftNothing(job) {
	if (job?.state === 'cancelled') return 'Canceled';
	if (job?.state === 'failed') return job.error;
	return job?.state === 'succeeded' ? (job.result?.skipped ?? null) : null;
}

function jumpProblem() {
	if (likedNow() >= state.target) {
		const reason = leftNothing(newestOf('taste_rebuild'));
		return reason && { kind: 'profile', text: `Taste profile: Not built: ${reason}` };
	}
	const reason = state.jump.handPicked ? leftNothing(newestOf('taste_seed', isRead)) : null;
	return reason && { kind: 'library', text: `Library posters: Not read: ${reason}` };
}

function jumpStatus() {
	const active = state.jump.state === 'active';
	const building = underWay('taste_rebuild') ? 'building' : 'collecting';
	const phase = !active ? null : state.noProfile ? building : 'ready';
	return {
		state: state.jump.state,
		phase,
		target: state.target,
		liked: likedNow(),
		movies: runnable().length,
		available: openMovies().length,
		hand_picked: state.jump.handPicked,
		library_posters: seedMovieIds().length,
		reading: underWay('taste_seed', isRead),
		locked: active && phase !== 'ready',
		problem: phase === 'collecting' ? jumpProblem() || null : null
	};
}

/** Keep a fifth more runs than posters are missing in play. The API draws them at random; here
 *  they are the first in the library, so a test knows them. */
function topUp() {
	const { phase, reading } = jumpStatus();
	if (phase !== 'collecting' || reading) return;
	const wanted = Math.ceil(Math.max(state.target - likedNow(), 0) * 1.2);
	const short = wanted - pendingReviews().length - moviesBeingRun().size;
	const drawn = openMovies().slice(0, Math.max(short, 0));
	if (drawn.length === 0) return;
	const payload = { scope: 'jump-start', movies: drawn.length };
	const parent = addJob(state, 'batch', payload, { state: 'running', auto: false });
	for (const movie of drawn)
		addJob(state, 'poster_run', { movie_id: movie.id }).parent_id = parent.id;
	state.jump.batches.push(parent.id);
}

/** The library's posters become training posters, and nothing is built from them. */
function likeLibrary(movieIds) {
	const has = new Set(state.exemplars.map((x) => x.movie_id));
	const rows = seedExemplars(
		state.movies.filter((m) => movieIds.includes(m.id) && !has.has(m.id))
	).map((row) => ({ ...row, state: 'active', ended_at: null, id: state.nextExemplar++ }));
	state.exemplars.push(...rows);
}

function startJump(body) {
	const answer = body.hand_picked ?? state.jump.handPicked;
	const first = state.jump.state === 'off';
	const posters = seedMovieIds().length;
	const refuse = (detail, status = 409) => ({ status, body: { detail } });
	if (!isFirstProfile()) return refuse('Not started: A taste profile exists');
	if (answer === null && posters > 0) return refuse('Hand-picked: Required', 422);
	if (answer && first && posters === 0) return refuse(`Not started: ${seedPreview().refusal}`);
	if (answer && first && posters >= state.target && seedPreview().refusal === null)
		return refuse(
			`Not started: ${posters} hand-picked library posters are enough. Build the taste profile from them.`
		);
	const wasRead = newestOf('taste_seed', isRead)?.state === 'succeeded';
	if (answer && posters > 0 && !wasRead && !underWay('taste_seed'))
		addJob(state, 'taste_seed', { build: false });
	Object.assign(state.jump, { state: 'active', handPicked: answer });
	state.appSettings.run_type = 'unranked';
	topUp();
	return { status: 200, body: jumpStatus() };
}

function stopJump() {
	const refuse = (detail) => ({ status: 409, body: { detail } });
	if (state.jump.state !== 'active') return refuse('Not stopped: Jump start is not active');
	if (!state.noProfile) return refuse('Not stopped: A taste profile exists');
	state.jump.state = 'stopped';
	const now = new Date().toISOString();
	for (const job of state.jobs) {
		const ours =
			state.jump.batches.includes(job.parent_id) || (job.kind === 'taste_seed' && isRead(job));
		if (!ours || job.state !== 'queued') continue;
		Object.assign(job, { state: 'cancelled', finished_at: now, updated_at: now, auto: false });
		addEvent(state, job.id, 'cancelled');
	}
	return { status: 200, body: jumpStatus() };
}

function finishJump(body) {
	const refuse = (detail) => ({ status: 409, body: { detail } });
	if (state.noProfile) return refuse('Not saved: The taste profile is not built');
	if (state.jump.state !== 'active') return refuse('Not saved: Jump start is not active');
	state.jump.state = 'complete';
	state.appSettings.run_type = body.run_type;
	return { status: 200, body: jumpStatus() };
}

function routeJumpStart(req, res, path, method) {
	if (path === '/api/jump-start' && method === 'GET') return send(res, 200, jumpStatus());
	const act = {
		'/api/jump-start/start': startJump,
		'/api/jump-start/stop': stopJump,
		'/api/jump-start/finish': finishJump
	}[path];
	if (!act || method !== 'POST') return null;
	const { status, body } = act(req.body ?? {});
	return send(res, status, body);
}

/** The movie as the API gives it: `awaiting_review` is whether the review list holds it. */
function withReview(movie, waiting = new Set(pendingReviews().map((p) => p.movie_id))) {
	return {
		...movie,
		awaiting_review: waiting.has(movie.id),
		has_text_settings: hasOwnText(movie.id)
	};
}

/** The movies a batch of runs would cover, by scope, as `artwork/runs.py` decides. Moon (4)
 *  has no TMDB details, so no scope covers it. */
function scopeMovieIds(scope) {
	const eligible = state.movies.filter((m) => m.id !== 4);
	const waiting = new Set(pendingReviews().map((p) => p.movie_id));
	const busy = moviesBeingRun();
	const ran = (m) => Object.values(state.runs).some((r) => r.movie_id === m.id && !r.masked);
	const rules = {
		all: () => true,
		'never-run': (m) => !ran(m),
		'no-poster': (m) => m.poster === null,
		'needs-poster': (m) => m.poster === null && !waiting.has(m.id) && !busy.has(m.id)
	};
	const rule = rules[scope];
	return rule ? eligible.filter(rule).map((m) => m.id) : null;
}

/** First candidate image URL per design (up to 6), in rank order. */
function designImageUrls(run) {
	const seen = new Set();
	const urls = [];
	for (const c of offered(run).sort((a, b) => a.rank - b.rank)) {
		const key = /^(\d+)/.exec(c.stack ?? '')?.[1] ?? `c${c.id}`;
		if (seen.has(key)) continue;
		seen.add(key);
		urls.push(c.image_url ?? null);
		if (urls.length >= 6) break;
	}
	return urls;
}

function pendingReviews() {
	const away = moviesBeingRun();
	const movieIds = [...new Set(Object.values(state.runs).map((r) => r.movie_id))].filter(
		(movieId) => !away.has(movieId)
	);
	return movieIds
		.map((movieId) => latestCompleted(movieId))
		.filter((runId) => runId !== null && !standing(runId))
		.map((runId) => {
			const run = state.runs[runId];
			const movie = state.movies.find((m) => m.id === run.movie_id);
			const pick = run.candidates.find((c) => c.is_pick && c.sha256);
			return {
				movie_id: movie.id,
				title: movie.title,
				year: movie.year,
				run_id: run.id,
				run_type: run.run_type,
				ranked: run.ranked_count,
				posters: run.run_type === 'unranked' ? run.counts.posters : null,
				designs: designsOf(run),
				finished_at: run.finished_at,
				policy_deployed: run.policy_deployed,
				blind: run.blind,
				poster: movie.poster,
				pick_image_url: pick ? pick.image_url : null,
				design_image_urls: designImageUrls(run)
			};
		})
		.sort(
			(a, b) =>
				Date.parse(a.finished_at) - Date.parse(b.finished_at) ||
				a.title.localeCompare(b.title) ||
				a.movie_id - b.movie_id
		);
}

function publicRun(run) {
	const policy = runPolicyOf(run.id);
	return {
		text_profile: run.candidates.length > 0 && run.run_type === 'ranked' ? 'Title only' : null,
		...run,
		extra_allowed: [...policy.extra],
		policy_changed: !run.masked && !sameTextPolicy(policy, effectiveTextPolicy(run.movie_id)),
		reviewed: standing(run.id),
		groups: run.run_type === 'unranked' ? [] : groupsOf(run.candidates)
	};
}

function feedbackResult(event, created, ended, reactivated, jobs, status) {
	return {
		status,
		body: {
			event,
			exemplars: { created, ended, reactivated },
			jobs,
			deploy_note: null
		}
	};
}

function newExemplar(event, movie, candidate, polarity, weight) {
	const now = new Date().toISOString();
	const row = {
		id: state.nextExemplar++,
		movie_id: movie.id,
		title: movie.title,
		year: movie.year,
		polarity,
		weight,
		source: 'feedback',
		event_id: event.id,
		state: 'active',
		sha256: candidate.sha256,
		staged_name: polarity === 'positive' ? `${movie.title} (${movie.year})` : null,
		source_file: candidate.source_file,
		replaced_exemplar_id: null,
		created_at: now,
		updated_at: now,
		ended_at: null,
		ended_by_event_id: null,
		image_url: `/api/taste/exemplars/${state.nextExemplar - 1}/image`
	};
	state.exemplars.unshift(row);
	return row;
}

function endExemplar(row, how, eventId) {
	const now = new Date().toISOString();
	Object.assign(row, { state: how, ended_at: now, updated_at: now, ended_by_event_id: eventId });
	return row;
}

/** The answers and their undos but those of these actions. */
const answersBut = (...left) =>
	state.feedback.filter((e) => {
		const of = e.revokes_event_id ? state.feedback.find((x) => x.id === e.revokes_event_id) : e;
		return !left.includes(of.action);
	});
/** What changes the posters the profile learns from: a dismissal does not. */
const teaching = () => answersBut('dismiss');
/** What agreement and the learned correction count: an unranked run offered no top pick. */
const aboutTaste = () => answersBut('select', 'dismiss');

/** The rebuild an answer queues, or null while there has been no profile and there are too few
 *  liked posters for a first one. */
function queueRebuild(payload = {}) {
	if (isFirstProfile() && likedNow() < state.target) return null;
	return addJob(state, 'taste_rebuild', payload).id;
}

/** The movie's liked poster becomes this one; gives the one it replaces, if any. */
function likePoster(event, movie, candidate, weight) {
	const before = state.exemplars.find(
		(x) => x.movie_id === movie.id && x.polarity === 'positive' && x.state === 'active'
	);
	const ended = before ? [endExemplar(before, 'superseded', event.id)] : [];
	return { created: [newExemplar(event, movie, candidate, 'positive', weight)], ended };
}

/** An unranked run's two answers: a poster chosen is liked, a dismissal teaches nothing. */
const UNRANKED_ANSWERS = ['select', 'dismiss'];

function recordChoice(run, movie, body) {
	const refuse = (status, detail) => ({ status, body: { detail } });
	if (run.run_type !== 'unranked') return refuse(409, 'Answer: Only available for an unranked run');
	if (!UNRANKED_ANSWERS.includes(body.action))
		return refuse(409, 'Answer: Not available for an unranked run');
	const extra = ['order', 'hated', 'shown'].filter((key) => (body[key] ?? []).length > 0);
	if (extra.length || (body.action === 'select') !== (body.candidate_id !== undefined))
		return refuse(422, 'Invalid request');
	const chosen = run.candidates.find((c) => c.id === body.candidate_id && c.group === 'shown');
	if (body.action === 'select' && !chosen) return refuse(404, `Poster not in run ${run.id}`);
	const event = {
		id: state.nextFeedback++,
		movie_id: movie.id,
		run_id: run.id,
		action: body.action,
		chosen_source_file: chosen?.source_file ?? null,
		chosen_sha256: chosen?.sha256 ?? null,
		pick_source_file: null,
		profile_sha256: null,
		scorer_name: null,
		blind: null,
		exposed: [],
		context: {},
		revokes_event_id: null,
		revoked_by: null,
		created_at: new Date().toISOString()
	};
	state.feedback.push(event);
	const jobs = { deploy: null, rebuild: null };
	if (chosen && body.deploy !== false)
		jobs.deploy = addJob(state, 'poster_deploy', {
			candidate_id: chosen.id,
			initiated_by: 'owner',
			movie_id: movie.id,
			event_id: event.id
		}).id;
	const { created, ended } = chosen
		? likePoster(event, movie, chosen, 1)
		: { created: [], ended: [] };
	if (chosen) jobs.rebuild = queueRebuild();
	topUp();
	const result = feedbackResult(event, created, ended, [], jobs, 201);
	state.keys[body.idempotency_key] = result.body;
	return result;
}

function recordFeedback(run, body) {
	const used = state.keys[body.idempotency_key];
	if (used) return { status: 200, body: used };
	const movie = state.movies.find((m) => m.id === run.movie_id);
	if (latestCompleted(movie.id) !== run.id)
		return {
			status: 409,
			body: {
				detail: `Run ${run.id} is not the latest run of ${movie.title}. Answer run ${latestCompleted(movie.id)}.`
			}
		};
	if (run.run_type === 'unranked' || UNRANKED_ANSWERS.includes(body.action))
		return recordChoice(run, movie, body);
	const byId = new Map(run.candidates.map((c) => [c.id, c]));
	const pick = run.candidates.find((c) => c.is_pick);
	let action = body.action;
	let chosen = null;
	if (action === 'override') chosen = byId.get(body.candidate_id);
	if (action === 'override' && chosen?.id === pick?.id) action = 'approval';
	if (action === 'approval') chosen = pick;
	if (action === 'rank') chosen = byId.get(body.order?.[0]);
	const shown = (body.shown ?? []).map((id) => byId.get(id));
	if (shown.some((c) => !c))
		return { status: 404, body: { detail: `Poster not in run ${run.id}` } };
	let hated = (body.hated ?? []).map((id) => byId.get(id));
	if (action === 'reject' && hated.length === 0) hated = shown.filter((c) => c.sha256);
	for (const c of [chosen, ...hated].filter(Boolean)) {
		if (!c.sha256)
			return {
				status: 409,
				body: { detail: 'File not downloaded, so the poster cannot be chosen or disliked' }
			};
	}
	const event = {
		id: state.nextFeedback++,
		movie_id: movie.id,
		run_id: run.id,
		action,
		chosen_source_file: chosen?.source_file ?? null,
		chosen_sha256: chosen?.sha256 ?? null,
		pick_source_file: pick?.source_file ?? null,
		profile_sha256: run.profile_sha256,
		scorer_name: 'weighted',
		blind: run.blind,
		exposed: shown.map((c) => ({
			candidate_id: c.source_file,
			sha256: c.sha256,
			baseline_rank: c.rank,
			baseline_score: c.final_score,
			stack: c.stack
		})),
		context: {
			order: (body.order ?? []).map((id) => byId.get(id)?.source_file),
			hated: hated.map((c) => c.source_file),
			selected_candidate: chosen?.source_file ?? null
		},
		revokes_event_id: null,
		revoked_by: null,
		created_at: new Date().toISOString()
	};
	state.feedback.push(event);
	const created = [];
	const ended = [];
	const active = state.exemplars.find(
		(x) => x.movie_id === movie.id && x.polarity === 'positive' && x.state === 'active'
	);
	if (chosen && (action !== 'approval' || !active)) {
		if (active) ended.push(endExemplar(active, 'superseded', event.id));
		created.push(newExemplar(event, movie, chosen, 'positive', action === 'approval' ? 0.75 : 1));
	}
	for (const c of hated.filter((c) => c.rank !== null && c.rank <= 10).slice(0, 8)) {
		created.push(newExemplar(event, movie, c, 'negative', 1));
	}
	const jobs = { deploy: null, rebuild: null };
	if (chosen && action !== 'reject' && body.deploy !== false) {
		jobs.deploy = addJob(state, 'poster_deploy', {
			candidate_id: chosen.id,
			initiated_by: 'owner',
			movie_id: movie.id,
			event_id: event.id
		}).id;
	}
	if (created.length || ended.length) jobs.rebuild = queueRebuild();
	topUp();
	const result = feedbackResult(event, created, ended, [], jobs, 201);
	state.keys[body.idempotency_key] = result.body;
	return result;
}

/** A movie by id: one of the fake library's, or one a map point named. */
function movieOf(id) {
	return state.movies.find((m) => m.id === id) ?? state.otherMovies[id];
}

/** An exemplar by id. A map point that is not among the fake's exemplars becomes one, so
 *  the map's panel can remove it. */
function exemplarOf(id) {
	const found = state.exemplars.find((x) => x.id === id);
	if (found || state.map.mode !== 'ready') return found;
	const point = makePoints(state.map.count).find((p) => p.exemplar_id === id);
	if (!point) return undefined;
	const movieId = 10_000 + id;
	state.otherMovies[movieId] = { id: movieId, title: point.title, year: point.year };
	const row = {
		id,
		movie_id: movieId,
		title: point.title,
		year: point.year,
		polarity: point.liked ? 'positive' : 'negative',
		weight: 1,
		source: point.source,
		event_id: point.event_id,
		state: point.state,
		sha256: String(id).padStart(64, 'e'),
		staged_name: point.liked ? point.title : null,
		source_file: null,
		replaced_exemplar_id: null,
		created_at: iso(NOW - 86_400_000),
		updated_at: iso(NOW - 86_400_000),
		ended_at: null,
		ended_by_event_id: null,
		image_url: point.image_url
	};
	state.exemplars.push(row);
	return row;
}

/** POST /api/taste/exemplars/{id}/remove: stop learning from one active exemplar. */
function removeExemplar(row, body) {
	const used = state.keys[body.idempotency_key];
	if (used) return { status: 200, body: used };
	if (row.state !== 'active')
		return {
			status: 409,
			body: {
				detail: `The poster of ${row.title} is no longer a training poster`
			}
		};
	if (row.polarity === 'positive') {
		const liked = state.exemplars.filter(
			(x) => x.polarity === 'positive' && x.state === 'active'
		).length;
		if (liked - 1 < state.minLiked)
			return {
				status: 409,
				body: {
					detail: `At least ${state.minLiked} liked training posters are required, and there are ${liked}`
				}
			};
	}
	const event = {
		id: state.nextFeedback++,
		movie_id: row.movie_id,
		run_id: null,
		action: 'remove',
		chosen_source_file: null,
		chosen_sha256: null,
		pick_source_file: null,
		profile_sha256: null,
		scorer_name: null,
		blind: null,
		exposed: [],
		context: { exemplar_id: row.id, polarity: row.polarity, sha256: row.sha256 },
		revokes_event_id: null,
		revoked_by: null,
		created_at: new Date().toISOString()
	};
	state.feedback.push(event);
	endExemplar(row, 'removed', event.id);
	const rebuild = addJob(state, 'taste_rebuild', { event_id: event.id }).id;
	const result = feedbackResult(event, [], [row], [], { deploy: null, rebuild }, 201);
	state.keys[body.idempotency_key] = result.body;
	return result;
}

function revokeFeedback(event) {
	const key = `revoke:${event.id}`;
	if (state.keys[key]) return { status: 200, body: state.keys[key] };
	if (event.action === 'revoke')
		return { status: 409, body: { detail: `Answer ${event.id} is an undo and cannot be undone` } };
	if (event.revoked_by !== null)
		return {
			status: 409,
			body: { detail: `Answer ${event.id} is already undone` }
		};
	const revoke = {
		...event,
		id: state.nextFeedback++,
		action: 'revoke',
		chosen_source_file: null,
		chosen_sha256: null,
		exposed: [],
		context: {},
		revokes_event_id: event.id,
		revoked_by: null,
		created_at: new Date().toISOString()
	};
	state.feedback.push(revoke);
	event.revoked_by = revoke.id;
	const ended = state.exemplars
		.filter((x) => x.event_id === event.id && x.state === 'active')
		.map((x) => endExemplar(x, 'revoked', revoke.id));
	// What the event ended comes back; a liked poster only while its movie has none active.
	const reactivated = state.exemplars
		.filter((x) => x.ended_by_event_id === event.id && ['superseded', 'removed'].includes(x.state))
		.filter(
			(x) =>
				x.polarity !== 'positive' ||
				!state.exemplars.some(
					(y) => y.movie_id === x.movie_id && y.polarity === 'positive' && y.state === 'active'
				)
		)
		.map((x) => Object.assign(x, { state: 'active', ended_at: null, ended_by_event_id: null }));
	revoke.context = { reactivated: reactivated.map((x) => x.id) };
	const rebuild = event.action === 'dismiss' ? null : queueRebuild();
	topUp();
	const result = feedbackResult(revoke, [], ended, reactivated, { deploy: null, rebuild }, 201);
	state.keys[key] = result.body;
	return result;
}

const NO_PROFILE = {
	detail: 'No taste profile exists, and a run needs one. Build it on the Taste page.',
	code: 'no_taste_profile'
};
/** Whether a request would start a run: refused while there is no taste profile. */
function startsRun(method, path) {
	if (method !== 'POST') return false;
	if (path === '/api/runs/batch' || path === '/api/taste/evaluations') return true;
	if (/^\/api\/movies\/\d+\/run$/.test(path)) return true;
	const retried = path.match(/^\/api\/jobs\/(\d+)\/retry$/);
	const job = retried && state.jobs.find((j) => j.id === Number(retried[1]));
	return !!job && ['poster_run', 'poster_run_masked'].includes(job.kind);
}

function tasteStatus() {
	const counts = {};
	for (const x of state.exemplars) {
		counts[x.state] ??= {};
		counts[x.state][x.polarity] = (counts[x.state][x.polarity] ?? 0) + 1;
	}
	const tally = () => ({ reviewed: 0, agreed: 0, top3: 0, percent: null });
	const blind = tally();
	const notBlind = tally();
	const seen = new Set();
	for (const e of aboutTaste()) {
		if (['revoke', 'remove'].includes(e.action) || e.revoked_by !== null || seen.has(e.run_id))
			continue;
		seen.add(e.run_id);
		const t = e.blind ? blind : notBlind;
		t.reviewed += 1;
		if (e.action !== 'reject' && e.chosen_source_file === e.pick_source_file) t.agreed += 1;
		const rank = e.exposed.find((x) => x.candidate_id === e.chosen_source_file)?.baseline_rank;
		if (e.action !== 'reject' && rank !== undefined && rank <= 3) t.top3 += 1;
	}
	const active = counts.active ?? {};
	return {
		exemplars: counts,
		profile: isFirstProfile()
			? null
			: {
					id: 2,
					sha256: '670b7c07'.padEnd(64, '0'),
					source: 'rebuild',
					revision: 'f'.repeat(64),
					positives: active.positive ?? 0,
					negatives: active.negative ?? 0,
					created_at: iso(NOW - 7_200_000)
				},
		profile_ready: !state.noProfile,
		revision: teaching().length ? 'a'.repeat(64) : 'f'.repeat(64),
		rebuild_due:
			teaching().length > state.taught && !(isFirstProfile() && likedNow() < state.target),
		agreement: { blind, by_profile: {}, by_month: {}, not_blind: notBlind, unknown: tally() },
		residual: (() => {
			const residual = residualState(state.residual);
			if (state.residual !== 'none') return residual;
			const pairs = seen.size * 3;
			return {
				...residual,
				subjects: seen.size,
				pairs,
				missing: { subjects: 25 - seen.size, pairs: 200 - pairs }
			};
		})(),
		pending_reviews: pendingReviews().length,
		evaluation: (() => {
			// The headline is the latest evaluation that succeeded; cancelled and failed ones
			// stay in the list and on their own pages.
			const done = state.evaluations
				.map(publicEvaluation)
				.filter((e) => e.state === 'succeeded')
				.sort((a, b) => b.id - a.id);
			const running = state.evaluations.map(publicEvaluation).find((e) => e.state === 'running');
			return { latest: done[0] ?? null, previous: done[1] ?? null, running: running ?? null };
		})()
	};
}

function feedbackList(query) {
	const movieId = query.get('movie_id');
	const items = teaching()
		.filter((e) => movieId === null || e.movie_id === Number(movieId))
		.sort((a, b) => b.id - a.id)
		.map((e) => {
			const movie = movieOf(e.movie_id);
			return {
				id: e.id,
				movie_id: e.movie_id,
				title: movie.title,
				year: movie.year,
				run_id: e.run_id,
				action: e.action,
				chosen_source_file: e.chosen_source_file,
				pick_source_file: e.pick_source_file,
				blind: e.blind,
				shown: e.exposed.length,
				context: e.context,
				revokes_event_id: e.revokes_event_id,
				revoked_by: e.revoked_by,
				created_at: e.created_at
			};
		});
	return page(items, query);
}

function systemInfo() {
	const problems = state.systemProblems;
	return {
		version: '0.1.0',
		environment: state.production ? 'production' : 'development',
		schema: { current: problems ? '0004' : '0005', head: '0005', at_head: !problems },
		settings: {
			deploy_policy: state.appSettings.deploy_policy,
			run_new_movies: state.appSettings.run_new_movies,
			sync_interval_minutes: state.appSettings.sync_interval_minutes,
			// In the container the API reports the paths inside it.
			movie_roots: state.production
				? ['/media/movies/1080p', '/media/movies/4K']
				: ['/srv/media/movies/1080p', '/srv/media/movies/4K'],
			data_dir: state.production ? '/data' : '/srv/marquee/data'
		},
		library: {
			movies: state.movies.length,
			movies_with_file: state.movies.length,
			posters: { library: 58, marquee: 1 },
			runs: { completed: 5, running: 1 },
			masked_runs: { completed: 147, failed: 1 },
			deployments: state.deployments.length,
			exemplars: tasteStatus().exemplars,
			preference_events: state.feedback.length
		},
		models: {
			manifest: 'found',
			files: [
				{
					item: 'clip',
					path: 'models/clip-vit-b-32.onnx',
					kind: 'file',
					present: true,
					size_bytes: 351_000_000,
					expected_size_bytes: 351_000_000
				},
				{
					item: 'dinov2',
					path: 'models/dinov2-vits14.onnx',
					kind: 'file',
					present: !problems,
					size_bytes: problems ? null : 88_000_000,
					expected_size_bytes: 88_000_000
				},
				{
					item: 'ocr',
					path: 'models/paddlex',
					kind: 'folder',
					present: true,
					size_bytes: 138_000_000,
					expected_size_bytes: 138_000_000
				}
			]
		},
		last_sync: lastSync(),
		backups: {
			interval_hours: state.appSettings.db_backup_interval_hours,
			keep: state.appSettings.db_backup_keep,
			count: 3,
			total_bytes: 9_000_000,
			newest_at: iso(NOW - (problems ? 72 : 3) * 3_600_000),
			newest_size_bytes: 3_000_000,
			stale: problems,
			last_job: {
				job_id: problems ? 42 : 40,
				state: problems ? 'failed' : 'succeeded',
				created_at: iso(NOW - 3 * 3_600_000),
				finished_at: iso(NOW - 3 * 3_600_000)
			}
		},
		retention: {
			interval_hours: state.appSettings.retention_interval_hours,
			days: state.appSettings.retention_days,
			last_job: {
				job_id: problems ? 43 : 41,
				state: problems ? 'failed' : 'succeeded',
				created_at: iso(NOW - 2 * 3_600_000),
				finished_at: iso(NOW - 2 * 3_600_000)
			},
			freed_items: 12,
			freed_bytes: 4_194_304,
			freed_at: iso(NOW - 26 * 3_600_000)
		},
		storage: {
			runs: 741_000_000,
			backups: 2_000_000,
			cache: 520_000_000,
			ml: 161_000_000,
			models: 572_000_000,
			thumbnails: state.thumbBytes,
			poster_backups: 48_000_000,
			deployed_backups: 12_000_000,
			db_dumps: 21_000_000,
			measured_at: iso(NOW)
		}
	};
}

/** A job's state in words, as the API writes it in a refusal. */
const JOB_STATE_WORDS = {
	queued: 'Queued',
	running: 'Running',
	succeeded: 'Succeeded',
	failed: 'Failed',
	cancelled: 'Canceled'
};

function addEvent(state, jobId, type, message = null) {
	state.events.push({
		id: state.nextEvent++,
		job_id: jobId,
		at: new Date().toISOString(),
		type,
		message,
		data: null
	});
}

const CLASSES = {
	library_sync: 'network',
	poster_run: 'gpu',
	poster_restore: 'media_write',
	poster_recovery: 'media_write',
	poster_deploy: 'media_write',
	taste_rebuild: 'gpu',
	poster_run_masked: 'gpu',
	db_backup: 'maintenance',
	retention: 'maintenance',
	taste_map: 'maintenance',
	batch: 'batch'
};

function addJob(
	state,
	kind,
	payload,
	{ state: jobState = 'queued', auto = true, error = null, finished = false } = {}
) {
	const at = new Date().toISOString();
	// While the fake holds jobs, a job that would move on by itself waits for a release.
	const held = auto && Boolean(state.holdJobs);
	const job = {
		id: state.nextJob++,
		kind,
		job_class: CLASSES[kind] ?? 'network',
		state: jobState,
		priority: 0,
		payload,
		result: jobState === 'succeeded' ? {} : null,
		error,
		progress: null,
		attempt: jobState === 'queued' ? 0 : 1,
		max_attempts: 3,
		run_after: at,
		dedupe_key: null,
		parent_id: null,
		cancel_requested: false,
		created_at: at,
		updated_at: at,
		started_at: jobState === 'queued' ? null : at,
		finished_at: finished || jobState === 'failed' || jobState === 'succeeded' ? at : null,
		auto: auto && !held,
		held
	};
	state.jobs.unshift(job);
	addEvent(state, job.id, 'queued');
	if (jobState !== 'queued') addEvent(state, job.id, 'started');
	if (jobState === 'succeeded') addEvent(state, job.id, 'succeeded');
	if (jobState === 'failed') addEvent(state, job.id, 'failed', error);
	return job;
}

let state = initialState();
state.setupChecks = setupChecksState('passing');
const WORKER_DELAY_MS = Number(process.env.FAKE_WORKER_DELAY_MS ?? 0);

/** A seed job reads the library's posters in a few steps, builds, then imports them as
 *  exemplars, as the worker's job does (its two progress messages are the API's). Returns
 *  true when it moved the job. */
const SEED_READING = 'Reading library posters';
const SEED_BUILDING = 'Building the profile';
function advanceSeed(job, now) {
	const builds = job.payload.build !== false;
	const ids = seedMovieIds();
	const total = ids.length;
	if (job.state === 'queued') {
		Object.assign(job, {
			state: 'running',
			attempt: job.attempt + 1,
			started_at: now,
			updated_at: now,
			progress: { current: 0, total, message: SEED_READING }
		});
		addEvent(state, job.id, 'started');
		return true;
	}
	if (job.state !== 'running') return false;
	const progress = job.progress ?? { current: 0, total, message: SEED_READING };
	if (progress.message === SEED_READING && progress.current < total) {
		const step = Math.max(1, Math.ceil(total / 3));
		job.progress = { ...progress, current: Math.min(total, progress.current + step) };
	} else if (progress.message === SEED_READING && builds) {
		job.progress = { current: 0, total: total, message: SEED_BUILDING };
	} else {
		Object.assign(job, {
			state: 'succeeded',
			finished_at: now,
			updated_at: now,
			progress: null,
			result: builds
				? { skipped: null, reused: false, exemplars: total, profile_id: 1 }
				: { skipped: null, message: `Library posters read: ${total}`, exemplars: total }
		});
		if (builds) {
			if (state.noProfile) state.exemplars = seedExemplars(state.movies);
			state.noProfile = false;
		} else {
			likeLibrary(ids);
			if (likedNow() >= state.target) queueRebuild();
		}
		addEvent(state, job.id, 'succeeded');
		topUp();
	}
	job.updated_at = now;
	return true;
}

/** The movies a seed reads a poster of: those with a library poster, by Radarr's path (the
 *  fake has none: by title). */
function seedMovieIds() {
	return state.movies
		.filter((m) => m.has_file && m.poster_origin === 'library')
		.sort((a, b) => a.title.localeCompare(b.title))
		.map((m) => m.id);
}

function seedPreview() {
	const ids = seedMovieIds();
	const job = state.jobs
		.filter((j) => j.kind === 'taste_seed' && j.payload.build !== false)
		.sort((a, b) => b.id - a.id)[0];
	const exemplars = state.exemplars.length;
	let refusal = null;
	if (exemplars && isFirstProfile())
		refusal = `Training posters: ${exemplars} · Taste profile: Not built`;
	else if (exemplars)
		refusal = `The taste profile is already built from ${exemplars} training posters. Rebuild it instead.`;
	else if (ids.length === 0)
		refusal =
			'No posters named poster found in the movie folders. Set the poster file name in ' +
			'Settings, Automation, then sync the library.';
	return {
		posters: ids.length,
		movie_ids: ids,
		staged: null,
		exemplars,
		refusal,
		job: job ? publicJob(job) : null
	};
}

// Jobs made through the API move on by themselves, like a worker would run them: the oldest
// first (the list holds the newest first).
setInterval(() => {
	for (const job of [...state.jobs].reverse()) {
		if (!job.auto) continue;
		const now = new Date().toISOString();
		if (job.kind === 'taste_seed' && advanceSeed(job, now)) continue;
		if (job.state === 'queued') {
			Object.assign(job, {
				state: 'running',
				attempt: job.attempt + 1,
				started_at: now,
				updated_at: now,
				progress: { current: 1, total: 2, message: 'working' }
			});
			if (job.kind === 'poster_run') job.runType = state.appSettings.run_type;
			addEvent(state, job.id, 'started');
		} else if (job.state === 'running') {
			Object.assign(job, {
				state: 'succeeded',
				finished_at: now,
				updated_at: now,
				progress: null,
				result: { done: true }
			});
			if (job.kind === 'taste_rebuild') {
				if (state.rebuildSkipped) job.result = { skipped: state.rebuildSkipped };
				else Object.assign(state, { noProfile: false, taught: teaching().length });
			}
			addEvent(state, job.id, 'succeeded');
			if (job.kind === 'poster_run') leaveRun(job, now);
			if (['poster_run', 'taste_rebuild', 'library_sync'].includes(job.kind)) topUp();
			if (job.kind === 'batch' && job.payload.evaluation_id) {
				state.evaluationResults[job.payload.evaluation_id] = evaluationResults(
					job.payload.evaluation_id
				);
			}
		}
	}
	// A finished batch is worked out again once a retried child ends, as the API does:
	// succeeded when every child succeeded, with one event, and nothing when unchanged.
	for (const parent of state.jobs) {
		if (parent.kind !== 'batch' || ['queued', 'running'].includes(parent.state)) continue;
		const children = state.jobs.filter((j) => j.parent_id === parent.id);
		if (children.length === 0 || children.some((j) => ['queued', 'running'].includes(j.state)))
			continue;
		const count = (s) => children.filter((j) => j.state === s).length;
		const result = {
			total: children.length,
			succeeded: count('succeeded'),
			failed: count('failed'),
			cancelled: count('cancelled')
		};
		const next =
			result.succeeded === result.total
				? 'succeeded'
				: parent.state === 'cancelled'
					? 'cancelled'
					: 'failed';
		if (next === parent.state && JSON.stringify(result) === JSON.stringify(parent.result ?? {}))
			continue;
		if (next === parent.state && parent.result === null) continue;
		Object.assign(parent, { state: next, result, updated_at: new Date().toISOString() });
		addEvent(state, parent.id, next, 'Updated after a retry');
	}
	// A batch of runs finishes with its last child.
	for (const parent of state.jobs) {
		if (parent.kind !== 'batch' || parent.auto || parent.state !== 'running') continue;
		const children = state.jobs.filter((j) => j.parent_id === parent.id);
		if (children.length === 0 || children.some((j) => ['queued', 'running'].includes(j.state)))
			continue;
		const now = new Date().toISOString();
		Object.assign(parent, { state: 'succeeded', finished_at: now, updated_at: now, result: {} });
		addEvent(state, parent.id, 'succeeded');
	}
}, 700);

// `auto`, `held`, and `runType` are the fake's own; the API has no such fields. `subject` is
// the movie the payload names, as the API gives it.
// eslint-disable-next-line @typescript-eslint/no-unused-vars
const publicJob = ({ auto, held, runType, ...job }) => {
	const movie = state.movies.find((m) => m.id === job.payload?.movie_id);
	return {
		...job,
		dismissed_at: job.dismissed_at ?? null,
		children: job.kind === 'batch' ? childCounts(job.id) : null,
		counts_as_issue: countsAsIssue(job),
		subject: movie ? { movie_id: movie.id, title: movie.title, year: movie.year } : null
	};
};

/** A batch's children by state, as the API counts them. */
function childCounts(parentId) {
	const counts = { queued: 0, running: 0, succeeded: 0, failed: 0, cancelled: 0, total: 0 };
	for (const job of state.jobs) {
		if (job.parent_id !== parentId) continue;
		counts[job.state] += 1;
		counts.total += 1;
	}
	return counts;
}

const KNOWN_KINDS = [...Object.keys(CLASSES).filter((k) => k !== 'batch'), 'health_check'];

/** The API's rule: a failed job counts until it is dismissed or a later job of its kind (and
 *  movie) succeeds; a batch parent and an unknown kind never count. */
function countsAsIssue(job) {
	if (job.state !== 'failed' || job.kind === 'batch' || job.dismissed_at) return false;
	if (!KNOWN_KINDS.includes(job.kind)) return false;
	return !state.jobs.some(
		(other) =>
			other.kind === job.kind &&
			other.state === 'succeeded' &&
			other.finished_at > (job.finished_at ?? '') &&
			(job.payload?.movie_id === undefined || other.payload?.movie_id === job.payload.movie_id)
	);
}

/** What GET /api/worker answers: `state.worker` is `standby` (the default), `offline`, or
 *  `down` (the route fails); a non-batch job running makes it `running`. */
function workerInfo() {
	const count = (s) => state.jobs.filter((j) => j.state === s && j.kind !== 'batch').length;
	const offline = state.worker === 'offline' || state.systemProblems;
	const running = state.jobs.filter((j) => j.state === 'running' && j.kind !== 'batch');
	const issues = [];
	for (const item of state.connections) {
		if (['unreachable', 'key_refused', 'error'].includes(item.status))
			issues.push({
				kind: 'connection',
				connection_kind: item.kind,
				connection_status: item.status
			});
	}
	for (const kind of ['radarr', 'tmdb']) {
		if (!state.connections.some((item) => item.kind === kind))
			issues.push({ kind: 'connection', connection_kind: kind, connection_status: 'not_set' });
	}
	if (state.appSettings.developer_mode) issues.unshift({ kind: 'developer_mode' });
	if (state.folders.source === 'none') issues.push({ kind: 'library_folders' });
	if (state.healthIssue) issues.push({ kind: 'health_check', failed_checks: 2 });
	if (state.backupIssue)
		issues.push({ kind: 'backup', backup_newest_at: iso(NOW - 2 * 86_400_000) });
	for (const job of state.jobs.filter(countsAsIssue))
		issues.push({ kind: 'failed_job', job: publicJob(job) });
	for (const job of state.jobs.filter(
		(j) => j.state === 'queued' && j.attempt > 0 && j.kind !== 'batch'
	))
		issues.push({ kind: 'retry_waiting', job: publicJob(job) });
	return {
		running: !offline,
		since: offline ? null : iso(NOW),
		queued: count('queued'),
		running_jobs: count('running'),
		failed: count('failed'),
		state: offline ? 'offline' : running.length ? 'running' : 'standby',
		gpu: offline ? null : (state.gpu ?? 'asleep'),
		gpu_since: offline ? null : iso(NOW),
		issues: issues.slice(0, 20),
		issues_total: issues.length,
		active: offline ? [] : running.map(publicJob)
	};
}

/** What GET /api/jobs/summary answers, from the fake's jobs, in UTC days. */
function jobSummary(tz) {
	const top = state.jobs.filter((j) => j.parent_id === null);
	const notBatch = state.jobs.filter((j) => j.kind !== 'batch');
	const dayAgo = Date.now() - 86_400_000;
	const recent = notBatch.filter((j) => Date.parse(j.created_at) > dayAgo);
	const days = [];
	for (let n = 13; n >= 0; n -= 1) {
		const day = new Date(Date.now() - n * 86_400_000).toISOString().slice(0, 10);
		const on = notBatch.filter((j) => j.created_at.slice(0, 10) === day);
		days.push({ day, jobs: on.length, failed: on.filter((j) => j.state === 'failed').length });
	}
	return {
		tz: tz || 'UTC',
		chips: {
			total: top.length,
			active: top.filter((j) => ['queued', 'running'].includes(j.state)).length,
			failed: top.filter((j) => j.state === 'failed').length
		},
		last_24h: { jobs: recent.length, failed: recent.filter((j) => j.state === 'failed').length },
		typical_seconds: { poster_run: 18, library_sync: 2 },
		days
	};
}

function send(res, status, body, headers = {}) {
	if (Buffer.isBuffer(body)) {
		res.writeHead(status, {
			'content-type': 'image/png',
			'content-length': body.length,
			...headers
		});
		res.end(body);
		return;
	}
	const text = body === null ? '' : JSON.stringify(body);
	res.writeHead(status, { 'content-type': 'application/json', ...headers });
	res.end(text);
}

const page = (items, query, defaultSize = 50) => {
	const pageNo = Number(query.get('page') ?? 1);
	const size = Number(query.get('page_size') ?? defaultSize);
	return {
		total: items.length,
		page: pageNo,
		page_size: size,
		items: items.slice((pageNo - 1) * size, pageNo * size)
	};
};

function listMovies(query) {
	const waiting = new Set(pendingReviews().map((p) => p.movie_id));
	let items = [...state.movies];
	const q = query.get('q');
	if (q) items = items.filter((m) => m.title.toLowerCase().includes(q.toLowerCase()));
	const includeUnavailable = query.get('include_unavailable') === 'true';
	if (!includeUnavailable) items = items.filter((m) => m.has_file);
	const hasPoster = query.get('has_poster');
	if (hasPoster !== null)
		items = items.filter((m) => (m.poster !== null) === (hasPoster === 'true'));
	const origin = query.get('origin');
	if (origin) items = items.filter((m) => m.poster_origin === origin);
	const hasRun = query.get('has_run');
	if (hasRun !== null)
		items = items.filter((m) => (m.latest_run_id !== null) === (hasRun === 'true'));
	const awaitingReview = query.get('awaiting_review');
	if (awaitingReview !== null)
		items = items.filter((m) => waiting.has(m.id) === (awaitingReview === 'true'));
	if (query.get('text_settings') === 'custom') items = items.filter((m) => hasOwnText(m.id));
	const sort = query.get('sort') ?? 'title';
	const order = query.get('order') ?? (sort === 'title' ? 'asc' : 'desc');
	const dir = order === 'desc' ? -1 : 1;
	items.sort((a, b) => {
		if (sort === 'year') {
			if (a.year === null && b.year === null) return a.sort_title.localeCompare(b.sort_title);
			if (a.year === null) return 1;
			if (b.year === null) return -1;
			return dir * (a.year - b.year) || a.sort_title.localeCompare(b.sort_title);
		}
		if (sort === 'added') return dir * a.added_at.localeCompare(b.added_at);
		return dir * a.sort_title.localeCompare(b.sort_title);
	});
	return page(
		items.map((movie) => withReview(movie, waiting)),
		query
	);
}

function route(req, res, url) {
	const { pathname: path, searchParams: query } = url;
	const method = req.method;
	let m;
	const needsProfile =
		state.appSettings.run_type !== 'unranked' || path === '/api/taste/evaluations';
	if (state.noProfile && needsProfile && startsRun(method, path)) return send(res, 409, NO_PROFILE);
	if (method === 'GET' && path === '/api/movies') return send(res, 200, listMovies(query));
	if ((m = path.match(/^\/api\/movies\/(\d+)$/)) && method === 'GET') {
		const movie = state.movies.find((row) => row.id === Number(m[1]));
		return movie
			? send(res, 200, withReview(movie))
			: send(res, 404, { detail: 'Movie not found' });
	}
	if ((m = path.match(/^\/api\/movies\/(\d+)\/poster$/)) && method === 'GET') {
		const movie = state.movies.find((row) => row.id === Number(m[1]));
		if (!movie?.poster) return send(res, 404, { detail: 'no poster' });
		const width = query.get('width');
		if (width !== null && !['160', '320', '640'].includes(width)) {
			return send(res, 422, {
				detail: [{ type: 'enum', loc: ['query', 'width'], msg: 'Input should be 160, 320 or 640' }]
			});
		}
		const etag = `"${movie.poster.sha256}${width ? `-${width}` : ''}"`;
		const cache =
			query.get('v') === movie.poster.version
				? 'private, max-age=31536000, immutable'
				: 'private, no-cache';
		if (req.headers['if-none-match'] === etag)
			return send(res, 304, null, { etag, 'cache-control': cache });
		return send(res, 200, IMAGE, { etag, 'cache-control': cache });
	}
	if ((m = path.match(/^\/api\/movies\/(\d+)\/run$/)) && method === 'POST') {
		const movieId = Number(m[1]);
		if (movieId === 4)
			return send(res, 409, { detail: 'Moon has no TMDB details yet. Sync the library first.' });
		const active = state.jobs.find(
			(j) =>
				j.kind === 'poster_run' &&
				j.payload.movie_id === movieId &&
				['queued', 'running'].includes(j.state)
		);
		if (active) return send(res, 200, publicJob(active));
		return send(res, 202, publicJob(addJob(state, 'poster_run', { movie_id: movieId })));
	}
	if ((m = path.match(/^\/api\/runs\/(\d+)$/)) && method === 'GET') {
		const run = state.runs[Number(m[1])];
		return run ? send(res, 200, publicRun(run)) : send(res, 404, { detail: 'Run not found' });
	}
	if ((m = path.match(/^\/api\/runs\/(\d+)\/candidates\/(\d+)\/evidence$/)) && method === 'GET') {
		const run = state.runs[Number(m[1])];
		const candidate = run?.candidates.find((c) => c.id === Number(m[2]));
		const movie = run && state.movies.find((m) => m.id === run.movie_id);
		if (run?.run_type === 'unranked')
			return send(res, 409, { detail: 'Not available: The run is unranked' });
		return candidate
			? send(res, 200, evidenceOf(candidate, state.oldReader, movie?.title ?? ''))
			: send(res, 404, { detail: 'Poster not found' });
	}
	// An unranked run's large copy is fetched when it is asked for, then kept.
	if ((m = path.match(/^\/api\/runs\/(\d+)\/candidates\/(\d+)\/large$/)) && method === 'POST') {
		const run = state.runs[Number(m[1])];
		const candidate = run?.candidates.find((c) => c.id === Number(m[2]));
		if (!candidate) return send(res, 404, { detail: 'Poster not found' });
		if (candidate.group !== 'shown')
			return send(res, 409, { detail: 'Large copy: Only available for an unranked run' });
		candidate.large_image_url = `${candidate.image_url}/large`;
		return send(res, 200, { large_image_url: candidate.large_image_url });
	}
	if (path.match(/^\/api\/runs\/\d+\/candidates\/\d+\/image\/large$/) && method === 'GET')
		return send(res, 200, LARGE_IMAGE);
	if (path.match(/^\/api\/runs\/\d+\/candidates\/\d+\/image$/) && method === 'GET')
		return send(res, 200, IMAGE);
	if (path === '/api/runs' && method === 'GET') {
		const movieId = query.get('movie_id');
		const wanted = query.get('state');
		const items = Object.values(state.runs)
			.filter((r) => movieId === null || r.movie_id === Number(movieId))
			.filter((r) => wanted === null || r.state === wanted)
			.filter((r) => {
				const masked = query.get('masked') ?? 'false';
				return masked === 'any' || (r.masked ?? false) === (masked === 'true');
			})
			.sort((a, b) => b.id - a.id)
			// eslint-disable-next-line @typescript-eslint/no-unused-vars
			.map(({ candidates, blind, reviewed, policy_deployed, ...run }) => run);
		return send(res, 200, page(items, query));
	}
	if (path === '/api/review' && method === 'GET')
		return send(res, 200, { ...runsInPipeline(), items: pendingReviews() });
	if (path === '/api/review/summary' && method === 'GET')
		return send(res, 200, { ...runsInPipeline(), awaiting: pendingReviews().length });
	// A batch of runs for the movies named: one parent, and a child for each movie that has no
	// run queued or running already. The parent finishes with its last child.
	if (path === '/api/runs/batch/preview' && method === 'GET') {
		const covered = scopeMovieIds(query.get('scope'));
		if (covered === null)
			return send(res, 422, { detail: oneOfThese(['query', 'scope'], RUN_SCOPES) });
		return send(res, 200, { scope: query.get('scope'), movies: covered.length });
	}
	if (path === '/api/runs/batch' && method === 'POST') {
		const scoped = req.body?.scope ? scopeMovieIds(req.body.scope) : null;
		if (req.body?.scope && scoped === null)
			return send(res, 422, { detail: oneOfThese(['body', 'scope'], RUN_SCOPES) });
		const wanted = scoped ?? [...new Set(req.body?.movie_ids ?? [])];
		if (wanted.length === 0 && !scoped)
			return send(res, 422, { detail: invalid(['body'], 'value_error', 'Invalid request') });
		const unknown = wanted.filter((id) => !state.movies.some((movie) => movie.id === id));
		if (unknown.length > 0)
			return send(res, 422, {
				detail: `Movies that cannot be run: ${unknown.length}`
			});
		const busy = moviesBeingRun();
		const parent = addJob(
			state,
			'batch',
			req.body?.scope
				? { scope: req.body.scope, movies: wanted.length }
				: { movies: wanted.length, ...(req.body?.rerun ? { rerun: true } : {}) },
			{ state: 'running', auto: false }
		);
		const children = wanted
			.filter((movieId) => !busy.has(movieId))
			.map((movieId) => {
				const child = addJob(state, 'poster_run', { movie_id: movieId });
				child.parent_id = parent.id;
				return child;
			});
		// As the app does: a batch with nothing to do has succeeded at once.
		if (children.length === 0) parent.state = 'succeeded';
		return send(res, 202, {
			batch: publicJob(parent),
			movies: wanted.length,
			queued: children.length
		});
	}
	if ((m = path.match(/^\/api\/runs\/(\d+)\/feedback$/))) {
		const run = state.runs[Number(m[1])];
		if (!run) return send(res, 404, { detail: 'Run not found' });
		if (method === 'GET') {
			const own = state.feedback.filter((e) => e.run_id === run.id);
			return send(res, 200, { items: own.sort((a, b) => a.id - b.id) });
		}
		if (method === 'POST') {
			const result = recordFeedback(run, req.body ?? {});
			return send(res, result.status, result.body);
		}
	}
	if ((m = path.match(/^\/api\/feedback\/(\d+)\/revoke$/)) && method === 'POST') {
		const event = state.feedback.find((e) => e.id === Number(m[1]));
		if (!event) return send(res, 404, { detail: `Answer ${m[1]} not found` });
		const result = revokeFeedback(event);
		return send(res, result.status, result.body);
	}
	if (path === '/api/feedback' && method === 'GET') return send(res, 200, feedbackList(query));
	if (path === '/api/taste' && method === 'GET') return send(res, 200, tasteStatus());
	if (path.startsWith('/api/jump-start')) {
		const answered = routeJumpStart(req, res, path, method);
		if (answered !== null) return answered;
	}
	if (path === '/api/taste/seed/preview' && method === 'GET') {
		return send(res, 200, seedPreview());
	}
	if (path === '/api/taste/seed' && method === 'POST') {
		const found = seedPreview();
		if (found.job && ['queued', 'running'].includes(found.job.state))
			return send(res, 200, found.job);
		if (found.refusal) return send(res, 409, { detail: found.refusal });
		return send(res, 202, publicJob(addJob(state, 'taste_seed', {})));
	}
	if (path === '/api/taste/rebuild' && method === 'POST') {
		const active = state.jobs.find(
			(j) => j.kind === 'taste_rebuild' && ['queued', 'running'].includes(j.state)
		);
		if (active) return send(res, 200, publicJob(active));
		return send(res, 202, publicJob(addJob(state, 'taste_rebuild', { force: false })));
	}
	if (path === '/api/taste/evaluations' && method === 'POST') {
		const running = state.evaluations.map(publicEvaluation).find((e) => e.state === 'running');
		if (running)
			return send(res, 409, { detail: `Blind evaluation ${running.id} is still running` });
		const id = Math.max(0, ...state.evaluations.map((e) => e.id)) + 1;
		const batch = addJob(state, 'batch', { evaluation_id: id, movies: 4 }, { state: 'running' });
		state.evaluationResults[id] = [];
		state.engineQueued = structuredClone(state.engineValues);
		const row = evaluationRow(id, batch.id, {
			state: 'running',
			results: 0,
			finished_at: null,
			progress: { queued: 4 },
			created_at: new Date().toISOString()
		});
		state.evaluations.push(row);
		return send(res, 202, { evaluation: publicEvaluation(row), batch: publicJob(batch) });
	}
	if (path === '/api/taste/evaluations' && method === 'GET') {
		const items = state.evaluations.map(publicEvaluation).sort((a, b) => b.id - a.id);
		return send(res, 200, page(items, query, 20));
	}
	if ((m = path.match(/^\/api\/taste\/evaluations\/(\d+)(\/results)?$/)) && method === 'GET') {
		const row = state.evaluations.find((e) => e.id === Number(m[1]));
		if (!row) return send(res, 404, { detail: 'Blind evaluation not found' });
		if (!m[2]) return send(res, 200, publicEvaluation(row));
		let items = [...(state.evaluationResults[row.id] ?? [])].sort((a, b) =>
			a.title.localeCompare(b.title)
		);
		if (query.get('outcome')) items = items.filter((r) => r.outcome === query.get('outcome'));
		if (query.get('source')) items = items.filter((r) => r.exemplar_source === query.get('source'));
		return send(res, 200, page(items, query));
	}
	if (path === '/api/taste/exemplars' && method === 'GET') {
		let items = state.exemplars;
		if (query.get('movie_id'))
			items = items.filter((x) => x.movie_id === Number(query.get('movie_id')));
		const movieIds = query.getAll('movie_ids').map(Number).filter(Number.isFinite);
		if (movieIds.length > 0) {
			const allowed = new Set(movieIds);
			items = items.filter((x) => allowed.has(x.movie_id));
		}
		if (query.get('polarity')) items = items.filter((x) => x.polarity === query.get('polarity'));
		if (query.get('state')) items = items.filter((x) => x.state === query.get('state'));
		if (query.get('source')) items = items.filter((x) => x.source === query.get('source'));
		// The title search, case-insensitive, every character literal; `width` on the image is
		// ignored (the fake has one picture).
		const q = (query.get('q') ?? '').toLowerCase();
		if (q) items = items.filter((x) => x.title.toLowerCase().includes(q));
		return send(res, 200, page(items, query));
	}
	if ((m = path.match(/^\/api\/taste\/exemplars\/(\d+)\/remove$/)) && method === 'POST') {
		const row = exemplarOf(Number(m[1]));
		if (!row) return send(res, 404, { detail: 'Training poster not found' });
		const result = removeExemplar(row, req.body ?? {});
		return send(res, result.status, result.body);
	}
	if ((m = path.match(/^\/api\/taste\/exemplars\/(\d+)\/image$/)) && method === 'GET') {
		const real = fixtureImage(m[1]);
		return real ? send(res, 200, real, { 'content-type': 'image/jpeg' }) : send(res, 200, IMAGE);
	}
	if (path === '/api/taste/map' && method === 'GET') {
		const job = state.jobs.find((j) => j.kind === 'taste_map') ?? null;
		if (
			job?.state === 'succeeded' &&
			['none', 'running', 'failed', ...STALE].includes(state.map.mode)
		)
			state.map.mode = 'ready';
		return send(res, 200, mapAnswer(state.map.mode, state.map.count, job, publicJob));
	}
	if (path === '/api/taste/map' && method === 'POST') {
		if (state.map.mode === 'no_profile')
			return send(res, 409, { detail: 'No taste profile exists' });
		if (state.map.mode === 'too_few')
			return send(res, 409, { detail: 'Posters in the taste profile: 3 · Minimum for a map: 5' });
		const active = state.jobs.find(
			(j) => j.kind === 'taste_map' && ['queued', 'running'].includes(j.state)
		);
		if (active) return send(res, 200, publicJob(active));
		const payload = { profile_sha256: 'e'.repeat(64), fresh: Boolean(req.body?.fresh) };
		return send(res, 202, publicJob(addJob(state, 'taste_map', payload)));
	}
	if (path === '/api/system' && method === 'GET') return send(res, 200, systemInfo());
	{
		const answered = routeSettings(req, res, path, method);
		if (answered !== null) return answered;
	}
	if (path.startsWith('/api/connections')) {
		const answered = routeConnections(req, res, path, method);
		if (answered !== null) return answered;
	}
	if (path.startsWith('/api/library-folders') || path === '/api/filesystem') {
		const answered = routeFolders(req, res, path, method, query);
		if (answered !== null) return answered;
	}
	if (path === '/api/deployments' && method === 'GET') {
		const movieId = query.get('movie_id');
		const items = state.deployments
			.filter((d) => movieId === null || d.movie_id === Number(movieId))
			.map((d) => ({
				...d,
				backup_image_url: d.backup_file ? `/api/deployments/${d.id}/backup` : null
			}));
		return send(res, 200, page(items, query));
	}
	if ((m = path.match(/^\/api\/deployments\/(\d+)\/backup$/)) && method === 'GET') {
		const deployment = state.deployments.find((d) => d.id === Number(m[1]));
		if (!deployment?.backup_file) return send(res, 404, { detail: 'no backup poster' });
		return send(res, 200, IMAGE);
	}
	if ((m = path.match(/^\/api\/deployments\/(\d+)\/restore$/)) && method === 'POST') {
		const deployment = state.deployments.find((d) => d.id === Number(m[1]));
		if (!deployment) return send(res, 404, { detail: 'Deployment not found' });
		return send(
			res,
			202,
			publicJob(
				addJob(state, 'poster_restore', {
					deployment_id: deployment.id,
					movie_id: deployment.movie_id
				})
			)
		);
	}
	if (path === '/api/sync' && method === 'POST') {
		const active = state.jobs.find(
			(j) => j.kind === 'library_sync' && ['queued', 'running'].includes(j.state)
		);
		if (active) return send(res, 200, publicJob(active));
		return send(res, 202, publicJob(addJob(state, 'library_sync', {})));
	}
	if (path === '/api/worker' && method === 'GET') {
		if (state.worker === 'down') return send(res, 503, { detail: 'the fake is down on purpose' });
		return send(res, 200, workerInfo());
	}
	if (path === '/api/jobs/summary' && method === 'GET') {
		return send(res, 200, jobSummary(query.get('tz')));
	}
	if (path === '/api/jobs/events' && method === 'GET') {
		if (query.get('tail') === 'true') {
			const latest = state.events.length ? state.events[state.events.length - 1].id : 0;
			return send(res, 200, { items: [], next_after: latest });
		}
		const after = Number(query.get('after') ?? 0);
		const limit = Number(query.get('limit') ?? 100);
		const items = state.events.filter((e) => e.id > after).slice(0, limit);
		return send(res, 200, { items, next_after: items.length ? items[items.length - 1].id : after });
	}
	if (path === '/api/jobs' && method === 'GET') {
		let items = state.jobs;
		const states = query.getAll('state');
		const kinds = query.getAll('kind');
		if (states.length) items = items.filter((j) => states.includes(j.state));
		if (kinds.length) items = items.filter((j) => kinds.includes(j.kind));
		if (query.get('parent_id'))
			items = items.filter((j) => j.parent_id === Number(query.get('parent_id')));
		if (query.get('top_level') === 'true') items = items.filter((j) => j.parent_id === null);
		const order = query.get('order') ?? 'newest';
		if (!['newest', 'oldest'].includes(order))
			return send(res, 422, { detail: oneOfThese(['query', 'order'], ['newest', 'oldest']) });
		// The fake keeps its jobs newest first; oldest first is by id, ascending.
		if (order === 'oldest') items = [...items].sort((a, b) => a.id - b.id);
		const q = (query.get('q') ?? '').trim().toLowerCase();
		if (q)
			items = items.filter((j) => {
				const movie = state.movies.find((m) => m.id === j.payload?.movie_id);
				return movie ? movie.title.toLowerCase().includes(q) : false;
			});
		const result = page(items, query);
		return send(res, 200, { ...result, items: result.items.map(publicJob) });
	}
	if ((m = path.match(/^\/api\/jobs\/(\d+)(\/events|\/cancel|\/retry|\/dismiss)?$/))) {
		const job = state.jobs.find((j) => j.id === Number(m[1]));
		if (!job) return send(res, 404, { detail: 'Job not found' });
		const now = new Date().toISOString();
		if (!m[2] && method === 'GET') return send(res, 200, publicJob(job));
		if (m[2] === '/events' && method === 'GET') {
			return send(res, 200, { items: state.events.filter((e) => e.job_id === job.id) });
		}
		if (m[2] === '/dismiss' && method === 'POST') {
			if (job.state !== 'failed')
				return send(res, 409, {
					detail: `Job ${job.id}: ${JOB_STATE_WORDS[job.state]}. Only a failed job can be dismissed.`
				});
			if (!job.dismissed_at) {
				Object.assign(job, { dismissed_at: now, updated_at: now });
				addEvent(state, job.id, 'dismissed');
			}
			return send(res, 200, publicJob(job));
		}
		if (m[2] === '/cancel' && method === 'POST' && job.kind === 'batch') {
			if (job.state !== 'running')
				return send(res, 409, {
					detail: `Job ${job.id}: ${JOB_STATE_WORDS[job.state]}. Only a queued or running job can be canceled.`
				});
			for (const child of state.jobs.filter(
				(j) => j.parent_id === job.id && ['queued', 'running'].includes(j.state)
			)) {
				Object.assign(child, {
					state: 'cancelled',
					finished_at: now,
					updated_at: now,
					auto: false
				});
				addEvent(state, child.id, 'cancelled');
			}
			Object.assign(job, { state: 'cancelled', finished_at: now, updated_at: now });
			addEvent(state, job.id, 'cancelled');
			return send(res, 200, publicJob(job));
		}
		if (m[2] === '/cancel' && method === 'POST') {
			if (job.state !== 'queued')
				return send(res, 409, {
					detail: `Job ${job.id}: ${JOB_STATE_WORDS[job.state]}. Only a queued or running job can be canceled.`
				});
			Object.assign(job, { state: 'cancelled', finished_at: now, updated_at: now });
			addEvent(state, job.id, 'cancelled');
			return send(res, 200, publicJob(job));
		}
		if (m[2] === '/retry' && method === 'POST') {
			if (!['failed', 'cancelled'].includes(job.state))
				return send(res, 409, {
					detail: `Job ${job.id}: ${JOB_STATE_WORDS[job.state]}. Only a failed or canceled job can be retried.`
				});
			Object.assign(job, {
				state: 'queued',
				error: null,
				attempt: 0,
				finished_at: null,
				started_at: null,
				updated_at: now,
				dismissed_at: null,
				auto: true
			});
			addEvent(state, job.id, 'retried');
			return send(res, 200, publicJob(job));
		}
	}
	return send(res, 404, { detail: 'Not Found' });
}

createServer((req, res) => {
	const url = new URL(req.url ?? '/', `http://127.0.0.1:${PORT}`);
	if (url.pathname === '/__fake/health') return send(res, 200, { ok: true });
	if (url.pathname === '/__fake/last') {
		return send(res, 200, state.last[url.searchParams.get('path') ?? ''] ?? {});
	}
	if (url.pathname === '/__fake/sessions') return send(res, 200, { count: sessions.size });
	if (url.pathname === '/__fake/reset' && req.method === 'POST') {
		state = initialState();
		apiKey = KEY;
		resetAccount(url.searchParams.get('setup') ?? 'complete');
		// Only the films up to this one hold a poster: too few for a first profile.
		const posters = url.searchParams.get('posters');
		if (posters !== null)
			for (const movie of state.movies.filter((m) => m.id > Number(posters)))
				Object.assign(movie, { poster: null, poster_origin: null });
		// An installation not yet set up has never synced.
		if (setupCompletedAt === null) state.jobs = state.jobs.filter((j) => j.kind !== 'library_sync');
		// Nor has it learned from any poster.
		if (setupCompletedAt === null) Object.assign(state, { noProfile: true, exemplars: [] });
		state.setupChecks = setupChecksState(url.searchParams.get('checks') ?? 'passing');
		if (url.searchParams.get('review') === 'none') {
			for (const id of Object.keys(state.runs)) if (Number(id) !== 11) delete state.runs[id];
			state.runs[11].state = 'running';
		}
		// Run 12's last design gains 23 more variants (ranks 10 to 32), 24 in all: more than
		// its popup can show at once.
		if (url.searchParams.get('review') === 'many') {
			const run = state.runs[12];
			const rejected = run.candidates.filter((c) => c.rank === null);
			run.candidates = run.candidates.filter((c) => c.rank !== null);
			run.candidates[run.candidates.length - 1].stack = '6A';
			for (let n = 1; n <= 23; n += 1) {
				const letter = String.fromCharCode(65 + n);
				run.candidates.push(candidateRow(12, 1250 + n, 9 + n, `6${letter}`));
			}
			run.candidates.push(...rejected);
			run.ranked_count = run.candidates.filter((c) => c.rank !== null).length;
			run.candidate_count = run.candidates.length;
		}
		// No taste profile: from nothing (`none`), or with the posters it learns from (`lost`).
		const profile = url.searchParams.get('profile');
		state.noProfile ||= profile !== null;
		state.lostProfile = profile === 'lost';
		if (profile === 'none') state.exemplars = [];
		if (url.searchParams.get('rebuildSkipped') === '1')
			state.rebuildSkipped = 'Liked posters: 12 of 50 required · Current profile kept';
		if (url.searchParams.get('noYear') === '1') state.movies.find((m) => m.id === 6).year = null;
		// Films 40 to 39 + N lose their posters: with no run, they need one.
		for (let n = 0; n < Number(url.searchParams.get('needsPoster') ?? 0); n += 1) {
			const film = state.movies.find((m) => m.id === 40 + n);
			film.poster = null;
			film.poster_origin = null;
		}
		if (url.searchParams.get('noPoster') === '1') {
			const film05 = state.movies.find((m) => m.id === 5);
			film05.poster = null;
			film05.poster_origin = null;
		}
		state.oldReader = url.searchParams.get('oldReader') === '1';
		state.systemProblems = url.searchParams.get('problems') === '1';
		// The real API has one number for both: what a removal must leave, and a first profile needs.
		if (url.searchParams.get('minLiked'))
			state.minLiked = state.target = Number(url.searchParams.get('minLiked'));
		// Only films up to this one: a library too small for a first profile.
		if (url.searchParams.get('movies'))
			state.movies = state.movies.filter((m) => m.id <= Number(url.searchParams.get('movies')));
		state.production = url.searchParams.get('production') === '1';
		state.holdJobs = url.searchParams.get('hold') === '1';
		if (url.searchParams.get('idle') === '1')
			state.jobs = state.jobs.filter((j) => j.state !== 'queued');
		state.rerunRequired = url.searchParams.get('rerunRequired') === '1';
		// The Activity page: the worker's state, its GPU, two more issues, and a batch.
		state.worker = url.searchParams.get('worker') ?? 'standby';
		state.gpu = url.searchParams.get('gpu') ?? 'asleep';
		state.processorHost = url.searchParams.get('processorHost') ?? 'gpu';
		if (url.searchParams.get('processor'))
			state.appSettings.processor = url.searchParams.get('processor');
		state.healthIssue = url.searchParams.get('issues') === 'all';
		state.backupIssue = url.searchParams.get('issues') === 'all';
		if (url.searchParams.get('issues') === 'none')
			for (const job of state.jobs) if (job.state === 'failed') job.dismissed_at = iso(NOW);
		if (url.searchParams.get('batch')) seedBatch(state, url.searchParams.get('batch'));
		if (url.searchParams.get('maintenance') === '1') {
			addJob(state, 'db_backup', {}, { state: 'succeeded', auto: false });
			addJob(state, 'retention', {}, { state: 'succeeded', auto: false });
		}
		if (url.searchParams.get('deployedBy') === 'owner') {
			state.deployments.find((d) => d.id === 3).initiated_by = 'owner';
		}
		if (url.searchParams.get('recoveredMediux') === '1') {
			const alien = state.movies.find((m) => m.id === 2);
			const dep = state.deployments.find((d) => d.id === 3);
			alien.poster.sha256 = dep.new_sha256;
			alien.poster.version = dep.new_sha256.slice(0, 12);
			Object.assign(dep, {
				action: 'recover',
				source_file: 'mediux-a1.jpg',
				provider: 'mediux',
				creator: 'sexten'
			});
		}
		if (url.searchParams.get('unranked') === '1') seedUnranked();
		seedEvaluations(state, url.searchParams.get('evaluations') ?? 'none');
		// The taste map: its mode, how many points, and the job a mode starts with.
		state.map = {
			mode: url.searchParams.get('map') ?? 'ready',
			count: Number(url.searchParams.get('mapPoints') ?? 60)
		};
		const mapPayload = { profile_sha256: 'e'.repeat(64), fresh: false };
		if (state.map.mode === 'running')
			addJob(state, 'taste_map', mapPayload, { state: 'running', auto: false });
		if (state.map.mode === 'stale') addJob(state, 'taste_map', mapPayload, { state: 'running' });
		if (state.map.mode === 'failed' || state.map.mode === 'stale_failed')
			addJob(state, 'taste_map', mapPayload, {
				state: 'failed',
				auto: false,
				error: 'The taste map process died (signal 9, SIGKILL)'
			});
		state.residual = url.searchParams.get('residual') ?? 'none';
		state.connections = connectionsState(url.searchParams.get('connections') ?? 'connected');
		state.folders = foldersState(url.searchParams.get('folders') ?? 'found');
		state.retentionRefused = url.searchParams.get('retentionRefused') === '1';
		state.engineEvaluation = url.searchParams.get('noEvaluation') !== '1';
		if (url.searchParams.get('notifyWebhook') === '1')
			state.notifyTargets.webhook = {
				address: 'https://home.example/api/webhook/stored-4f2a',
				last_at: iso(NOW - 3_600_000),
				last_outcome: 'Delivered'
			};
		if (url.searchParams.get('engineUnmeasured') === '1')
			state.engineMeasured = { ...structuredClone(DEFAULT_ENGINE), min_width: 1000 };
		return send(res, 200, { ok: true });
	}
	// From now on a new job stays where it starts, as after a reset with `hold`.
	if (url.pathname === '/__fake/hold' && req.method === 'POST') {
		state.holdJobs = true;
		return send(res, 200, { ok: true });
	}
	// Held jobs move on by themselves from now on, as a worker would run them.
	if (url.pathname === '/__fake/release' && req.method === 'POST') {
		state.holdJobs = false;
		for (const job of state.jobs.filter((j) => j.held))
			Object.assign(job, { auto: true, held: false });
		return send(res, 200, { ok: true });
	}
	// What the next test, save, or check of a connection finds: connected, key_refused,
	// unreachable, or error.
	if (url.pathname === '/__fake/connection-outcome' && req.method === 'POST') {
		state.connectionOutcome = url.searchParams.get('status') ?? 'connected';
		return send(res, 200, { ok: true });
	}
	// Every answer a connection route sent, as text, oldest first: a test looks for a key in it.
	if (url.pathname === '/__fake/answered') {
		return send(res, 200, state.answered[url.searchParams.get('path') ?? ''] ?? []);
	}
	// Every JSON body the fake received for a path, oldest first.
	if (url.pathname === '/__fake/received') {
		return send(res, 200, state.received[url.searchParams.get('path') ?? ''] ?? []);
	}
	// The next request with this method to a path is received, then answered with this status
	// and no effect.
	if (url.pathname === '/__fake/fail-next' && req.method === 'POST') {
		const key = `${url.searchParams.get('method') ?? 'POST'} ${url.searchParams.get('path') ?? ''}`;
		state.failNext[key] = Number(url.searchParams.get('status'));
		return send(res, 200, { ok: true });
	}
	if (!url.pathname.startsWith('/api/')) return send(res, 404, { detail: 'Not Found' });
	const credential = presented(req);
	const kind = credentialKind(credential);
	state.last[url.pathname] = {
		method: req.method,
		path: url.pathname,
		credential: kind,
		cookie_forwarded: 'cookie' in req.headers,
		api_key_header: 'x-api-key' in req.headers
	};
	const open =
		(url.pathname === '/api/auth/sessions' && req.method === 'POST') ||
		(url.pathname === '/api/auth/state' && req.method === 'GET') ||
		(url.pathname === '/api/setup/account' && req.method === 'POST') ||
		(url.pathname === '/api/setup/checks' && req.method === 'GET' && account === null);
	// Developer mode lets everything in but the key's own routes, as the API does (the
	// API's refusal of other sites has its own tests there).
	const keyRoute = url.pathname.startsWith('/api/auth/') && !open;
	const developer = state.appSettings.developer_mode && !keyRoute;
	if (!open && !developer && kind !== 'key' && kind !== 'session')
		return send(res, 401, { detail: 'Missing or invalid API key' });
	const chunks = [];
	req.on('data', (chunk) => chunks.push(chunk));
	req.on('end', () => {
		const raw = Buffer.concat(chunks).toString('utf8');
		if (raw) {
			try {
				req.body = JSON.parse(raw);
			} catch {
				return send(res, 422, {
					detail: invalid(['body', 0], 'json_invalid', 'JSON decode error')
				});
			}
			(state.received[url.pathname] ??= []).push(req.body);
		}
		const failKey = `${req.method} ${url.pathname}`;
		const failWith = state.failNext[failKey];
		if (failWith) {
			delete state.failNext[failKey];
			return send(res, failWith, { detail: 'the fake failed this request on purpose' });
		}
		if (routeAuth(req, res, url, credential)) return;
		if (routeSetup(req, res, url, credential)) return;
		// Opt-in, for timing tests: answer /api/worker this much later than it was asked, so
		// its moment can differ from the jobs read beside it (a job starts or ends between).
		if (WORKER_DELAY_MS > 0 && url.pathname === '/api/worker')
			return setTimeout(() => route(req, res, url), WORKER_DELAY_MS);
		return route(req, res, url);
	});
}).listen(PORT, '127.0.0.1');
