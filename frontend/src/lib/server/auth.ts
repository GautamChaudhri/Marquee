/** The web server's side of signing in. It holds no key: the API checks the key typed at
 *  sign-in and hands out a session token, which the `marquee_session` cookie carries and the
 *  proxy presents on every `/api` request.
 *
 *  A session is checked by asking the API (`GET /api/auth/state`). A positive answer is kept
 *  for at most VALID_CACHE_MS per token, so a page load does not ask twice; a session ended
 *  elsewhere (signed out, or the key regenerated) is refused by the API at once and by page
 *  loads here within that time. A cookie that cannot be a token is never sent: every browser
 *  reaches the API from this server's one address, where wrong credentials count against
 *  all of them.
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
	| { ok: false; reason: 'invalid' | 'limited' | 'unreachable'; retryAfterS?: number };

/** `open`: no valid session, and none is needed (developer mode). */
export type SessionState = 'valid' | 'open' | 'invalid' | 'unreachable';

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

/** Sign in: ask the API for a session for `key`. */
export async function createSession(key: string, upstream: typeof fetch = fetch): Promise<SignIn> {
	let response: Response;
	try {
		response = await upstream(`${apiUrl()}/api/auth/sessions`, {
			method: 'POST',
			headers: { 'content-type': 'application/json', accept: 'application/json' },
			body: JSON.stringify({ key }),
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
	} catch {
		return { ok: false, reason: 'unreachable' };
	}
	if (response.status === 201) {
		const body = (await response.json()) as { token?: unknown; expires_at?: unknown };
		if (looksLikeSession(body.token as string) && typeof body.expires_at === 'string') {
			return { ok: true, token: body.token as string, expiresAt: new Date(body.expires_at) };
		}
		return { ok: false, reason: 'unreachable' };
	}
	await response.body?.cancel();
	// 422: a key longer than any key can be.
	if (response.status === 401 || response.status === 422) return { ok: false, reason: 'invalid' };
	if (response.status === 429) {
		const retryAfterS = Number(response.headers.get('retry-after'));
		return {
			ok: false,
			reason: 'limited',
			retryAfterS: Number.isFinite(retryAfterS) && retryAfterS > 0 ? retryAfterS : 60
		};
	}
	return { ok: false, reason: 'unreachable' };
}

/** Whether `token` is a session the API still knows. */
export async function checkSession(
	token: string | undefined | null,
	now: number = Date.now(),
	upstream: typeof fetch = fetch
): Promise<SessionState> {
	const session = looksLikeSession(token) ? token : null;
	const key = session === null ? null : cacheKey(session);
	if (key !== null) {
		const until = validUntil.get(key);
		if (until !== undefined && until > now) return 'valid';
		validUntil.delete(key);
	}
	let response: Response;
	try {
		response = await upstream(`${apiUrl()}/api/auth/state`, {
			headers: { ...(session === null ? {} : bearer(session)), accept: 'application/json' },
			redirect: 'manual',
			signal: AbortSignal.timeout(AUTH_TIMEOUT_MS)
		});
	} catch {
		return 'unreachable';
	}
	// 429: this address has sent too many wrong credentials, and a valid one is never
	// refused, so this one is not valid.
	if (response.status === 429) {
		await response.body?.cancel();
		return 'invalid';
	}
	if (response.status !== 200) {
		await response.body?.cancel();
		return 'unreachable';
	}
	const body = (await response.json()) as { valid?: unknown; required?: unknown };
	if (body.valid !== true || key === null) return body.required === false ? 'open' : 'invalid';
	if (validUntil.size >= MAX_CACHED) {
		// Forget the oldest rather than grow without bound.
		validUntil.delete(validUntil.keys().next().value!);
	}
	validUntil.set(key, now + VALID_CACHE_MS);
	return 'valid';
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
