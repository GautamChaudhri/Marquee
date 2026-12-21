/** The connections a setup step shows, read once and each stored one checked again, as the
 *  Connections tab does. A card saves itself; the step hears of it here. */
import { SvelteSet } from 'svelte/reactivity';
import { api, call } from '#lib/api/client.ts';
import type { Connection } from '#lib/api/types.ts';
import { refreshConnections } from '#lib/stores/connections.ts';

export class SetupConnections {
	items = $state<Connection[] | null>(null);
	error = $state<string | null>(null);
	readonly checking = new SvelteSet<number>();
	// Bumped by every save, so a check that started before it cannot put the old values back.
	#saves: Record<string, number> = {};

	byKind(kind: Connection['kind']): Connection | null {
		return this.items?.find((item) => item.kind === kind) ?? null;
	}

	isChecking(entry: Connection): boolean {
		return entry.id !== null && this.checking.has(entry.id);
	}

	/** Read the connections, then check again the stored ones of `kinds`. */
	async load(kinds: readonly Connection['kind'][]): Promise<void> {
		this.error = null;
		const result = await call(api.GET('/api/connections'));
		if (!result.ok) {
			this.error = result.message;
			return;
		}
		this.items = result.data.items;
		await Promise.all(
			this.items.filter((item) => kinds.includes(item.kind)).map((item) => this.check(item))
		);
	}

	/** A card saved: show what the server stored, and let the menu's mark follow (the shell
	 *  does not read connections while the setup page is up). */
	saved(entry: Connection): void {
		this.#saves[entry.kind] = (this.#saves[entry.kind] ?? 0) + 1;
		this.#replace(entry);
		void refreshConnections();
	}

	async check(entry: Connection): Promise<void> {
		if (entry.id === null) return;
		const id = entry.id;
		const before = this.#saves[entry.kind] ?? 0;
		this.checking.add(id);
		const result = await call(
			api.POST('/api/connections/{connection_id}/check', {
				params: { path: { connection_id: id } }
			})
		);
		this.checking.delete(id);
		if ((this.#saves[entry.kind] ?? 0) !== before) return;
		if (result.ok) this.#replace(result.data);
		else this.error = result.message;
	}

	#replace(entry: Connection): void {
		if (!this.items) return;
		this.items = this.items.map((item) => (item.kind === entry.kind ? entry : item));
	}
}
