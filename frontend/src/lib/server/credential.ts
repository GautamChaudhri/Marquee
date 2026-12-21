/** A script's credential at this address: `/api/*` with `Authorization: Bearer <value>` or
 *  `X-Api-Key: <value>`, read the way the API reads them (Bearer first). The value is passed
 *  on to the API, which decides whether it is the key or a session; nothing here validates
 *  it beyond its shape, and nothing keeps it. */

/** The longest value passed on; the API refuses longer ones too. */
export const MAX_CREDENTIAL = 512;

/** `null`: the request presents neither header. `{ value: null }`: it presents one, but
 *  nothing in it can be a credential (empty, another scheme, too long, a control
 *  character); that is refused here, and never falls back to the cookie. */
export type HeaderCredential = { value: string | null } | null;

function usable(value: string): boolean {
	if (value.length === 0 || value.length > MAX_CREDENTIAL) return false;
	for (let i = 0; i < value.length; i++) {
		const code = value.charCodeAt(i);
		if (code < 0x20 || code === 0x7f) return false;
	}
	return true;
}

export function headerCredential(headers: Headers): HeaderCredential {
	const authorization = headers.get('authorization');
	const apiKey = headers.get('x-api-key');
	if (authorization === null && apiKey === null) return null;
	const bearer = /^bearer\s+(.*)$/i.exec(authorization?.trim() ?? '')?.[1]?.trim() ?? '';
	const value = bearer || (apiKey?.trim() ?? '');
	return { value: usable(value) ? value : null };
}
