<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PosterTile from './PosterTile.svelte';

	/** One row of the posters the profile learns from, newest first (answers come first), as
	 *  many as fit at this width and never a second row. A poster opens the Posters popup on
	 *  it. `version` changes when they may have changed (an undo, a rebuild). */
	let {
		version,
		total = $bindable(0),
		onOpen
	}: { version: number; total?: number; onOpen: (exemplar: Exemplar) => void } = $props();

	const FETCH = 30;
	const TILE = 96;
	const GAP = 16;

	let items = $state<Exemplar[] | null>(null);
	let error = $state<string | null>(null);
	let width = $state(0);

	const fits = $derived(width > 0 ? Math.max(1, Math.floor((width + GAP) / (TILE + GAP))) : 8);
	const shown = $derived(items?.slice(0, fits) ?? []);

	async function load(_version: number) {
		error = null;
		const result = await call(
			api.GET('/api/taste/exemplars', { params: { query: { page_size: FETCH } } })
		);
		if (_version !== version) return;
		if (!result.ok) {
			error = result.message;
			return;
		}
		items = result.data.items;
		total = result.data.total;
	}

	$effect(() => {
		void load(version);
	});
</script>

<div bind:clientWidth={width}>
	{#if error}
		<Notice tone="bad" message="The posters could not be loaded. {error}">
			{#snippet action()}<Button onclick={() => load(version)}>Try again</Button>{/snippet}
		</Notice>
	{:else if items === null}
		<Notice tone="loading" message="Loading the posters…" />
	{:else if items.length === 0}
		<Notice message="No posters yet." />
	{:else}
		<ul class="row" style:--fits={fits} data-testid="poster-row">
			{#each shown as exemplar (exemplar.id)}
				<li><PosterTile {exemplar} onclick={() => onOpen(exemplar)} /></li>
			{/each}
		</ul>
	{/if}
</div>

<style>
	.row {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(var(--fits), minmax(0, 1fr));
		gap: 16px;
	}
	li {
		min-width: 0;
	}
</style>
