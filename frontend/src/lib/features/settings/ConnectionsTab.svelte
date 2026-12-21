<script lang="ts">
	/** The Settings page's Connections tab: one card per kind of outside service. Opening it
	 *  checks every stored connection again; Radarr's card also shows the library's counts and
	 *  the last sync, and starts a sync. fanart.tv and Mediux are poster sources beside TMDB:
	 *  each card holds the switch that lets runs ask it, saved when pressed. The Library
	 *  folders card sits under Radarr's. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, PosterSources, SystemInfo } from '#lib/api/types.ts';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { formatWhen } from '#lib/format.ts';
	import { markConnections } from '#lib/stores/connections.ts';
	import Button from '#lib/ui/Button.svelte';
	import { toast } from '#lib/stores/toast.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import ConnectionCard from './ConnectionCard.svelte';
	import LibraryFoldersCard from './LibraryFoldersCard.svelte';
	import MediuxCard from './MediuxCard.svelte';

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
	let sources = $state<PosterSources | null>(null);
	let sourcesSaving = $state(false);
	let mediuxChecking = $state(false);

	async function readSources() {
		const result = await call(api.GET('/api/settings/poster-sources'));
		if (result.ok) sources = result.data;
	}

	/** Turn a poster source on or off for the next runs; saved at once. */
	async function setSource(which: 'fanart' | 'mediux', on: boolean) {
		sourcesSaving = true;
		const body =
			which === 'fanart' ? { provider_fanart_enabled: on } : { provider_mediux_enabled: on };
		const result = await call(api.PUT('/api/settings', { body }));
		sourcesSaving = false;
		if (!result.ok) {
			error = result.message;
			await readSources();
			return;
		}
		await readSources();
		toast(`${which === 'fanart' ? 'fanart.tv' : 'Mediux'}: ${on ? 'On' : 'Off'} for new runs`);
	}

	async function checkMediux() {
		mediuxChecking = true;
		const result = await call(api.POST('/api/settings/poster-sources/mediux/check'));
		mediuxChecking = false;
		if (result.ok) sources = result.data;
		else error = result.message;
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
		void readSources();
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
								disabled={sourcesSaving}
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
				checking={mediuxChecking}
				saving={sourcesSaving}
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
