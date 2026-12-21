import { fail, redirect } from '@sveltejs/kit';
import { createAccount } from '#lib/server/auth.ts';
import { signInFailures } from '#lib/server/rate-limit.ts';
import { keepSession } from '#lib/server/session.ts';
import { passwordProblem, usernameProblem } from '#lib/features/settings/account.ts';
import type { Actions, PageServerLoad } from './$types';

// Who may see this page is decided in hooks.server.ts: anyone while no account exists, the
// signed-in owner until setup is finished, and nobody after.

export const load: PageServerLoad = async ({ locals }) => {
	const setup = locals.setup ?? { accountExists: false, setupComplete: false };
	// Set up before accounts existed: only the account page, and it needs proof of
	// ownership, which a session already is.
	const updatedInstall = !setup.accountExists && setup.setupComplete;
	return {
		accountExists: setup.accountExists,
		updatedInstall,
		keyNeeded: updatedInstall && !locals.sessionToken
	};
};

/** A refused attempt: the message, the username to type again, and whether the page must
 *  ask for the API key or say the account exists. */
function refused(
	status: number,
	message: string,
	username = '',
	more: { keyNeeded?: boolean; exists?: boolean } = {}
) {
	return fail(status, {
		message,
		username,
		keyNeeded: more.keyNeeded ?? false,
		exists: more.exists ?? false
	});
}

export const actions: Actions = {
	account: async ({ request, cookies, url, locals, getClientAddress }) => {
		// Per visitor first, as at sign-in: an installation that holds data takes the API key
		// here, and every visitor reaches the API from this server's one address.
		const client = getClientAddress();
		const waitMs = signInFailures.retryAfterMs(client, Date.now());
		if (waitMs > 0) {
			const seconds = Math.ceil(waitMs / 1000);
			return refused(429, `Too many attempts. Try again in ${seconds} s.`);
		}
		const form = await request.formData();
		const text = (name: string) => {
			const value = form.get(name);
			return typeof value === 'string' ? value : '';
		};
		const username = text('username').trim();
		const password = text('password');
		const problem =
			usernameProblem(username) ?? passwordProblem(password, text('confirm'), username);
		if (problem) return refused(422, problem, username);

		const setup = locals.setup ?? { accountExists: false, setupComplete: false };
		const typedKey = text('key').trim();
		let credential = locals.sessionToken ?? null;
		if (credential === null && setup.setupComplete) {
			if (!typedKey) return refused(401, 'API key: required.', username, { keyNeeded: true });
			credential = typedKey;
		}
		const made = await createAccount(username, password, credential);
		if (made.ok) {
			keepSession(cookies, url, made);
			redirect(303, setup.setupComplete ? '/' : '/setup?step=library');
		}
		switch (made.reason) {
			case 'refused':
				return refused(422, made.message, username);
			case 'exists':
				// The door has closed: someone made the account first.
				signInFailures.fail(client, Date.now());
				return refused(409, 'An account exists already.', username, { exists: true });
			case 'proof':
				signInFailures.fail(client, Date.now());
				return refused(401, typedKey ? 'Invalid API key.' : 'API key: required.', username, {
					keyNeeded: true
				});
			case 'limited':
				return refused(429, `Too many attempts. Try again in ${made.retryAfterS} s.`, username);
			default:
				return refused(503, 'API unreachable. Try again once it is running.', username);
		}
	}
};
