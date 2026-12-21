/** The switches that let runs ask fanart.tv and Mediux, and Mediux's check: the Connections
 *  tab and the setup page's Poster sources step share them. A switch is saved when pressed. */
import { api, call } from '#lib/api/client.ts';
import type { PosterSources } from '#lib/api/types.ts';
import { toast } from '#lib/stores/toast.ts';

export class PosterSourceSwitches {
	sources = $state<PosterSources | null>(null);
	saving = $state(false);
	mediuxChecking = $state(false);

	async read(): Promise<void> {
		const result = await call(api.GET('/api/settings/poster-sources'));
		if (result.ok) this.sources = result.data;
	}

	/** Turn a source on or off for the next runs; the refusal's message, or null. */
	async set(which: 'fanart' | 'mediux', on: boolean): Promise<string | null> {
		this.saving = true;
		const body =
			which === 'fanart' ? { provider_fanart_enabled: on } : { provider_mediux_enabled: on };
		const result = await call(api.PUT('/api/settings', { body }));
		this.saving = false;
		await this.read();
		if (!result.ok) return result.message;
		toast(`${which === 'fanart' ? 'fanart.tv' : 'Mediux'}: ${on ? 'On' : 'Off'} for new runs`);
		return null;
	}

	/** Check Mediux's service now; the refusal's message, or null. */
	async checkMediux(): Promise<string | null> {
		this.mediuxChecking = true;
		const result = await call(api.POST('/api/settings/poster-sources/mediux/check'));
		this.mediuxChecking = false;
		if (!result.ok) return result.message;
		this.sources = result.data;
		return null;
	}
}
