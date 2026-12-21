import { isRedirect } from '@sveltejs/kit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SESSION_COOKIE, safeNext } from '#lib/server/session.ts';

// What the API says of each token; anything else is not a session it knows.
const VALID = 'mqs_' + 'v'.repeat(43);
const EXPIRED = 'mqs_' + 'e'.repeat(43);
const api = vi.hoisted(() => ({
	reachable: true,
	open: false,
	asked: [] as (string | undefined)[]
}));
vi.mock('#lib/server/auth.ts', () => ({
	checkSession: async (token: string | undefined) => {
		api.asked.push(token);
		if (!api.reachable) return 'unreachable';
		if (token === VALID) return 'valid';
		return api.open ? 'open' : 'invalid';
	}
}));

const { handle } = await import('./hooks.server');

function event(
	path: string,
	init: RequestInit = {},
	cookie?: string,
	origin = 'http://localhost:3000'
) {
	const url = new URL(`${origin}${path}`);
	return {
		url,
		locals: {} as App.Locals,
		request: new Request(url, init),
		cookies: {
			get: (name: string) => (name === SESSION_COOKIE ? cookie : undefined),
			delete: vi.fn()
		}
	};
}

async function run(path: string, init: RequestInit = {}, cookie?: string, origin?: string) {
	const resolve = vi.fn().mockResolvedValue(new Response('page'));
	const given = event(path, init, cookie, origin);
	try {
		const response = (await handle({ event: given, resolve } as never)) as Response;
		return { response, resolve, redirect: null, event: given };
	} catch (err) {
		if (isRedirect(err)) return { response: null, resolve, redirect: err, event: given };
		throw err;
	}
}

describe('the hooks', () => {
	beforeEach(() => {
		api.reachable = true;
		api.open = false;
		api.asked = [];
	});

	it('sends HSTS when the site is served over https, and only then', async () => {
		const https = await run('/signin', {}, undefined, 'https://marquee.example.org');
		expect(https.response?.headers.get('strict-transport-security')).toBe('max-age=31536000');
		expect(https.response?.headers.get('x-frame-options')).toBe('DENY');
		const refused = await run('/api/movies', {}, undefined, 'https://marquee.example.org');
		expect(refused.response?.status).toBe(401);
		expect(refused.response?.headers.get('strict-transport-security')).toBe('max-age=31536000');
		const http = await run('/signin');
		expect(http.response?.headers.get('strict-transport-security')).toBeNull();
		expect(http.response?.headers.get('x-content-type-options')).toBe('nosniff');
	});

	it('serves the sign-in page to anyone', async () => {
		const { response, resolve } = await run('/signin');
		expect(resolve).toHaveBeenCalledOnce();
		expect(response?.headers.get('x-frame-options')).toBe('DENY');
	});

	it('sends a page without a session to sign-in, remembering where it was going', async () => {
		const { redirect, resolve } = await run('/movies/3?tab=runs');
		expect(resolve).not.toHaveBeenCalled();
		expect(redirect?.status).toBe(303);
		expect(redirect?.location).toBe('/signin?next=%2Fmovies%2F3%3Ftab%3Druns');
		expect((await run('/')).redirect?.location).toBe('/signin');
	});

	it("sends any odd path to this site's sign-in, and sign-in back to this site", async () => {
		const base = 'http://localhost:3000';
		for (const path of [
			'//elsewhere.test/x',
			'/%09/elsewhere.test',
			'/\\elsewhere.test',
			'/.//x?a=%0a'
		]) {
			const { redirect } = await run(path);
			expect(redirect?.status, path).toBe(303);
			const location = new URL(redirect!.location, base);
			expect(location.origin, path).toBe(base);
			expect(location.pathname, path).toBe('/signin');
			const after = new URL(safeNext(location.searchParams.get('next')), base);
			expect(after.origin, path).toBe(base);
		}
	});

	it('answers /api without a session with 401, and with a bad or expired one too', async () => {
		for (const cookie of [undefined, 'forged.cookie', EXPIRED]) {
			const { response, resolve } = await run('/api/movies', {}, cookie);
			expect(response?.status).toBe(401);
			expect(await response?.json()).toEqual({ detail: 'Sign in first.' });
			expect(resolve).not.toHaveBeenCalled();
		}
	});

	it('forgets a cookie the API no longer knows when a page goes to sign-in', async () => {
		const { redirect, event: given } = await run('/activity', {}, EXPIRED);
		expect(redirect?.location).toBe('/signin?next=%2Factivity');
		expect(given.cookies.delete).toHaveBeenCalledWith(
			SESSION_COOKIE,
			expect.objectContaining({ path: '/', httpOnly: true, sameSite: 'strict' })
		);
		// No cookie: nothing to forget; the API is still asked whether a sign-in is needed.
		api.asked = [];
		const none = await run('/activity');
		expect(none.event.cookies.delete).not.toHaveBeenCalled();
		expect(api.asked).toEqual([undefined]);
	});

	it('with developer mode on, pages and /api need no session', async () => {
		api.open = true;
		const page = await run('/activity');
		expect(page.resolve).toHaveBeenCalledOnce();
		expect(page.event.locals).toEqual({ open: true });
		const proxied = await run('/api/movies');
		expect(proxied.resolve).toHaveBeenCalledOnce();
		// A session still goes along when there is one.
		const signedIn = await run('/api/movies', {}, VALID);
		expect(signedIn.event.locals).toEqual({ sessionToken: VALID });
		// The same-origin refusal stays.
		const attack = { method: 'POST', headers: { origin: 'http://attacker.test' } };
		expect((await run('/api/sync', attack)).response?.status).toBe(403);
	});

	it('lets a signed-in request through, with its session for the proxy', async () => {
		for (const path of ['/', '/activity', '/api/worker']) {
			const { resolve, event: given } = await run(path, {}, VALID);
			expect(resolve).toHaveBeenCalledOnce();
			expect(given.locals.sessionToken).toBe(VALID);
		}
	});

	it('says the API is unreachable rather than signing anyone out', async () => {
		api.reachable = false;
		const page = await run('/activity', {}, VALID);
		expect(page.response?.status).toBe(503);
		expect(page.event.cookies.delete).not.toHaveBeenCalled();
		const proxied = await run('/api/worker', {}, VALID);
		expect(proxied.response?.status).toBe(502);
		expect(await proxied.response?.json()).toEqual({ detail: 'API unreachable.' });
	});

	it('refuses a cross-origin change with 403, signed in or not', async () => {
		const cookie = VALID;
		const attack = { method: 'POST', headers: { origin: 'http://attacker.test' } };
		const api = await run('/api/sync', attack, cookie);
		expect(api.response?.status).toBe(403);
		expect(api.resolve).not.toHaveBeenCalled();
		const signin = await run('/signin', attack);
		expect(signin.response?.status).toBe(403);
		const ours = await run(
			'/api/sync',
			{ method: 'POST', headers: { origin: 'http://localhost:3000' } },
			cookie
		);
		expect(ours.resolve).toHaveBeenCalledOnce();
	});

	it('serves the sign-in page without asking the API', async () => {
		expect((await run('/signin', {}, VALID)).resolve).toHaveBeenCalledOnce();
		expect(api.asked).toEqual([]);
	});
});
