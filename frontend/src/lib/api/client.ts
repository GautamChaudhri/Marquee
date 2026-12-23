/** The typed API client: openapi-fetch over the types generated from `frontend/openapi.json`,
 *  calling this site's own `/api`, which the web server forwards with the key.
 *
 *  `call()` turns every answer into an `ApiResult`, so a page handles success and failure in
 *  one shape and never sees a thrown network error or a raw error body. A 401 sends the
 *  browser back to sign-in; this is the one place that does. */
import createClient, { type Client, type Middleware } from 'openapi-fetch';
import { messageFor } from './errors';
import type { paths } from './generated/schema';
import { stillHere } from '#lib/stillHere.ts';

/** The refusal's `code` when a run is asked for and no taste profile exists. */
export const NO_TASTE_PROFILE = 'no_taste_profile';

type RefusalListener = (code: string) => void;
let refused: RefusalListener = () => {};

/** Say what to do, beside the message, when the API refuses with a `code`. */
export function onRefusal(listener: RefusalListener): void {
	refused = listener;
}

function codeOf(error: unknown): string | undefined {
	const code = error && typeof error === 'object' ? (error as { code?: unknown }).code : undefined;
	return typeof code === 'string' ? code : undefined;
}

export type ApiResult<T> =
	| { ok: true; status: number; data: T }
	| { ok: false; status: number; message: string; code?: string };

/** Where a 401 sends the browser: sign-in, then back to the page it was on. */
export function signInUrl(location: { pathname: string; search: string }): string {
	const here = `${location.pathname}${location.search}`;
	return here === '/' ? '/signin' : `/signin?next=${encodeURIComponent(here)}`;
}

/** A 401 that refuses what was typed, not the session: a wrong current password when the
 *  password is changed. The page says so; the browser stays where it is. */
const WRONG_CURRENT_PASSWORD = 'Current password: Invalid';

async function refusesTypedPassword(
	request: Request | undefined,
	response: Response
): Promise<boolean> {
	if (
		!request ||
		request.method !== 'PUT' ||
		!new URL(request.url).pathname.endsWith('/api/account/password')
	) {
		return false;
	}
	try {
		const body = (await response.clone().json()) as { detail?: unknown };
		return body.detail === WRONG_CURRENT_PASSWORD;
	} catch {
		return false;
	}
}

export function signInOnUnauthorized(go: (url: string) => void): Middleware {
	return {
		async onResponse({ request, response }) {
			if (response.status === 401 && typeof window !== 'undefined') {
				if (!(await refusesTypedPassword(request, response))) go(signInUrl(window.location));
			}
			return undefined;
		}
	};
}

export function createApi(options: { baseUrl?: string; fetch?: typeof fetch } = {}): Client<paths> {
	const client = createClient<paths>({ baseUrl: options.baseUrl ?? '', fetch: options.fetch });
	client.use(signInOnUnauthorized((url) => window.location.assign(url)));
	return client;
}

export const api = createApi();

/** Await an openapi-fetch call and fold it into an `ApiResult`. A refusal the whole app acts on
 *  is left at that when the page that asked is no longer open. */
export async function call<T>(
	request: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<ApiResult<T>> {
	const here = stillHere();
	try {
		const { data, error, response } = await request;
		if (response.ok && data !== undefined) return { ok: true, status: response.status, data };
		const message = messageFor(response.status, error);
		const code = codeOf(error);
		if (code === undefined) return { ok: false, status: response.status, message };
		if (here()) refused(code);
		return { ok: false, status: response.status, message, code };
	} catch (err) {
		return { ok: false, status: 0, message: messageFor(0, err) };
	}
}
