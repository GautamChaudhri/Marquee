import { afterEach, describe, expect, it, vi } from 'vitest';
import { call, createApi, signInOnUnauthorized, signInUrl } from './client';

afterEach(() => {
	vi.unstubAllGlobals();
});

function respond(status: number, body: unknown): typeof fetch {
	return vi.fn(async () => Response.json(body, { status })) as unknown as typeof fetch;
}

describe('the API client', () => {
	it('calls this site’s own /api and folds the answer into a result', async () => {
		const upstream = respond(200, {
			running: true,
			since: null,
			queued: 2,
			running_jobs: 0,
			failed: 0
		});
		const api = createApi({ baseUrl: 'http://localhost:3000', fetch: upstream });
		const result = await call(api.GET('/api/worker'));
		expect(result).toEqual({
			ok: true,
			status: 200,
			data: { running: true, since: null, queued: 2, running_jobs: 0, failed: 0 }
		});
		const request = (upstream as unknown as ReturnType<typeof vi.fn>).mock.calls[0]![0] as Request;
		expect(request.url).toBe('http://localhost:3000/api/worker');
		expect(request.headers.has('x-api-key')).toBe(false);
	});

	it('turns a refusal into a readable message', async () => {
		const api = createApi({
			baseUrl: 'http://localhost:3000',
			fetch: respond(409, { detail: 'movie 3 (Heat) has no TMDB id' })
		});
		const result = await call(
			api.POST('/api/movies/{movie_id}/run', { params: { path: { movie_id: 3 } } })
		);
		expect(result).toEqual({ ok: false, status: 409, message: 'Movie 3 (Heat) has no TMDB id.' });
	});

	it('turns a network failure into a result, not a throw', async () => {
		const broken = vi.fn(async () => {
			throw new TypeError('fetch failed');
		}) as unknown as typeof fetch;
		const api = createApi({ baseUrl: 'http://localhost:3000', fetch: broken });
		const result = await call(api.GET('/api/worker'));
		expect(result.ok).toBe(false);
		expect(result.ok ? '' : result.message).toMatch(/unreachable/i);
	});
});

describe('a 401', () => {
	it('sends the browser to sign-in, then back where it was', async () => {
		vi.stubGlobal('window', { location: { pathname: '/movies/4', search: '?tab=x' } });
		const go = vi.fn();
		const middleware = signInOnUnauthorized(go);
		await middleware.onResponse!({ response: new Response(null, { status: 401 }) } as never);
		expect(go).toHaveBeenCalledWith('/signin?next=%2Fmovies%2F4%3Ftab%3Dx');
		await middleware.onResponse!({ response: new Response(null, { status: 404 }) } as never);
		expect(go).toHaveBeenCalledOnce();
	});

	it('stays on the page when it refuses a typed current password, not the session', async () => {
		vi.stubGlobal('window', { location: { pathname: '/settings', search: '' } });
		const go = vi.fn();
		const middleware = signInOnUnauthorized(go);
		const change = new Request('http://localhost:3000/api/account/password', { method: 'PUT' });
		const refusal = (detail: string) => Response.json({ detail }, { status: 401 });
		await middleware.onResponse!({
			request: change,
			response: refusal('Invalid current password.')
		} as never);
		expect(go).not.toHaveBeenCalled();
		// The session itself refused, on the same route: sign in again.
		await middleware.onResponse!({ request: change, response: refusal('Sign in first.') } as never);
		expect(go).toHaveBeenCalledWith('/signin?next=%2Fsettings');
		// The same words from any other route are no exception.
		const other = new Request('http://localhost:3000/api/account', { method: 'PUT' });
		await middleware.onResponse!({
			request: other,
			response: refusal('Invalid current password.')
		} as never);
		expect(go).toHaveBeenCalledTimes(2);
	});

	it('goes to plain sign-in from the library', () => {
		expect(signInUrl({ pathname: '/', search: '' })).toBe('/signin');
	});

	it('only ever names a path of this site', () => {
		// A browser's location.pathname is already parsed: no tab, line break, or backslash
		// survives in it. Whatever it holds, the answer is this site's sign-in page.
		for (const pathname of ['//elsewhere.test/x', '/%09/elsewhere.test', '/.//x', '/a\\b']) {
			const url = signInUrl({ pathname, search: '?q=%0a' });
			expect(url.startsWith('/signin?next='), pathname).toBe(true);
			expect(new URL(url, 'http://localhost:3000').origin).toBe('http://localhost:3000');
			expect(new URL(url, 'http://localhost:3000').pathname).toBe('/signin');
		}
	});
});
