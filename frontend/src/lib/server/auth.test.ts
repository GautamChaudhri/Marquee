import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('#lib/server/env.ts', () => ({ apiUrl: () => 'http://api.test:8000' }));

const {
	VALID_CACHE_MS,
	checkAccess,
	createAccount,
	createSession,
	endSession,
	forgetAll,
	looksLikeSession
} = await import('./auth');

const TOKEN = 'mqs_' + 'c'.repeat(43);
const NOW = Date.UTC(2026, 11, 20, 12);

function upstream(...answers: (Response | Error)[]) {
	const fn = vi.fn();
	for (const answer of answers) {
		if (answer instanceof Error) fn.mockRejectedValueOnce(answer);
		else fn.mockResolvedValueOnce(answer);
	}
	return fn;
}

function sent(fn: ReturnType<typeof vi.fn>, call = 0): { url: string; init: RequestInit } {
	const [url, init] = fn.mock.calls[call] as [string, RequestInit];
	return { url, init };
}

beforeEach(() => forgetAll());

/** The API's answer to `GET /api/auth/state`; set up and signed in unless told otherwise. */
function state(
	fields: Partial<{
		required: boolean;
		valid: boolean;
		account_exists: boolean;
		setup_complete: boolean;
	}> = {}
): Response {
	return Response.json({
		required: true,
		valid: false,
		account_exists: true,
		setup_complete: true,
		...fields
	});
}

/** The session part of what `checkAccess` says. */
async function sessionOf(...args: Parameters<typeof checkAccess>): Promise<string> {
	return (await checkAccess(...args)).session;
}

describe('a session cookie', () => {
	it('has the shape of a token or is never sent', async () => {
		expect(looksLikeSession(TOKEN)).toBe(true);
		const values = [
			undefined,
			'',
			'mqs_short',
			`${TOKEN}x`,
			'x'.repeat(47),
			'mqs_' + '+'.repeat(43)
		];
		const fetch = upstream(...values.map(() => state()));
		for (const value of values) {
			expect(await sessionOf(value, NOW, fetch)).toBe('invalid');
		}
		// Every browser reaches the API from this server's address: a cookie that cannot be a
		// token never costs the others a wrong attempt there. Only whether one is needed is
		// asked, with no credential.
		for (let call = 0; call < values.length; call += 1) {
			expect(new Headers(sent(fetch, call).init.headers).get('authorization')).toBeNull();
		}
	});

	it('is not needed while developer mode is on, and that answer is never kept', async () => {
		const fetch = upstream(
			state({ required: false }),
			state(),
			state({ required: false, valid: true })
		);
		expect(await sessionOf(undefined, NOW, fetch)).toBe('open');
		expect(await sessionOf(undefined, NOW + 1, fetch)).toBe('invalid');
		// A valid session is still a session, and is kept as one.
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('valid');
		expect(await sessionOf(TOKEN, NOW + 1, fetch)).toBe('valid');
		expect(fetch).toHaveBeenCalledTimes(3);
	});

	it('is checked by asking the API with the token as the credential', async () => {
		const fetch = upstream(state({ valid: true }));
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('valid');
		const { url, init } = sent(fetch);
		expect(url).toBe('http://api.test:8000/api/auth/state');
		expect(new Headers(init.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);
	});

	it('is believed for ten seconds at most', async () => {
		const fetch = upstream(state({ valid: true }), state());
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('valid');
		expect(await sessionOf(TOKEN, NOW + VALID_CACHE_MS - 1, fetch)).toBe('valid');
		expect(fetch).toHaveBeenCalledOnce();
		expect(VALID_CACHE_MS).toBeLessThanOrEqual(10_000);
		expect(await sessionOf(TOKEN, NOW + VALID_CACHE_MS, fetch)).toBe('invalid');
	});

	it('is never believed when the API says no, or asks to wait', async () => {
		const fetch = upstream(
			state(),
			new Response(null, { status: 429, headers: { 'retry-after': '30' } }),
			state({ valid: true }),
			state()
		);
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('invalid');
		// Asked to wait: asked again without the token, which is never refused, to learn how
		// far setup has come; the token is still not believed.
		expect(await checkAccess(TOKEN, NOW + 1, fetch)).toEqual({
			session: 'invalid',
			accountExists: true,
			setupComplete: true
		});
		expect(new Headers(sent(fetch, 2).init.headers).get('authorization')).toBeNull();
		expect(await sessionOf(TOKEN, NOW + 2, fetch)).toBe('invalid');
		expect(fetch).toHaveBeenCalledTimes(4);
	});

	it('cannot be checked while the API does not answer', async () => {
		const fetch = upstream(
			new TypeError('fetch failed'),
			new Response('', { status: 502 }),
			new Response('', { status: 503 })
		);
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('unreachable');
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('unreachable');
		// 503: the API answers, its database does not, so it cannot say which page to send.
		expect(await checkAccess(undefined, NOW, fetch)).toEqual({
			session: 'unreachable',
			accountExists: false,
			setupComplete: false
		});
	});
});

describe('how far setup has come', () => {
	it('is read in the same question as the session', async () => {
		const fetch = upstream(
			state({ account_exists: false, setup_complete: false }),
			state({ account_exists: false, setup_complete: true, valid: true }),
			state({ valid: true, setup_complete: false })
		);
		expect(await checkAccess(undefined, NOW, fetch)).toEqual({
			session: 'invalid',
			accountExists: false,
			setupComplete: false
		});
		// Set up before accounts existed, with a session the key made then.
		expect(await checkAccess(TOKEN, NOW, fetch)).toEqual({
			session: 'valid',
			accountExists: false,
			setupComplete: true
		});
		expect(await checkAccess(TOKEN, NOW + 1, fetch)).toEqual({
			session: 'valid',
			accountExists: true,
			setupComplete: false
		});
	});

	it('keeps a valid session only once the account exists and setup is finished', async () => {
		const fetch = upstream(
			state({ valid: true, setup_complete: false }),
			state({ valid: true, setup_complete: false }),
			state({ valid: true }),
			state({ valid: false })
		);
		// During setup every request asks: finishing it must show at the next page load.
		expect((await checkAccess(TOKEN, NOW, fetch)).setupComplete).toBe(false);
		expect((await checkAccess(TOKEN, NOW + 1, fetch)).setupComplete).toBe(false);
		expect(await checkAccess(TOKEN, NOW + 2, fetch)).toEqual({
			session: 'valid',
			accountExists: true,
			setupComplete: true
		});
		// Kept from here on, for at most VALID_CACHE_MS.
		expect(await checkAccess(TOKEN, NOW + 3, fetch)).toEqual({
			session: 'valid',
			accountExists: true,
			setupComplete: true
		});
		expect(fetch).toHaveBeenCalledTimes(3);
		expect(await sessionOf(TOKEN, NOW + 2 + VALID_CACHE_MS, fetch)).toBe('invalid');
	});

	it('is not believed from an answer that does not say it', async () => {
		const fetch = upstream(Response.json({ required: true, valid: false }));
		expect(await checkAccess(undefined, NOW, fetch)).toEqual({
			session: 'invalid',
			accountExists: false,
			setupComplete: false
		});
	});
});

describe('signing in', () => {
	it('sends the username and password in the body and keeps the token the API gives', async () => {
		const expires = '2027-01-19T12:00:00+00:00';
		const fetch = upstream(Response.json({ token: TOKEN, expires_at: expires }, { status: 201 }));
		expect(await createSession('owner', 'the password', fetch)).toEqual({
			ok: true,
			token: TOKEN,
			expiresAt: new Date(expires)
		});
		const { url, init } = sent(fetch);
		expect(url).toBe('http://api.test:8000/api/auth/sessions');
		expect(init.method).toBe('POST');
		expect(JSON.parse(String(init.body))).toEqual({ username: 'owner', password: 'the password' });
		// Never in the address.
		expect(url).not.toContain('password');
	});

	it('tells a wrong password from no account, a wait, and no answer', async () => {
		const signIn = (answer: Response | Error) => createSession('o', 'p', upstream(answer));
		expect(await signIn(new Response('', { status: 401 }))).toEqual({
			ok: false,
			reason: 'invalid'
		});
		expect(await signIn(new Response('', { status: 422 }))).toEqual({
			ok: false,
			reason: 'invalid'
		});
		expect(await signIn(new Response('', { status: 409 }))).toEqual({
			ok: false,
			reason: 'no-account'
		});
		expect(
			await signIn(new Response('', { status: 429, headers: { 'retry-after': '17' } }))
		).toEqual({ ok: false, reason: 'limited', retryAfterS: 17 });
		expect(await signIn(new Response('', { status: 500 }))).toEqual({
			ok: false,
			reason: 'unreachable'
		});
		expect(await signIn(new TypeError('fetch failed'))).toEqual({
			ok: false,
			reason: 'unreachable'
		});
	});
});

describe('making the account', () => {
	it('sends the username and password, with proof only when there is some', async () => {
		const expires = '2027-01-19T12:00:00+00:00';
		const made = () => Response.json({ token: TOKEN, expires_at: expires }, { status: 201 });
		const fetch = upstream(made(), made());
		expect(await createAccount('owner', 'a long password', null, fetch)).toEqual({
			ok: true,
			token: TOKEN,
			expiresAt: new Date(expires)
		});
		const first = sent(fetch);
		expect(first.url).toBe('http://api.test:8000/api/setup/account');
		expect(first.init.method).toBe('POST');
		expect(JSON.parse(String(first.init.body))).toEqual({
			username: 'owner',
			password: 'a long password'
		});
		expect(new Headers(first.init.headers).get('authorization')).toBeNull();
		await createAccount('owner', 'a long password', 'the-api-key', fetch);
		expect(new Headers(sent(fetch, 1).init.headers).get('authorization')).toBe(
			'Bearer the-api-key'
		);
	});

	it("passes on the account's own refusal, and tells the others apart", async () => {
		const make = (answer: Response | Error) => createAccount('owner', 'p', null, upstream(answer));
		expect(
			await make(Response.json({ detail: 'Password: 8 characters minimum.' }, { status: 422 }))
		).toEqual({ ok: false, reason: 'refused', message: 'Password: 8 characters minimum.' });
		expect(await make(Response.json({ detail: [{ msg: 'too long' }] }, { status: 422 }))).toEqual({
			ok: false,
			reason: 'refused',
			message: 'Account: refused.'
		});
		expect(await make(new Response('', { status: 409 }))).toEqual({
			ok: false,
			reason: 'exists'
		});
		expect(await make(new Response('', { status: 401 }))).toEqual({ ok: false, reason: 'proof' });
		expect(await make(new Response('', { status: 429, headers: { 'retry-after': '9' } }))).toEqual({
			ok: false,
			reason: 'limited',
			retryAfterS: 9
		});
		expect(await make(new TypeError('fetch failed'))).toEqual({
			ok: false,
			reason: 'unreachable'
		});
	});
});

describe('signing out', () => {
	it('ends the session at the API and forgets the cached answer', async () => {
		const fetch = upstream(state({ valid: true }), new Response(null, { status: 204 }), state());
		expect(await sessionOf(TOKEN, NOW, fetch)).toBe('valid');
		await endSession(TOKEN, fetch);
		const { url, init } = sent(fetch, 1);
		expect(url).toBe('http://api.test:8000/api/auth/sessions/current');
		expect(init.method).toBe('DELETE');
		expect(new Headers(init.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);
		expect(await sessionOf(TOKEN, NOW + 1, fetch)).toBe('invalid');
	});

	it('does not fail when the API does not answer', async () => {
		await expect(endSession(TOKEN, upstream(new TypeError('fetch failed')))).resolves.toBe(
			undefined
		);
	});
});
