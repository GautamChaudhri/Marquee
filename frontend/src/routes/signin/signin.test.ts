import { isRedirect } from '@sveltejs/kit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SignIn } from '#lib/server/auth.ts';
import { sessionCookie } from '#lib/server/session.ts';

const TOKEN = 'mqs_' + 'b'.repeat(43);
const answer = vi.fn<(username: string, password: string) => Promise<SignIn>>();
vi.mock('#lib/server/auth.ts', () => ({
	createSession: (username: string, password: string) => answer(username, password)
}));

const { actions } = await import('./+page.server');

beforeEach(() => {
	answer.mockReset();
	answer.mockResolvedValue({
		ok: true,
		token: TOKEN,
		expiresAt: new Date(Date.now() + 30 * 86_400_000)
	});
});

/** Submit the form on a site whose address (ORIGIN) is `origin`. */
async function submit(
	origin: string,
	client: string,
	username = 'owner',
	password = 'the password',
	locals: App.Locals = { setup: { accountExists: true, setupComplete: true } }
) {
	const url = new URL(`${origin}/signin`);
	const body = new FormData();
	body.set('username', username);
	body.set('password', password);
	const set = vi.fn();
	let result: unknown;
	let location: string | null = null;
	try {
		result = await actions.default({
			request: new Request(url, { method: 'POST', body }),
			cookies: { set },
			url,
			locals,
			getClientAddress: () => client
		} as never);
	} catch (err) {
		if (!isRedirect(err)) throw err;
		location = err.location;
	}
	return {
		set,
		location,
		result: result as { status: number; data: { message: string; username: string } } | undefined
	};
}

/** The cookie's options as the action set them, after the right password. */
async function signInAt(origin: string, client: string) {
	const { set } = await submit(origin, client);
	expect(set).toHaveBeenCalledOnce();
	const [name, value, options] = set.mock.calls[0]!;
	expect(name).toBe(sessionCookie(new URL(origin)));
	expect(value).toBe(TOKEN);
	return options as Record<string, unknown>;
}

describe('the session cookie', () => {
	it('is Secure when the site is served over https (behind a reverse proxy)', async () => {
		const options = await signInAt('https://marquee.example.org', '192.0.2.1');
		expect(options).toMatchObject({ secure: true, httpOnly: true, sameSite: 'strict' });
	});

	it('is not Secure over plain HTTP, where a browser would never send it back', async () => {
		const options = await signInAt('http://marquee.example.lan:3000', '192.0.2.2');
		expect(options).toMatchObject({ secure: false, httpOnly: true, sameSite: 'strict' });
		expect(options.maxAge).toBeGreaterThan(30 * 86_400 - 5);
		expect(options.maxAge).toBeLessThanOrEqual(30 * 86_400);
	});
});

describe('signing in', () => {
	it('goes on to setup while setup is not finished, and to the library after', async () => {
		const unfinished = await submit('http://marquee.lan', '192.0.2.30', 'owner', 'pw', {
			setup: { accountExists: true, setupComplete: false }
		});
		expect(unfinished.set).toHaveBeenCalledOnce();
		expect(unfinished.location).toBe('/setup');
		expect((await submit('http://marquee.lan', '192.0.2.31')).location).toBe('/');
	});

	it('sends the username and password to the API and says when they are wrong', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'invalid' });
		const { set, result } = await submit('http://marquee.lan', '192.0.2.10', ' owner ', ' pw ');
		// The username is trimmed; the password is sent as typed.
		expect(answer).toHaveBeenCalledWith('owner', ' pw ');
		expect(set).not.toHaveBeenCalled();
		expect(result).toMatchObject({
			status: 401,
			data: { message: 'Invalid username or password.', username: 'owner' }
		});
	});

	it('refuses an empty field without asking the API, and counts it', async () => {
		const { result } = await submit('http://marquee.lan', '192.0.2.15', 'owner', '');
		expect(answer).not.toHaveBeenCalled();
		expect(result).toMatchObject({
			status: 401,
			data: { message: 'Invalid username or password.' }
		});
	});

	it('goes to setup when no account exists yet', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'no-account' });
		const url = new URL('http://marquee.lan/signin');
		const body = new FormData();
		body.set('username', 'owner');
		body.set('password', 'the password');
		let thrown: unknown = null;
		try {
			await actions.default({
				request: new Request(url, { method: 'POST', body }),
				cookies: { set: vi.fn() },
				url,
				getClientAddress: () => '192.0.2.16'
			} as never);
		} catch (err) {
			thrown = err;
		}
		expect(isRedirect(thrown) && thrown.location).toBe('/setup');
	});

	it('says the API cannot be reached, which is not a wrong password', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'unreachable' });
		const { result } = await submit('http://marquee.lan', '192.0.2.11');
		expect(result).toMatchObject({
			status: 503,
			data: { message: 'API unreachable. Try again once it is running.' }
		});
		// Not counted: the same visitor may try again at once, as often as it likes.
		for (let i = 0; i < 12; i++) await submit('http://marquee.lan', '192.0.2.11');
		answer.mockResolvedValue({ ok: false, reason: 'invalid' });
		const wrong = await submit('http://marquee.lan', '192.0.2.11');
		expect(wrong.result?.status).toBe(401);
	});

	it('passes on the API asking to wait', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'limited', retryAfterS: 42 });
		const { result } = await submit('http://marquee.lan', '192.0.2.12');
		expect(result).toMatchObject({
			status: 429,
			data: { message: 'Too many attempts. Try again in 42 s.' }
		});
	});

	it('slows one visitor after repeated wrong passwords before asking the API again', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'invalid' });
		for (let i = 0; i < 5; i++) await submit('http://marquee.lan', '192.0.2.13');
		answer.mockClear();
		const { result } = await submit('http://marquee.lan', '192.0.2.13');
		expect(result?.status).toBe(429);
		expect(answer).not.toHaveBeenCalled();
		// Another visitor is not slowed.
		const other = await submit('http://marquee.lan', '192.0.2.14');
		expect(other.result?.status).toBe(401);
	});
});
