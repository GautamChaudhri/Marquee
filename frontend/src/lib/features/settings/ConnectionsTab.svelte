<script lang="ts">
	/** The Settings page's Connections tab: one card per kind of outside service. Opening it
	 *  checks every stored connection again; Radarr's card also shows the library's counts and
	 *  the last sync, and starts a sync. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, SystemInfo } from '#lib/api/types.ts';
	import StateBadge from '#lib/features/jobs/StateBadge.svelte';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { formatWhen } from '#lib/format.ts';
	import { markConnections } from '#lib/stores/connections.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ConnectionCard from './ConnectionCard.svelte';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let items = $state<Connection[] | null>(null);
	let system = $state<SystemInfo | null>(null);
	let error = $state<string | null>(null);
	let checking = $state<Set<number>>(new Set());
	let dirtyByKind = $state<Record<string, boolean>>({ radarr: false, tmdb: false });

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
	<Notice tone="bad" message="The connections could not be loaded. {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !items}
	<Notice tone="loading" message="Loading the connections…" />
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
								<a href="/activity?job={sync.job.id}">Job {sync.job.id}</a>
								<StateBadge state={sync.job.state} />
							{:else if system?.last_sync}
								<a href="/activity?job={system.last_sync.job_id}">Job {system.last_sync.job_id}</a>
								<StateBadge state={system.last_sync.state} />
								{formatWhen(system.last_sync.finished_at ?? system.last_sync.created_at)}
							{:else if system}
								Never
							{:else}
								…
							{/if}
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
		{/each}
	</div>
	<p class="later">Later: more Radarr instances, Sonarr.</p>
{/if}

<style>
	.cards {
		display: flex;
		flex-direction: column;
		gap: 14px;
		max-width: 920px;
	}
	.error {
		margin-bottom: 14px;
		max-width: 920px;
	}
	.later {
		margin: 16px 0 0;
		font-size: 12px;
		color: var(--faint);
	}
</style>
