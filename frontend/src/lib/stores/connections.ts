/** Whether the side menu marks Settings: a stored connection failed its last check. Read when
 *  the shell loads, after a sync job ends, and after any save, test of a stored row, or check. */
import { writable } from 'svelte/store';
import { api, call } from '#lib/api/client.ts';
import type { Connection } from '#lib/api/types.ts';
import { needsAttention } from '#lib/features/settings/settings.ts';

export const connectionsAttention = writable(false);

/** Read the connections and set the mark; the list, or null when it could not be read. */
export async function refreshConnections(): Promise<Connection[] | null> {
	const result = await call(api.GET('/api/connections'));
	if (!result.ok) return null;
	connectionsAttention.set(needsAttention(result.data.items));
	return result.data.items;
}

/** Set the mark from a list the page already holds. */
export function markConnections(items: Pick<Connection, 'id' | 'status'>[]): void {
	connectionsAttention.set(needsAttention(items));
}
