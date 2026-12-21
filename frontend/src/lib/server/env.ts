/** The web server's own setting, read at runtime from its environment.
 *
 *  `$app/env/private`, with the variable declared in `src/env.ts` as private and not static.
 *  Nothing here may reach page data, a public variable, or a client bundle. */
import { MARQUEE_API_URL } from '$app/env/private';

export const DEFAULT_API_URL = 'http://127.0.0.1:8000';

/** Where the backend listens, without a trailing slash. */
export function apiUrl(): string {
	return (MARQUEE_API_URL?.trim() || DEFAULT_API_URL).replace(/\/+$/, '');
}
