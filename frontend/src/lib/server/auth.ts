/** The web server's side of signing in. It holds no key and no password: the API checks
 *  the username and password typed at sign-in and hands out a session token, which the
 *  `marquee_session` cookie carries and the proxy presents on every `/api` request.
 *
 *  Every request asks the API one question (`GET /api/auth/state`): whether the session is
 *  valid, whether the administrator account exists, and whether first-run setup is
 *  finished. A positive answer is kept for at most VALID_CACHE_MS per token, so a page load
 *  does not ask twice, but only once the account exists and setup is finished: neither ever
 *  goes back, so a kept answer cannot be wrong about them, while during setup every request
 *  asks again. A session ended elsewhere (signed out, the password changed, or the key
 *  regenerated) is refused by the API at once and by page loads here within that time. A
 *  cookie that cannot be a token is never sent: every browser reaches the API from this
 *  server's one address, where wrong credentials count against all of them.
 *
 *  While developer mode is on the API needs no credential, and the same question says so
 *  (`required: false`): a request without a valid session is then `open`. That answer is
 *  never kept, so turning the mode off signs such browsers out at their next request.
 *
 *  Uses the global `fetch`, never SvelteKit's (which would forward the browser's cookies). */
import { createHash } from 'node:crypto';
import { apiUrl } from '#lib/server/env.ts';

export const AUTH_TIMEOUT_MS = 10_000;
export const VALID_CACHE_MS = 10_000;
const MAX_CACHED = 1000;
const SESSION_TOKEN = /^mqs_[A-Za-z0-9_-]{43}$/;

export type SignIn =
	| { ok: true; token: string; expiresAt: Date }
	| {
			ok: false;
			reason: 'invalid' | 'no-account' | 'limited' | 'unreachable';
			retryAfterS?: number;
	  };

/** `open`: no valid session, and none is needed (developer mode). */
export type SessionState = 'valid' | 'open' | 'invalid' | 'unreachable';

/** What one question to the API says of a request: its session, and how far the
 *  installation is set up. Both flags are false while the API does not answer. */
export interface Access {
	session: SessionState;
	accountExists: boolean;
	setupComplete: boolean;
}

const SET_UP_AND_VALID: Access = { session: 'valid', accountExists: true, setupComplete: true };
const UNREACHABLE: Access = { session: 'unreachable', accountExists: false, setupComplete: false };

/** Whether a cookie's value has the shape of a session token. */
export function looksLikeSession(value: string | undefined | null): value is string {
	return typeof value === 'string' && SESSION_TOKEN.test(value);
}

// Keyed by the token's SHA-256, so this process holds no token longer than a request.
const validUntil = new Map<string, number>();

function cacheKey(token: string): string {
	return createHash('sha256').update(token, 'utf8').digest('hex');
}

/** Forget every cached answer (tests). */
export function forgetAll(): void {
	validUntil.clear();
}

/** Forget the cached answer for `token` (signing out). */
export function forget(token: string): void {
	validUntil.delete(cacheKey(token));
}

function bearer(token: string): HeadersInit {
	return { authorization: `Bearer ${token}` };
}

/** The session an answer of 201 carries, or null when it is not one. */
async function sessionFrom(response: Response): Promise<{ token: string; expiresAt: Date } | null> {
	const body = (await response.json()) as { token?: unknown; expires_at?: unknown };
	if (looksLikeSession(body.token as string) && typeof body.expires_at === 'string') {
		return { token: body.token as string, expiresAt: new Date(body.expires_at) };
	}
	return null;
}

function retryAfter(response: Response): number {
	const seconds = Number(response.headers.get('retry-after'));
	return Number.isFinite(seconds) && seconds > 0 ? seconds : 60;
}

/** Sign in: ask the API for a session for the account's username and password. */
export async function createSession(
	username: string,
	password: string,
	upstream: typeof fetch = fetch
): Promise<SignIn> {
	let response: Response;
	try {
		response = await upstream(`${apiUrl()}/api/auth/sessions`, {
			method: 'POST',
			headers: { 'content-type': 'application/json', accept: 'application/json' },
			body: JSON.stringify({ username, password }),
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
	} catch {
		return { ok: false, reason: 'unreachable' };
	}
	if (response.status === 201) {
		const made = await sessionFrom(response);
		return made ? { ok: true, ...made } : { ok: false, reason: 'unreachable' };
	}
	await response.body?.cancel();
	// 422: a username or password longer than any can be.
	if (response.status === 401 || response.status === 422) return { ok: false, reason: 'invalid' };
	if (response.status === 409) return { ok: false, reason: 'no-account' };
	if (response.status === 429) {
		return { ok: false, reason: 'limited', retryAfterS: retryAfter(response) };
	}
	return { ok: false, reason: 'unreachable' };
}

export type AccountMade =
	| { ok: true; token: string; expiresAt: Date }
	| { ok: false; reason: 'refused'; message: string }
	| { ok: false; reason: 'exists' | 'proof' | 'unreachable' }
	| { ok: false; reason: 'limited'; retryAfterS: number };

/** First-run setup: make the administrator account. The answer is a session, as sign-in's
 *  is. `credential` is the proof an installation set up before accounts existed needs: the
 *  browser's session, or the API key typed on the page. */
export async function createAccount(
	username: string,
	password: string,
	credential: string | null,
	upstream: typeof fetch = fetch
): Promise<AccountMade> {
	let response: Response;
	try {
		response = await upstream(`${apiUrl()}/api/setup/account`, {
			method: 'POST',
			headers: {
				'content-type': 'application/json',
				accept: 'application/json',
				...(credential ? bearer(credential) : {})
			},
			body: JSON.stringify({ username, password }),
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
	} catch {
		return { ok: false, reason: 'unreachable' };
	}
	if (response.status === 201) {
		const made = await sessionFrom(response);
		return made ? { ok: true, ...made } : { ok: false, reason: 'unreachable' };
	}
	if (response.status === 422) {
		// The account's own refusals carry their reason as text; a body the schema refused
		// (a value longer than any can be) carries a list.
		const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
		const message = typeof body?.detail === 'string' ? body.detail : 'Account: refused.';
		return { ok: false, reason: 'refused', message };
	}
	await response.body?.cancel();
	if (response.status === 409) return { ok: false, reason: 'exists' };
	if (response.status === 401) return { ok: false, reason: 'proof' };
	if (response.status === 429) {
		return { ok: false, reason: 'limited', retryAfterS: retryAfter(response) };
	}
	return { ok: false, reason: 'unreachable' };
}

async function askState(session: string | null, upstream: typeof fetch): Promise<Response | null> {
	try {
		return await upstream(`${apiUrl()}/api/auth/state`, {
			headers: { ...(session === null ? {} : bearer(session)), accept: 'application/json' },
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
	} catch {
		return null;
	}
}

/** Whether `token` is a session the API still knows, and how far setup has come. */
export async function checkAccess(
	token: string | undefined | null,
	now: number = Date.now(),
	upstream: typeof fetch = fetch
): Promise<Access> {
	const session = looksLikeSession(token) ? token : null;
	const key = session === null ? null : cacheKey(session);
	if (key !== null) {
		const until = validUntil.get(key);
		if (until !== undefined && until > now) return SET_UP_AND_VALID;
		validUntil.delete(key);
	}
	let response = await askState(session, upstream);
	if (response === null) return UNREACHABLE;
	let refused = false;
	// 429: this address has sent too many wrong credentials, and a valid one is never
	// refused, so this one is not valid. Ask again without it, which is never refused, to
	// learn how far setup has come.
	if (response.status === 429 && session !== null) {
		await response.body?.cancel();
		refused = true;
		response = await askState(null, upstream);
		if (response === null) return UNREACHABLE;
	}
	if (response.status !== 200) {
		await response.body?.cancel();
		return UNREACHABLE;
	}
	const body = (await response.json()) as {
		valid?: unknown;
		required?: unknown;
		account_exists?: unknown;
		setup_complete?: unknown;
	};
	const accountExists = body.account_exists === true;
	const setupComplete = body.setup_complete === true;
	const valid = !refused && body.valid === true && key !== null;
	if (!valid) {
		const state: SessionState = body.required === false ? 'open' : 'invalid';
		return { session: state, accountExists, setupComplete };
	}
	if (accountExists && setupComplete) {
		if (validUntil.size >= MAX_CACHED) {
			// Forget the oldest rather than grow without bound.
			validUntil.delete(validUntil.keys().next().value!);
		}
		validUntil.set(key, now + VALID_CACHE_MS);
	}
	return { session: 'valid', accountExists, setupComplete };
}

/** Sign `token`'s session out at the API. Whether that worked does not matter to the
 *  browser, whose cookie is cleared either way. */
export async function endSession(token: string, upstream: typeof fetch = fetch): Promise<void> {
	forget(token);
	if (!looksLikeSession(token)) return;
	try {
		const response = await upstream(`${apiUrl()}/api/auth/sessions/current`, {
			method: 'DELETE',
			headers: bearer(token),
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
		await response.body?.cancel();
	} catch {
		// The session ends by itself when it expires.
	}
}
