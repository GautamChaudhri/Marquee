<script lang="ts">
	/** The Settings page's Connections tab, in three groups: Radarr, with the library's counts,
	 *  the last sync, and a sync to start; the poster and metadata sources, a line each, with
	 *  the switches that let runs ask fanart.tv and Mediux, saved when pressed; and the library
	 *  folders. Opening the tab checks every stored connection again. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, SystemInfo } from '#lib/api/types.ts';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { formatWhen } from '#lib/format.ts';
	import { markConnections } from '#lib/stores/connections.ts';
	import Button from '#lib/ui/Button.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import ConnectionCard from './ConnectionCard.svelte';
	import LibraryFoldersCard from './LibraryFoldersCard.svelte';
	import { PosterSourceSwitches } from './posterSources.svelte.ts';
	import SourcesCard from './SourcesCard.svelte';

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
	const radarr = $derived(items?.find((item) => item.kind === 'radarr'));
	const sourceItems = $derived(items?.filter((item) => item.kind !== 'radarr') ?? []);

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
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !items}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="groups">
		{#if error}<Notice tone="bad" message={error} />{/if}
		{#if radarr}
			<GroupHeading title="Media apps" />
			<ConnectionCard
				connection={radarr}
				heading="h3"
				checking={radarr.id !== null && checking.has(radarr.id)}
				bind:dirty={dirtyByKind.radarr}
				onSaved={saved}
				onCheck={() => check(radarr)}
			>
				{#snippet rows()}
					<Row label="Movies">
						<span data-testid="radarr-movies">
							{#if system}
								{system.library.movies} · With a file: {system.library.movies_with_file}
							{:else}
								…
							{/if}
						</span>
					</Row>
					<Row label="Last sync">
						<span data-testid="radarr-last-sync">
							{#if sync.job}
								{formatWhen(sync.job.finished_at ?? sync.job.started_at ?? sync.job.created_at)}
							{:else if system?.last_sync}
								{formatWhen(system.last_sync.finished_at ?? system.last_sync.created_at)}
							{:else if system}
								Never
							{:else}
								…
							{/if}
						</span>
						{#snippet end()}
							<Button
								busy={sync.syncing}
								disabled={radarr.status !== 'connected'}
								onclick={() => sync.start(() => void reload())}
								data-testid="radarr-sync">Sync now</Button
							>
						{/snippet}
					</Row>
					{#if sync.note}
						<Notice plain tone="bad" message={sync.note} testid="radarr-sync-note" />
					{/if}
				{/snippet}
			</ConnectionCard>
		{/if}
		<GroupHeading title="Poster and metadata sources" id="sources-title" />
		<SourcesCard
			labelledby="sources-title"
			items={sourceItems}
			sources={switches.sources}
			{checking}
			mediuxChecking={switches.mediuxChecking}
			saving={switches.saving}
			bind:dirty={dirtyByKind}
			onSaved={saved}
			onCheck={check}
			onCheckMediux={checkMediux}
			onSwitch={setSource}
		/>
		<GroupHeading title="Library setup" />
		<LibraryFoldersCard heading="h3" bind:dirty={dirtyByKind.folders} />
	</div>
{/if}

<style>
	.groups {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.groups > :global(.card + .group) {
		margin-top: var(--space-12);
	}
</style>
