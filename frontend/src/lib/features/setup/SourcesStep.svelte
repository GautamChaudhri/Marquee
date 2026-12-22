<script lang="ts">
	/** Step 3: TMDB, which every run needs, then fanart.tv and Mediux under "Optional
	 *  sources". The cards are the Connections tab's own and save themselves; each optional
	 *  source's switch is saved when pressed. */
	import { onMount } from 'svelte';
	import ConnectionCard from '#lib/features/settings/ConnectionCard.svelte';
	import MediuxCard from '#lib/features/settings/MediuxCard.svelte';
	import { PosterSourceSwitches } from '#lib/features/settings/posterSources.svelte.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import { SetupConnections } from './connections.svelte.ts';
	import StepFooter from './StepFooter.svelte';
	import { missingLine, unmet, type Requirement } from './steps.ts';

	let {
		missing,
		dirty = $bindable(false),
		onChanged,
		onBack,
		onNext
	}: {
		missing: readonly Requirement[];
		dirty?: boolean;
		onChanged: () => void;
		onBack: () => void;
		onNext: () => void;
	} = $props();

	const connections = new SetupConnections();
	const switches = new PosterSourceSwitches();
	const tmdb = $derived(connections.byKind('tmdb'));
	const fanart = $derived(connections.byKind('fanart'));
	let tmdbDirty = $state(false);
	let fanartDirty = $state(false);
	let refused = $state<string | null>(null);
	const needs = $derived(unmet('sources', missing));

	$effect(() => {
		dirty = tmdbDirty || fanartDirty;
	});

	async function setSource(which: 'fanart' | 'mediux', on: boolean) {
		refused = await switches.set(which, on);
	}

	async function checkMediux() {
		refused = await switches.checkMediux();
	}

	onMount(() => {
		void connections.load(['tmdb', 'fanart']);
		void switches.read();
	});
</script>

{#if connections.error && !connections.items}
	<Notice tone="bad" message="Failed to load: {connections.error}" />
{:else if !tmdb}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if connections.error || refused}
		<Notice tone="bad" message={connections.error ?? refused ?? ''} />
	{/if}
	<ConnectionCard
		connection={tmdb}
		checking={connections.isChecking(tmdb)}
		bind:dirty={tmdbDirty}
		onSaved={(entry) => {
			connections.saved(entry);
			onChanged();
		}}
		onCheck={() => connections.check(tmdb)}
	/>

	<h2 class="group">Optional sources</h2>
	{#if fanart}
		<ConnectionCard
			connection={fanart}
			checking={connections.isChecking(fanart)}
			bind:dirty={fanartDirty}
			onSaved={(entry) => connections.saved(entry)}
			onCheck={() => connections.check(fanart)}
		>
			{#snippet facts()}
				{#if switches.sources}
					<dt>Used in runs</dt>
					<dd>
						<Switch
							checked={switches.sources.fanart_enabled}
							label={switches.sources.fanart_enabled ? 'On' : 'Off'}
							disabled={switches.saving}
							onchange={(on) => setSource('fanart', on)}
							testid="fanart-switch"
						/>
					</dd>
				{/if}
			{/snippet}
		</ConnectionCard>
	{/if}
	{#if switches.sources}
		<MediuxCard
			sources={switches.sources}
			checking={switches.mediuxChecking}
			saving={switches.saving}
			onCheck={checkMediux}
			onSwitch={(on) => setSource('mediux', on)}
		/>
	{/if}
{/if}

<StepFooter
	label="Continue"
	{onBack}
	{onNext}
	disabled={needs.length > 0}
	note={missingLine(needs)}
/>

<style>
	.group {
		margin: 10px 0 -4px;
		font-size: 13px;
		font-weight: 600;
		color: var(--muted);
	}
</style>
