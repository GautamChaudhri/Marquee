import { redirect } from '@sveltejs/kit';
import { endSession } from '#lib/server/auth.ts';
import { SESSION_COOKIE } from '#lib/server/session.ts';
import type { RequestHandler } from './$types';

/** Sign the session out at the API, forget the cookie, and go to sign-in. The same-origin
 *  check is in the hooks. */
export const POST: RequestHandler = async ({ cookies, url }) => {
	const token = cookies.get(SESSION_COOKIE);
	if (token) await endSession(token);
	cookies.delete(SESSION_COOKIE, {
		path: '/',
		httpOnly: true,
		sameSite: 'strict',
		secure: url.protocol === 'https:'
	});
	redirect(303, '/signin');
};
