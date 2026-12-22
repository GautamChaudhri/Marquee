import { redirect } from '@sveltejs/kit';
import { endSession } from '#lib/server/auth.ts';
import { sessionCookie } from '#lib/server/session.ts';
import type { RequestHandler } from './$types';

/** Sign the session out at the API, forget the cookie, and go to sign-in. The same-origin
 *  check is in the hooks. */
export const POST: RequestHandler = async ({ cookies, url }) => {
	const token = cookies.get(sessionCookie(url));
	if (token) await endSession(token);
	cookies.delete(sessionCookie(url), {
		path: '/',
		httpOnly: true,
		sameSite: 'strict',
		secure: url.protocol === 'https:'
	});
	redirect(303, '/signin');
};
