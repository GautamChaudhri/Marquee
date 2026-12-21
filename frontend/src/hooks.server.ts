import { redirect } from '@sveltejs/kit';
import type { Handle } from '@sveltejs/kit/hooks';

/** Every request passes here first.
 *
 *  - Every response carries three security headers; when the site's address is https (the
 *    owner's reverse proxy serves it), also HSTS. Pages also carry the Content-Security-
 *    Policy, which SvelteKit itself sets from vite.config.ts.
 *  - A request that changes something (anything but GET, HEAD, OPTIONS) must come from this
 *    site's own pages, or it is refused with 403.
 *  - Only the sign-in page is open. Every other page, and every `/api/*` request, needs a
 *    session the API still knows (`#lib/server/auth.ts`): a page without one goes to sign-in
 *    and forgets the cookie, `/api/*` answers 401. While the API does not answer, a page
 *    answers 503 and `/api/*` 502.
 *
 *  Static assets (the built client files and `static/`) are served before this runs. */
import { checkSession } from '#lib/server/auth.ts';
import { securityHeaders } from '#lib/server/headers.ts';
import { isSafeMethod, isSameOrigin } from '#lib/server/origin.ts';
import { SESSION_COOKIE } from '#lib/server/session.ts';

const OPEN_PATHS = new Set(['/signin', '/signin/']);

function isApi(pathname: string): boolean {
	return pathname === '/api' || pathname.startsWith('/api/');
}

function refuse(pathname: string, status: number, detail: string): Response {
	return isApi(pathname)
		? Response.json({ detail }, { status })
		: new Response(detail, { status, headers: { 'content-type': 'text/plain; charset=utf-8' } });
}

function withSecurityHeaders(response: Response, url: URL): Response {
	for (const [name, value] of Object.entries(securityHeaders(url))) {
		try {
			if (!response.headers.has(name)) response.headers.set(name, value);
		} catch {
			// A response with immutable headers keeps its own.
		}
	}
	return response;
}

export const handle: Handle = async ({ event, resolve }) => {
	const { pathname } = event.url;
	if (!isSafeMethod(event.request.method) && !isSameOrigin(event.request, event.url)) {
		return withSecurityHeaders(
			refuse(pathname, 403, 'Cross-site requests are not allowed.'),
			event.url
		);
	}
	if (!OPEN_PATHS.has(pathname)) {
		const token = event.cookies.get(SESSION_COOKIE);
		const state = await checkSession(token);
		if (state === 'unreachable') {
			return withSecurityHeaders(
				isApi(pathname)
					? refuse(pathname, 502, 'API unreachable.')
					: refuse(pathname, 503, 'API unreachable. Reload this page once it is running.'),
				event.url
			);
		}
		if (state === 'invalid') {
			if (isApi(pathname)) {
				return withSecurityHeaders(refuse(pathname, 401, 'Sign in first.'), event.url);
			}
			// A cookie the API no longer knows (signed out elsewhere, expired, or the key was
			// regenerated) is forgotten, so this browser stops presenting it.
			if (token) {
				event.cookies.delete(SESSION_COOKIE, {
					path: '/',
					httpOnly: true,
					sameSite: 'strict',
					secure: event.url.protocol === 'https:'
				});
			}
			const next = `${pathname}${event.url.search}`;
			redirect(303, next === '/' ? '/signin' : `/signin?next=${encodeURIComponent(next)}`);
		}
		if (state === 'valid') event.locals.sessionToken = token;
		// Developer mode: no sign-in, and the proxy forwards without a credential.
		else event.locals.open = true;
	}
	return withSecurityHeaders(await resolve(event), event.url);
};
