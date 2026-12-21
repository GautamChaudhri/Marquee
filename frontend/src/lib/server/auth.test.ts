import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('#lib/server/env.ts', () => ({ apiUrl: () => 'http://api.test:8000' }));

const { VALID_CACHE_MS, checkSession, createSession, endSession, forgetAll, looksLikeSession } =
	await import('./auth');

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
		const fetch = upstream(...values.map(() => Response.json({ required: true, valid: false })));
		for (const value of values) {
			expect(await checkSession(value, NOW, fetch)).toBe('invalid');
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
			Response.json({ required: false, valid: false }),
			Response.json({ required: true, valid: false }),
			Response.json({ required: false, valid: true })
		);
		expect(await checkSession(undefined, NOW, fetch)).toBe('open');
		expect(await checkSession(undefined, NOW + 1, fetch)).toBe('invalid');
		// A valid session is still a session, and is kept as one.
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('valid');
		expect(await checkSession(TOKEN, NOW + 1, fetch)).toBe('valid');
		expect(fetch).toHaveBeenCalledTimes(3);
	});

	it('is checked by asking the API with the token as the credential', async () => {
		const fetch = upstream(Response.json({ required: true, valid: true }));
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('valid');
		const { url, init } = sent(fetch);
		expect(url).toBe('http://api.test:8000/api/auth/state');
		expect(new Headers(init.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);
	});

	it('is believed for ten seconds at most', async () => {
		const fetch = upstream(
			Response.json({ required: true, valid: true }),
			Response.json({ required: true, valid: false })
		);
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('valid');
		expect(await checkSession(TOKEN, NOW + VALID_CACHE_MS - 1, fetch)).toBe('valid');
		expect(fetch).toHaveBeenCalledOnce();
		expect(VALID_CACHE_MS).toBeLessThanOrEqual(10_000);
		expect(await checkSession(TOKEN, NOW + VALID_CACHE_MS, fetch)).toBe('invalid');
	});

	it('is never believed when the API says no, or asks to wait', async () => {
		const fetch = upstream(
			Response.json({ required: true, valid: false }),
			new Response(null, { status: 429, headers: { 'retry-after': '30' } }),
			Response.json({ required: true, valid: false })
		);
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('invalid');
		expect(await checkSession(TOKEN, NOW + 1, fetch)).toBe('invalid');
		expect(await checkSession(TOKEN, NOW + 2, fetch)).toBe('invalid');
		expect(fetch).toHaveBeenCalledTimes(3);
	});

	it('cannot be checked while the API does not answer', async () => {
		const fetch = upstream(new TypeError('fetch failed'), new Response('', { status: 502 }));
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('unreachable');
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('unreachable');
	});
});

describe('signing in', () => {
	it('sends the key in the body and keeps the token the API gives', async () => {
		const expires = '2027-01-19T12:00:00+00:00';
		const fetch = upstream(Response.json({ token: TOKEN, expires_at: expires }, { status: 201 }));
		expect(await createSession('the key', fetch)).toEqual({
			ok: true,
			token: TOKEN,
			expiresAt: new Date(expires)
		});
		const { url, init } = sent(fetch);
		expect(url).toBe('http://api.test:8000/api/auth/sessions');
		expect(init.method).toBe('POST');
		expect(JSON.parse(String(init.body))).toEqual({ key: 'the key' });
		// Never in the address.
		expect(url).not.toContain('key');
	});

	it('tells a wrong key from a wait and from no answer', async () => {
		expect(await createSession('x', upstream(new Response('', { status: 401 })))).toEqual({
			ok: false,
			reason: 'invalid'
		});
		expect(await createSession('x', upstream(new Response('', { status: 422 })))).toEqual({
			ok: false,
			reason: 'invalid'
		});
		expect(
			await createSession(
				'x',
				upstream(new Response('', { status: 429, headers: { 'retry-after': '17' } }))
			)
		).toEqual({ ok: false, reason: 'limited', retryAfterS: 17 });
		expect(await createSession('x', upstream(new Response('', { status: 500 })))).toEqual({
			ok: false,
			reason: 'unreachable'
		});
		expect(await createSession('x', upstream(new TypeError('fetch failed')))).toEqual({
			ok: false,
			reason: 'unreachable'
		});
	});
});

describe('signing out', () => {
	it('ends the session at the API and forgets the cached answer', async () => {
		const fetch = upstream(
			Response.json({ required: true, valid: true }),
			new Response(null, { status: 204 }),
			Response.json({ required: true, valid: false })
		);
		expect(await checkSession(TOKEN, NOW, fetch)).toBe('valid');
		await endSession(TOKEN, fetch);
		const { url, init } = sent(fetch, 1);
		expect(url).toBe('http://api.test:8000/api/auth/sessions/current');
		expect(init.method).toBe('DELETE');
		expect(new Headers(init.headers).get('authorization')).toBe(`Bearer ${TOKEN}`);
		expect(await checkSession(TOKEN, NOW + 1, fetch)).toBe('invalid');
	});

	it('does not fail when the API does not answer', async () => {
		await expect(endSession(TOKEN, upstream(new TypeError('fetch failed')))).resolves.toBe(
			undefined
		);
	});
});
