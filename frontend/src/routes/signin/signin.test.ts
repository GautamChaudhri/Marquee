import { isRedirect } from '@sveltejs/kit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SignIn } from '#lib/server/auth.ts';
import { SESSION_COOKIE } from '#lib/server/session.ts';

const TOKEN = 'mqs_' + 'b'.repeat(43);
const answer = vi.fn<(key: string) => Promise<SignIn>>();
vi.mock('#lib/server/auth.ts', () => ({
	createSession: (key: string) => answer(key),
	checkSession: async () => 'invalid'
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

/** Submit the form with `key` on a site whose address (ORIGIN) is `origin`. */
async function submit(origin: string, client: string, key = 'the-api-key') {
	const url = new URL(`${origin}/signin`);
	const body = new FormData();
	body.set('key', key);
	const set = vi.fn();
	let result: unknown;
	try {
		result = await actions.default({
			request: new Request(url, { method: 'POST', body }),
			cookies: { set },
			url,
			getClientAddress: () => client
		} as never);
	} catch (err) {
		if (!isRedirect(err)) throw err;
	}
	return { set, result: result as { status: number; data: { message: string } } | undefined };
}

/** The cookie's options as the action set them, after the right key. */
async function signInAt(origin: string, client: string) {
	const { set } = await submit(origin, client);
	expect(set).toHaveBeenCalledOnce();
	const [name, value, options] = set.mock.calls[0]!;
	expect(name).toBe(SESSION_COOKIE);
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
	it('sends the typed key to the API and says when it is wrong', async () => {
		answer.mockResolvedValue({ ok: false, reason: 'invalid' });
		const { set, result } = await submit('http://marquee.lan', '192.0.2.10', ' typed-key ');
		expect(answer).toHaveBeenCalledWith('typed-key');
		expect(set).not.toHaveBeenCalled();
		expect(result).toMatchObject({ status: 401, data: { message: 'Invalid API key.' } });
	});

	it('says the API cannot be reached, which is not a wrong key', async () => {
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

	it('slows one visitor after repeated wrong keys before asking the API again', async () => {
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
