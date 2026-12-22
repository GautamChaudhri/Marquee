/** Whether developer mode is on (the API needs no credential), for the banner and the
 *  General tab. Read when the shell first shows, and set by the switch. */
import { writable } from 'svelte/store';
import { api, call, type ApiResult } from '#lib/api/client.ts';
import type { AuthState } from '#lib/api/types.ts';

export const developerMode = writable(false);

/** Ask the API, and say why when it could not be read (a 401 has already sent the browser to
 *  sign-in). */
export async function readAccess(): Promise<ApiResult<AuthState>> {
	const result = await call(api.GET('/api/auth/state'));
	if (result.ok) developerMode.set(!result.data.required);
	return result;
}

/** The same; the answer, or null when it could not be read. */
export async function refreshAccess(): Promise<AuthState | null> {
	const result = await readAccess();
	return result.ok ? result.data : null;
}
