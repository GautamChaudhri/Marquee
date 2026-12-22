/** The session cookie's name and lifetime, and where sign-in may go next.
 *
 *  The cookie holds a session token the API handed out at sign-in (`#lib/server/auth.ts`);
 *  the API keeps only its SHA-256, and a session ends when it expires, when it signs out, or
 *  when the API key is regenerated elsewhere. */

/** The session cookie's name at `url`'s address. A browser shares its cookies between the
 *  ports of one host, so the port, when the address has one, is part of the name: two
 *  installations on one host keep a session each. */
export function sessionCookie(url: Pick<URL, 'port'>): string {
	return url.port ? `marquee_session_${url.port}` : 'marquee_session';
}

export const SESSION_SECONDS = 30 * 24 * 60 * 60;

/** The cookie that keeps a session the API handed out (at sign-in, or when setup made the
 *  account): HttpOnly, same-site only, Secure when the site is served over https, and gone
 *  when the session expires. */
export function keepSession(
	cookies: { set: (name: string, value: string, options: CookieOptions) => void },
	url: URL,
	session: { token: string; expiresAt: Date },
	now: number = Date.now()
): void {
	const remaining = Math.floor((session.expiresAt.getTime() - now) / 1000);
	cookies.set(sessionCookie(url), session.token, {
		path: '/',
		httpOnly: true,
		sameSite: 'strict',
		secure: url.protocol === 'https:',
		maxAge: Math.max(1, Math.min(SESSION_SECONDS, remaining))
	});
}

interface CookieOptions {
	path: string;
	httpOnly: boolean;
	sameSite: 'strict';
	secure: boolean;
	maxAge: number;
}

const NEXT_BASE = 'http://marquee.invalid';
/** Whether `text` holds a C0 or C1 control character or a backslash. A browser drops a tab
 *  or a line break from an address and reads a backslash as a slash, so `/<tab>/elsewhere`
 *  would become `//elsewhere`, another site; a line break in a header is a server error. */
function hasUnsafeCharacter(text: string): boolean {
	for (const char of text) {
		const code = char.codePointAt(0)!;
		if (code <= 0x1f || (code >= 0x7f && code <= 0x9f) || char === '\\') return true;
	}
	return false;
}

/** Where to go after signing in: a path on this site, never another site.
 *
 *  `next` is resolved against a fixed base and accepted only when the result keeps that
 *  base's origin and its path cannot be read as another host (`//...`, which `/.//x`
 *  becomes once its dot segment is removed), and is not sign-in or setup. The answer is the
 *  resolved path, query, and fragment, never `next` as given. */
export function safeNext(next: string | null): string {
	if (!next || !next.startsWith('/') || hasUnsafeCharacter(next)) return '/';
	let url: URL;
	try {
		url = new URL(next, NEXT_BASE);
	} catch {
		return '/';
	}
	if (url.origin !== NEXT_BASE || url.pathname.startsWith('//')) return '/';
	// Never back to sign-in, and never to setup, which is finished by then.
	if (url.pathname.startsWith('/signin') || url.pathname.startsWith('/setup')) return '/';
	return `${url.pathname}${url.search}${url.hash}`;
}
