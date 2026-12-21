<script lang="ts">
	/** The Settings page's Connections tab: one card per kind of outside service. Opening it
	 *  checks every stored connection again; Radarr's card also shows the library's counts and
	 *  the last sync, and starts a sync. fanart.tv and Mediux are poster sources beside TMDB:
	 *  each card holds the switch that lets runs ask it, saved when pressed. The Library
	 *  folders card sits under Radarr's. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, SystemInfo } from '#lib/api/types.ts';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { formatWhen } from '#lib/format.ts';
	import { markConnections } from '#lib/stores/connections.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import ConnectionCard from './ConnectionCard.svelte';
	import LibraryFoldersCard from './LibraryFoldersCard.svelte';
	import MediuxCard from './MediuxCard.svelte';
	import { PosterSourceSwitches } from './posterSources.svelte.ts';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let items = $state<Connection[] | null>(null);
	let system = $state<SystemInfo | null>(null);
	let error = $state<string | null>(null);
	let checking = $state<Set<number>>(new Set());
	let dirtyByKind = $state<Record<string, boolean>>({
		radarr: false,
		tmdb: false,
		fanart: false,
		folders: false
	});
	const switches = new PosterSourceSwitches();
	const sources = $derived(switches.sources);

	async function setSource(which: 'fanart' | 'mediux', on: boolean) {
		const refused = await switches.set(which, on);
		if (refused) error = refused;
	}

	async function checkMediux() {
		const refused = await switches.checkMediux();
		if (refused) error = refused;
	}

	$effect(() => {
		dirty = Object.values(dirtyByKind).some(Boolean);
	});

	const sync = new SyncNow();

	// Bumped by every save, so a check that started before it cannot put the old values back.
	const saves: Record<string, number> = {};

	function saved(entry: Connection) {
		saves[entry.kind] = (saves[entry.kind] ?? 0) + 1;
		replace(entry);
	}

	function replace(entry: Connection) {
		if (!items) return;
		items = items.map((item) => (item.kind === entry.kind ? entry : item));
		markConnections(items);
	}

	async function check(entry: Connection) {
		if (entry.id === null) return;
		const id = entry.id;
		const before = saves[entry.kind] ?? 0;
		checking = new Set([...checking, id]);
		const result = await call(
			api.POST('/api/connections/{connection_id}/check', {
				params: { path: { connection_id: id } }
			})
		);
		checking = new Set([...checking].filter((other) => other !== id));
		if ((saves[entry.kind] ?? 0) !== before) return;
		if (result.ok) replace(result.data);
		else error = result.message;
	}

	async function readSystem() {
		const result = await call(api.GET('/api/system'));
		if (result.ok) system = result.data;
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/connections'));
		if (!result.ok) {
			error = result.message;
			return;
		}
		items = result.data.items;
		markConnections(items);
		void readSystem();
		void switches.read();
		await Promise.all(items.map(check));
	}

	async function reload() {
		const result = await call(api.GET('/api/connections'));
		if (result.ok) {
			items = result.data.items;
			markConnections(items);
		}
		await readSystem();
	}

	onMount(() => {
		void load();
	});
	onDestroy(() => sync.stop());
</script>

{#if error && !items}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !items}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if error}<div class="error"><Notice tone="bad" message={error} /></div>{/if}
	<div class="cards">
		{#each items as item (item.kind)}
			<ConnectionCard
				connection={item}
				checking={item.id !== null && checking.has(item.id)}
				bind:dirty={dirtyByKind[item.kind]}
				onSaved={saved}
				onCheck={() => check(item)}
			>
				{#snippet facts()}
					{#if item.kind === 'radarr'}
						<dt>Movies</dt>
						<dd data-testid="radarr-movies">
							{#if system}
								{system.library.movies} ({system.library.movies_with_file} with a file)
							{:else}
								…
							{/if}
						</dd>
						<dt>Last sync</dt>
						<dd data-testid="radarr-last-sync">
							{#if sync.job}
								{formatWhen(sync.job.finished_at ?? sync.job.started_at ?? sync.job.created_at)}
							{:else if system?.last_sync}
								{formatWhen(system.last_sync.finished_at ?? system.last_sync.created_at)}
							{:else if system}
								Never
							{:else}
								…
							{/if}
						</dd>
					{:else if item.kind === 'fanart' && sources}
						<dt>Used in runs</dt>
						<dd>
							<Switch
								checked={sources.fanart_enabled}
								label={sources.fanart_enabled ? 'On' : 'Off'}
								disabled={switches.saving}
								onchange={(on) => setSource('fanart', on)}
								testid="fanart-switch"
							/>
						</dd>
					{/if}
				{/snippet}
				{#snippet actions()}
					{#if item.kind === 'radarr'}
						<Button
							variant="primary"
							busy={sync.syncing}
							disabled={item.status !== 'connected'}
							onclick={() => sync.start(() => void reload())}
							data-testid="radarr-sync">Sync now</Button
						>
					{/if}
				{/snippet}
			</ConnectionCard>
			{#if item.kind === 'radarr'}
				<LibraryFoldersCard bind:dirty={dirtyByKind.folders} />
			{/if}
		{/each}
		{#if sources}
			<MediuxCard
				{sources}
				checking={switches.mediuxChecking}
				saving={switches.saving}
				onCheck={checkMediux}
				onSwitch={(on) => setSource('mediux', on)}
			/>
		{/if}
	</div>
{/if}

<style>
	/* Two side by side when each has room for its edit form (Radarr and TMDB, then the two
	   poster sources), else one above the other. The Library folders card follows Radarr's
	   and spans the row; dense placement lets TMDB's card fill the place beside Radarr's. */
	.cards {
		display: grid;
		grid-auto-flow: row dense;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, max(460px, calc(50% - 7px))), 1fr));
		align-items: start;
		gap: 14px;
	}
	.error {
		margin-bottom: 14px;
	}
</style>
