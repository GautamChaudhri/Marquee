import { redirect } from '@sveltejs/kit';
import type { RequestEvent } from '@sveltejs/kit';
import type { Handle } from '@sveltejs/kit/hooks';

/** Every request passes here first.
 *
 *  - Every response carries three security headers; when the site's address is https (the
 *    owner's reverse proxy serves it), also HSTS. Pages also carry the Content-Security-
 *    Policy, which SvelteKit itself sets from vite.config.ts.
 *  - A request that changes something (anything but GET, HEAD, OPTIONS) must come from this
 *    site's own pages, or it is refused with 403.
 *  - One question to the API (`#lib/server/auth.ts`) decides where a page goes, in this
 *    order. No account yet: every page goes to `/setup`, sign-in too, developer mode or not.
 *    No valid session (and not developer mode): sign-in, which forgets the cookie. Setup
 *    not finished: every page goes to `/setup`. Setup finished: `/setup` goes to `/`, and
 *    sign-in to where it was going. `/api/*` needs a valid session (or developer mode) and
 *    answers 401 without one, except the setup's system check, which the API answers
 *    without a credential until the account exists. While the API does not answer, a page
 *    answers 503 and `/api/*` 502.
 *  - A script may use `/api/*` here as at the API: with `Authorization: Bearer <value>` or
 *    `X-Api-Key: <value>` (`#lib/server/credential.ts`), passed on for the API to decide.
 *    Such a request is never checked for its origin (a page on another site cannot set
 *    either header: that needs a CORS preflight, and this server grants none), and its
 *    cookie is neither read nor sent, even when the header's value is wrong. Wrong ones
 *    count against the visitor with the sign-in page's failures, before the API is asked.
 *  - A page is sent with the owner's theme, time format, and date format on `<html>`
 *    (`#lib/server/interface.ts`): read from the API with the browser's session, or,
 *    without one (sign-in, and setup before the account exists), the theme from the
 *    `marquee_theme` cookie (dark without one).
 *
 *  Static assets (the built client files and `static/`) are served before this runs. */
import { type Access, checkAccess } from '#lib/server/auth.ts';
import { type HeaderCredential, headerCredential } from '#lib/server/credential.ts';
import { securityHeaders } from '#lib/server/headers.ts';
import {
	DEFAULT_PREFS,
	HTML_TAG,
	htmlTag,
	type InterfacePrefs,
	storedPrefs,
	THEME_COOKIE,
	themeOf
} from '#lib/server/interface.ts';
import { isSafeMethod, isSameOrigin } from '#lib/server/origin.ts';
import { signInFailures } from '#lib/server/rate-limit.ts';
import { SESSION_COOKIE, safeNext } from '#lib/server/session.ts';

const SIGN_IN_PATHS = new Set(['/signin', '/signin/']);
const SETUP_PATHS = new Set(['/setup', '/setup/']);
/** Signing out works whatever the state: it ends at most the browser's own session. */
const SIGN_OUT_PATHS = new Set(['/signout', '/signout/']);
/** Answered by the API without a credential until the account exists. */
const SETUP_CHECKS = '/api/setup/checks';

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

/** `/api/*` with a header credential: the visitor's wait first, then the value's shape; the
 *  API decides the rest, and a 401 from it counts one failure. */
async function scriptRequest(
	event: RequestEvent,
	resolve: (event: RequestEvent) => Promise<Response>,
	presented: NonNullable<HeaderCredential>
): Promise<Response> {
	const client = event.getClientAddress();
	const waitMs = signInFailures.retryAfterMs(client, Date.now());
	if (waitMs > 0) {
		const seconds = Math.ceil(waitMs / 1000);
		return Response.json(
			{ detail: `Too many attempts. Try again in ${seconds} s.` },
			{ status: 429, headers: { 'retry-after': String(seconds) } }
		);
	}
	if (presented.value === null) {
		signInFailures.fail(client, Date.now());
		return Response.json(
			{ detail: 'Invalid credential.' },
			{ status: 401, headers: { 'www-authenticate': 'Bearer' } }
		);
	}
	event.locals.scriptCredential = presented.value;
	const response = await resolve(event);
	if (response.status === 401) signInFailures.fail(client, Date.now());
	return response;
}

export const handle: Handle = async ({ event, resolve }) => {
	const { pathname } = event.url;
	if (isApi(pathname)) {
		const presented = headerCredential(event.request.headers);
		if (presented !== null) {
			return withSecurityHeaders(await scriptRequest(event, resolve, presented), event.url);
		}
	}
	if (!isSafeMethod(event.request.method) && !isSameOrigin(event.request, event.url)) {
		return withSecurityHeaders(
			refuse(pathname, 403, 'Cross-site requests are not allowed.'),
			event.url
		);
	}
	const token = event.cookies.get(SESSION_COOKIE);
	const access = await checkAccess(token);
	if (access.session === 'unreachable') {
		return withSecurityHeaders(
			isApi(pathname)
				? refuse(pathname, 502, 'API unreachable.')
				: refuse(pathname, 503, 'API unreachable. Reload this page once it is running.'),
			event.url
		);
	}
	if (access.session === 'valid') event.locals.sessionToken = token;
	// Developer mode: no sign-in, and the proxy forwards without a credential.
	else if (access.session === 'open') event.locals.open = true;
	if (isApi(pathname)) {
		if (access.session === 'invalid') {
			if (
				!access.accountExists &&
				pathname === SETUP_CHECKS &&
				isSafeMethod(event.request.method)
			) {
				event.locals.open = true;
			} else {
				return withSecurityHeaders(refuse(pathname, 401, 'Sign in first.'), event.url);
			}
		}
		return withSecurityHeaders(await resolve(event), event.url);
	}
	// A cookie the API no longer knows (signed out elsewhere, expired, the password changed,
	// or the key regenerated) is forgotten, so this browser stops presenting it.
	if (access.session === 'invalid' && token) {
		event.cookies.delete(SESSION_COOKIE, {
			path: '/',
			httpOnly: true,
			sameSite: 'strict',
			secure: event.url.protocol === 'https:'
		});
	}
	const target = pageTarget(pathname, event.url, access);
	if (target !== null) redirect(303, target);
	event.locals.setup = {
		accountExists: access.accountExists,
		setupComplete: access.setupComplete
	};
	const prefs = await pagePrefs(event);
	return withSecurityHeaders(
		await resolve(event, {
			transformPageChunk: ({ html }) => html.replace(HTML_TAG, htmlTag(prefs))
		}),
		event.url
	);
};

/** Where a page request must go instead, or null when it may be served. */
function pageTarget(pathname: string, url: URL, access: Access): string | null {
	if (SIGN_OUT_PATHS.has(pathname)) return null;
	const signIn = SIGN_IN_PATHS.has(pathname);
	const setup = SETUP_PATHS.has(pathname);
	if (!access.accountExists) return setup ? null : '/setup';
	if (access.session === 'invalid') {
		if (signIn) return null;
		const next = `${pathname}${url.search}`;
		return next === '/' || setup ? '/signin' : `/signin?next=${encodeURIComponent(next)}`;
	}
	if (!access.setupComplete) return setup ? null : '/setup';
	if (setup) return '/';
	if (signIn) return safeNext(url.searchParams.get('next'));
	return null;
}

/** The preferences a page is sent with. A signed-in page (or any, in developer mode) asks
 *  the API and keeps the theme cookie in step; the sign-in page, or an API that does not
 *  answer, uses the cookie's theme. */
async function pagePrefs(event: RequestEvent): Promise<InterfacePrefs> {
	const remembered = themeOf(event.cookies.get(THEME_COOKIE));
	const fallback = { ...DEFAULT_PREFS, theme: remembered ?? DEFAULT_PREFS.theme };
	if (!event.locals.sessionToken && !event.locals.open) return fallback;
	const stored = await storedPrefs(event.locals.sessionToken);
	if (!stored) return fallback;
	if (stored.theme !== remembered) {
		event.cookies.set(THEME_COOKIE, stored.theme, {
			path: '/',
			httpOnly: false,
			sameSite: 'strict',
			secure: event.url.protocol === 'https:',
			maxAge: 60 * 60 * 24 * 365
		});
	}
	return stored;
}
