/** "Sync now": queue a library sync and follow its job to the end. The Library page and the
 *  Settings page's Radarr card share it. */
import { api, call } from '#lib/api/client.ts';
import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
import { refreshConnections } from '#lib/stores/connections.ts';

export class SyncNow extends JobAction {
	constructor() {
		// A sync records Radarr's check; the menu's mark follows it.
		super(
			() => call(api.POST('/api/sync')),
			'Sync',
			() => void refreshConnections()
		);
	}

	get syncing(): boolean {
		return this.active;
	}
}
