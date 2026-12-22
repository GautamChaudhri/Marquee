import { isRedirect } from '@sveltejs/kit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { safeNext } from '#lib/server/session.ts';

// What the API says of each token; anything else is not a session it knows.
const VALID = 'mqs_' + 'v'.repeat(43);
const EXPIRED = 'mqs_' + 'e'.repeat(43);
const api = vi.hoisted(() => ({
	reachable: true,
	open: false,
	accountExists: true,
	setupComplete: true,
	asked: [] as (string | undefined)[],
	// What the API answers for the page's preferences (null: no answer), and who asked.
	prefs: null as null | {
		theme: 'dark' | 'light' | 'auto';
		time: '12' | '24';
		date: 'mdy' | 'dmy' | 'ymd';
	},
	prefsAsked: [] as (string | undefined)[],
	themeCookie: undefined as string | undefined
}));
vi.mock('#lib/server/auth.ts', () => ({
	checkAccess: async (token: string | undefined) => {
		api.asked.push(token);
		if (!api.reachable) {
			return { session: 'unreachable', accountExists: false, setupComplete: false };
		}
		const session = token === VALID ? 'valid' : api.open ? 'open' : 'invalid';
		return { session, accountExists: api.accountExists, setupComplete: api.setupComplete };
	}
}));

vi.mock('#lib/server/interface.ts', async (original) => ({
	...(await original<typeof import('#lib/server/interface.ts')>()),
	storedPrefs: async (token: string | undefined) => {
		api.prefsAsked.push(token);
		return api.prefs;
	}
}));

const { handle, takesPassword } = await import('./hooks.server');
const { HTML_TAG, THEME_COOKIE } = await import('#lib/server/interface.ts');

// Each test that counts failures uses a visitor of its own: the limiter outlives a test.
let visitor = '192.0.2.1';

function event(
	path: string,
	init: RequestInit = {},
	cookie?: string,
	origin = 'http://localhost:3000'
) {
	const url = new URL(`${origin}${path}`);
	const client = visitor;
	return {
		url,
		locals: {} as App.Locals,
		request: new Request(url, init),
		cookies: {
			get: vi.fn((name: string) =>
				name.startsWith('marquee_session')
					? cookie
					: name === THEME_COOKIE
						? api.themeCookie
						: undefined
			),
			set: vi.fn(),
			delete: vi.fn()
		},
		getClientAddress: () => client
	};
}

async function run(
	path: string,
	init: RequestInit = {},
	cookie?: string,
	origin?: string,
	answer: () => Response = () => new Response('page')
) {
	const resolve = vi.fn(async () => answer());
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
		api.accountExists = true;
		api.setupComplete = true;
		api.asked = [];
		api.prefs = null;
		api.prefsAsked = [];
		api.themeCookie = undefined;
	});

	/** The `<html>` tag the page went out with. */
	function tagOf(resolve: ReturnType<typeof vi.fn>): string {
		const options = resolve.mock.calls[0]?.[1] as
			{ transformPageChunk?: (input: { html: string; done: boolean }) => string } | undefined;
		const html = `${HTML_TAG}<head></head></html>`;
		return options?.transformPageChunk?.({ html, done: true }).split('<head>')[0] ?? html;
	}

	it("writes the owner's theme and formats on a page, and keeps the theme cookie", async () => {
		api.prefs = { theme: 'auto', time: '24', date: 'ymd' };
		const { resolve, event } = await run('/settings', {}, VALID);
		expect(api.prefsAsked).toEqual([VALID]);
		expect(tagOf(resolve)).toBe(
			'<html lang="en" data-theme="dark" data-theme-choice="auto" data-time-format="24"' +
				' data-date-format="ymd">'
		);
		expect(event.cookies.set).toHaveBeenCalledWith(
			THEME_COOKIE,
			'auto',
			expect.objectContaining({ path: '/', httpOnly: false, sameSite: 'strict' })
		);
		// A cookie already in step is not sent again; light renders light at once.
		api.prefs = { theme: 'light', time: '12', date: 'mdy' };
		api.themeCookie = 'light';
		const again = await run('/', {}, VALID);
		expect(tagOf(again.resolve)).toContain('data-theme="light" data-theme-choice="light"');
		expect(again.event.cookies.set).not.toHaveBeenCalled();
	});

	it('sign-in follows the theme cookie, else dark, and asks for no preferences', async () => {
		api.themeCookie = 'light';
		expect(tagOf((await run('/signin')).resolve)).toBe(
			'<html lang="en" data-theme="light" data-theme-choice="light" data-time-format="12"' +
				' data-date-format="mdy">'
		);
		api.themeCookie = 'sepia';
		expect(tagOf((await run('/signin')).resolve)).toContain('data-theme="dark"');
		expect(api.prefsAsked).toEqual([]);
	});

	it("keeps the cookie's theme when the API does not answer, and leaves /api alone", async () => {
		api.themeCookie = 'light';
		const page = await run('/activity', {}, VALID);
		expect(tagOf(page.resolve)).toContain('data-theme="light"');
		expect(page.event.cookies.set).not.toHaveBeenCalled();
		const proxied = await run('/api/movies', {}, VALID);
		expect(proxied.resolve.mock.calls[0]).toHaveLength(1);
		expect(api.prefsAsked).toEqual([VALID]);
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
			'marquee_session_3000',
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
		expect(page.event.locals).toEqual({
			open: true,
			setup: { accountExists: true, setupComplete: true }
		});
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

	it('passes a script header credential on without the origin check or the cookie', async () => {
		visitor = '192.0.2.10';
		const headerSets: Record<string, string>[] = [
			{ 'x-api-key': 'some-key' },
			{ authorization: 'Bearer some-key' }
		];
		for (const headers of headerSets) {
			// A change with no Origin, beside a valid cookie.
			const {
				response,
				resolve,
				event: given
			} = await run('/api/sync', { method: 'POST', headers }, VALID);
			expect(resolve).toHaveBeenCalledOnce();
			expect(given.locals.scriptCredential).toBe('some-key');
			expect(given.locals.sessionToken).toBeUndefined();
			expect(given.cookies.get).not.toHaveBeenCalled();
			expect(response?.headers.get('x-frame-options')).toBe('DENY');
		}
		expect(api.asked).toEqual([]);
	});

	it('leaves pages to the session, whatever header they carry', async () => {
		visitor = '192.0.2.11';
		const { redirect, resolve } = await run('/', { headers: { 'x-api-key': 'some-key' } });
		expect(resolve).not.toHaveBeenCalled();
		expect(redirect?.location).toBe('/signin');
	});

	it('refuses a header that cannot be a credential, without asking the API', async () => {
		visitor = '192.0.2.12';
		const { response, resolve } = await run('/api/worker', {
			headers: { authorization: 'Basic d3Jvbmc6d3Jvbmc=' }
		});
		expect(resolve).not.toHaveBeenCalled();
		expect(response?.status).toBe(401);
		expect(response?.headers.get('www-authenticate')).toBe('Bearer');
	});

	/** One header request as the visitor, and what the API answers it. */
	async function script(value: string, path = '/api/worker', answer?: () => Response) {
		return run(path, { headers: { 'x-api-key': value } }, undefined, undefined, answer);
	}
	const wrongKey = () =>
		Response.json(
			{ detail: 'invalid credential' },
			{ status: 401, headers: { 'www-authenticate': 'Bearer' } }
		);
	const wrongPassword = () => Response.json({ detail: 'Invalid password.' }, { status: 401 });

	it('answers 429 to a visitor after ten wrong keys, and never slows the right one', async () => {
		visitor = '192.0.2.13';
		for (let i = 0; i < 9; i++) {
			expect((await script(`wrong-${i}`, '/api/worker', wrongKey)).response?.status).toBe(401);
		}
		// The tenth, which cannot be a credential at all, counts the same.
		expect((await script('')).response?.status).toBe(401);
		const eleventh = await script('wrong-again', '/api/worker', wrongKey);
		expect(eleventh.response?.status).toBe(429);
		expect(Number(eleventh.response?.headers.get('retry-after'))).toBeGreaterThan(0);
		expect((await script('')).response?.status).toBe(429);
		// The right key, meanwhile: every time.
		for (let i = 0; i < 12; i++) expect((await script('right')).response?.status).toBe(200);
		// Neither do wrong keys hold up signing in with a password.
		expect((await script('right', '/api/auth/sessions')).response?.status).toBe(200);
		// Another visitor has a count of its own.
		visitor = '192.0.2.14';
		expect((await script('wrong', '/api/worker', wrongKey)).response?.status).toBe(401);
	});

	it('makes a visitor wait after five wrong passwords, however the path is written', async () => {
		visitor = '192.0.2.16';
		const paths = [
			'/api/auth/sessions',
			'/api/auth/sessions/',
			'/api/auth/%73essions',
			'/api/account/password',
			'/api/setup/account'
		];
		for (const path of paths) {
			expect((await script('right', path, wrongPassword)).response?.status).toBe(401);
		}
		const waiting = await script('right', '/api/auth/sessions');
		expect(waiting.response?.status).toBe(429);
		expect(waiting.resolve).not.toHaveBeenCalled();
		// Everything else goes on with the right key.
		expect((await script('right')).response?.status).toBe(200);
		expect(takesPassword('/api/%zz')).toBe(true);
		expect(takesPassword('/api/accounts')).toBe(false);
	});

	it('names the address that works when a form or a change comes from another', async () => {
		const elsewhere = { origin: 'http://192.0.2.200:3000' };
		const change = await run('/api/sync', { method: 'POST', headers: elsewhere }, VALID);
		const words =
			"Request refused: it did not come from Marquee's address, http://localhost:3000 " +
			'(MARQUEE_WEB_ORIGIN).';
		expect(await change.response?.json()).toEqual({ detail: words });
		const plain = await run('/signin', { method: 'POST', headers: elsewhere });
		expect(await plain.response?.text()).toBe(words);
		// The sign-in form itself sends this header and shows a failure's message.
		const form = await run('/signin', {
			method: 'POST',
			headers: { ...elsewhere, 'x-sveltekit-action': 'true' }
		});
		expect(form.response?.status).toBe(403);
		// In SvelteKit's own shape; the browser tests read it with SvelteKit's client.
		expect(await form.response?.json()).toEqual({
			type: 'failure',
			status: 403,
			data: JSON.stringify([{ message: 1 }, words])
		});
	});

	it('never writes a header credential to the log or into an answer of its own', async () => {
		visitor = '192.0.2.15';
		const said = vi.fn();
		const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((name) =>
			vi.spyOn(console, name).mockImplementation(said)
		);
		try {
			const secret = 'Secret-Value-0123456789';
			const answers: Response[] = [];
			// Refused by the API, refused here as unusable (a control character, too long), and
			// then waiting: every answer the web server writes itself, and anything it logs.
			for (const value of [secret, `${secret}\u0007`, secret.repeat(30)]) {
				const headerSets: Record<string, string>[] = [
					{ 'x-api-key': value },
					{ authorization: `Bearer ${value}` }
				];
				for (const headers of headerSets.concat(headerSets)) {
					const { response } = await run('/api/worker', { headers }, VALID, undefined, wrongKey);
					if (response) answers.push(response);
				}
			}
			expect(answers.map((r) => r.status)).toContain(429);
			for (const response of answers) expect(await response.text()).not.toContain(secret);
			expect(JSON.stringify(said.mock.calls)).not.toContain(secret);
		} finally {
			for (const spy of spies) spy.mockRestore();
		}
	});

	it('sends a signed-in browser from sign-in to where it was going, never to setup', async () => {
		expect((await run('/signin', {}, VALID)).redirect?.location).toBe('/');
		expect((await run('/signin?next=%2Factivity', {}, VALID)).redirect?.location).toBe('/activity');
		expect((await run('/signin?next=%2Fsetup', {}, VALID)).redirect?.location).toBe('/');
		// Developer mode: no sign-in needed, so none is shown.
		api.open = true;
		expect((await run('/signin')).redirect?.location).toBe('/');
	});

	it('sends a finished setup to the library', async () => {
		for (const cookie of [VALID, undefined]) {
			api.open = cookie === undefined;
			const { redirect, resolve } = await run('/setup?step=2', {}, cookie);
			expect(resolve).not.toHaveBeenCalled();
			expect(redirect?.location).toBe('/');
		}
		api.open = false;
		// Signed out: sign-in, which does not come back to setup.
		expect((await run('/setup')).redirect?.location).toBe('/signin');
	});
});

describe('the setup gate', () => {
	beforeEach(() => {
		api.reachable = true;
		api.open = false;
		api.accountExists = true;
		api.setupComplete = true;
		api.asked = [];
		api.prefs = null;
		api.prefsAsked = [];
		api.themeCookie = undefined;
	});

	it('with no account, sends every page to setup, sign-in too, developer mode or not', async () => {
		api.accountExists = false;
		api.setupComplete = false;
		for (const open of [false, true]) {
			api.open = open;
			for (const path of ['/', '/activity', '/movies/3?tab=runs', '/signin', '/settings']) {
				const { redirect, resolve } = await run(path);
				expect(resolve, path).not.toHaveBeenCalled();
				expect(redirect?.location, path).toBe('/setup');
			}
			const setup = await run('/setup');
			expect(setup.resolve).toHaveBeenCalledOnce();
			expect(setup.event.locals.setup).toEqual({ accountExists: false, setupComplete: false });
		}
	});

	it('with no account, opens only the system check of /api, and only to read it', async () => {
		api.accountExists = false;
		api.setupComplete = false;
		const checks = await run('/api/setup/checks');
		expect(checks.resolve).toHaveBeenCalledOnce();
		expect(checks.event.locals.open).toBe(true);
		for (const [path, init] of [
			['/api/movies', {}],
			['/api/setup/state', {}],
			['/api/setup/complete', { method: 'POST', headers: { origin: 'http://localhost:3000' } }],
			['/api/setup/checks', { method: 'POST', headers: { origin: 'http://localhost:3000' } }]
		] as const) {
			const { response, resolve } = await run(path, init);
			expect(resolve, path).not.toHaveBeenCalled();
			expect(response?.status, path).toBe(401);
		}
	});

	it('once the account exists, sends a browser without a session to sign-in', async () => {
		api.setupComplete = false;
		expect((await run('/setup')).redirect?.location).toBe('/signin');
		expect((await run('/activity')).redirect?.location).toBe('/signin?next=%2Factivity');
		expect((await run('/signin')).resolve).toHaveBeenCalledOnce();
		expect((await run('/api/setup/checks')).response?.status).toBe(401);
	});

	it('until setup is finished, sends the signed-in owner to setup and proxies /api', async () => {
		api.setupComplete = false;
		for (const path of ['/', '/activity', '/signin', '/signin?next=%2Factivity']) {
			expect((await run(path, {}, VALID)).redirect?.location, path).toBe('/setup');
		}
		const setup = await run('/setup?step=3', {}, VALID);
		expect(setup.resolve).toHaveBeenCalledOnce();
		expect(setup.event.locals).toMatchObject({
			sessionToken: VALID,
			setup: { accountExists: true, setupComplete: false }
		});
		const proxied = await run('/api/connections', {}, VALID);
		expect(proxied.resolve).toHaveBeenCalledOnce();
		expect(proxied.event.locals.sessionToken).toBe(VALID);
		// Developer mode does not skip setup either.
		api.open = true;
		expect((await run('/activity')).redirect?.location).toBe('/setup');
	});

	it('on an installation set up before accounts, shows only the account page', async () => {
		api.accountExists = false;
		api.setupComplete = true;
		// A session the key made before the update is the owner's proof; it goes along.
		const setup = await run('/setup', {}, VALID);
		expect(setup.resolve).toHaveBeenCalledOnce();
		expect(setup.event.locals).toMatchObject({
			sessionToken: VALID,
			setup: { accountExists: false, setupComplete: true }
		});
		expect((await run('/', {}, VALID)).redirect?.location).toBe('/setup');
		expect((await run('/review')).redirect?.location).toBe('/setup');
	});

	it('lets sign-out through in every state', async () => {
		const out = { method: 'POST', headers: { origin: 'http://localhost:3000' } };
		for (const [accountExists, setupComplete] of [
			[false, false],
			[true, false],
			[true, true]
		]) {
			api.accountExists = accountExists;
			api.setupComplete = setupComplete;
			for (const cookie of [VALID, undefined]) {
				const { resolve } = await run('/signout', out, cookie);
				expect(resolve).toHaveBeenCalledOnce();
			}
		}
	});

	it('says the API is unreachable on sign-in and setup too', async () => {
		api.reachable = false;
		for (const path of ['/signin', '/setup']) {
			const { response, resolve } = await run(path);
			expect(resolve).not.toHaveBeenCalled();
			expect(response?.status).toBe(503);
		}
	});
});
