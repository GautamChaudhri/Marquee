import { fail, redirect } from '@sveltejs/kit';
import { checkSession, createSession } from '#lib/server/auth.ts';
import { signInFailures } from '#lib/server/rate-limit.ts';
import { SESSION_COOKIE, SESSION_SECONDS, safeNext } from '#lib/server/session.ts';
import type { Actions, PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ cookies, url }) => {
	// Signed in already, or no sign-in is needed (developer mode).
	const state = await checkSession(cookies.get(SESSION_COOKIE));
	if (state === 'valid' || state === 'open') {
		redirect(303, safeNext(url.searchParams.get('next')));
	}
	return {};
};

export const actions: Actions = {
	default: async ({ request, cookies, url, getClientAddress }) => {
		// Per visitor first: behind this server every visitor reaches the API from one
		// address, so the API's own limit cannot tell them apart.
		const client = getClientAddress();
		const waitMs = signInFailures.retryAfterMs(client, Date.now());
		if (waitMs > 0) {
			const seconds = Math.ceil(waitMs / 1000);
			return fail(429, { message: `Too many attempts. Try again in ${seconds} s.` });
		}
		const given = (await request.formData()).get('key');
		if (typeof given !== 'string' || !given.trim()) {
			signInFailures.fail(client, Date.now());
			return fail(401, { message: 'Invalid API key.' });
		}
		const answer = await createSession(given.trim());
		if (!answer.ok) {
			if (answer.reason === 'invalid') {
				signInFailures.fail(client, Date.now());
				return fail(401, { message: 'Invalid API key.' });
			}
			if (answer.reason === 'limited') {
				return fail(429, { message: `Too many attempts. Try again in ${answer.retryAfterS} s.` });
			}
			return fail(503, { message: 'API unreachable. Try again once it is running.' });
		}
		const remaining = Math.floor((answer.expiresAt.getTime() - Date.now()) / 1000);
		cookies.set(SESSION_COOKIE, answer.token, {
			path: '/',
			httpOnly: true,
			sameSite: 'strict',
			secure: url.protocol === 'https:',
			maxAge: Math.max(1, Math.min(SESSION_SECONDS, remaining))
		});
		redirect(303, safeNext(url.searchParams.get('next')));
	}
};
