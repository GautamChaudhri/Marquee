import { fail, redirect } from '@sveltejs/kit';
import { createSession } from '#lib/server/auth.ts';
import { signInFailures } from '#lib/server/rate-limit.ts';
import { keepSession, safeNext } from '#lib/server/session.ts';
import type { Actions } from './$types';

// Who may see this page is decided in hooks.server.ts: it goes to setup while no account
// exists, and to where it was going once the browser is signed in.

const WRONG = 'Invalid username or password.';

export const actions: Actions = {
	default: async ({ request, cookies, url, locals, getClientAddress }) => {
		// Per visitor first: behind this server every visitor reaches the API from one
		// address, so the API's own limit cannot tell them apart.
		const client = getClientAddress();
		const waitMs = signInFailures.retryAfterMs(client, Date.now());
		if (waitMs > 0) {
			const seconds = Math.ceil(waitMs / 1000);
			return fail(429, { message: `Too many attempts. Try again in ${seconds} s.`, username: '' });
		}
		const form = await request.formData();
		const username = form.get('username');
		const password = form.get('password');
		const name = typeof username === 'string' ? username.trim() : '';
		if (!name || typeof password !== 'string' || !password) {
			signInFailures.fail(client, Date.now());
			return fail(401, { message: WRONG, username: name });
		}
		const answer = await createSession(name, password);
		if (!answer.ok) {
			if (answer.reason === 'invalid') {
				signInFailures.fail(client, Date.now());
				return fail(401, { message: WRONG, username: name });
			}
			if (answer.reason === 'no-account') redirect(303, '/setup');
			if (answer.reason === 'limited') {
				return fail(429, {
					message: `Too many attempts. Try again in ${answer.retryAfterS} s.`,
					username: name
				});
			}
			return fail(503, {
				message: 'API unreachable. Try again once it is running.',
				username: name
			});
		}
		keepSession(cookies, url, answer);
		// The browser follows this answer without asking the server again (the app renders
		// in the browser), so setup not yet finished is decided here, as the hook would.
		if (locals.setup && !locals.setup.setupComplete) redirect(303, '/setup');
		redirect(303, safeNext(url.searchParams.get('next')));
	}
};
