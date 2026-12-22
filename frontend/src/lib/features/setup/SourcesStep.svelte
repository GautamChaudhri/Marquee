<script lang="ts">
	/** Step 3: TMDB, which every run needs, then fanart.tv and Mediux under "Optional
	 *  sources". The cards are the Connections tab's own and save themselves; each optional
	 *  source's switch is saved when pressed. fanart.tv has one once its key is stored. */
	import { onMount } from 'svelte';
	import ConnectionCard from '#lib/features/settings/ConnectionCard.svelte';
	import MediuxCard from '#lib/features/settings/MediuxCard.svelte';
	import { PosterSourceSwitches } from '#lib/features/settings/posterSources.svelte.ts';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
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

	function load() {
		void connections.load(['tmdb', 'fanart']);
		void switches.read();
	}

	onMount(load);
</script>

{#if connections.error && !connections.items}
	<Notice tone="bad" message="Failed to load: {connections.error}" onRetry={load} />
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
		quietSave={needs.length === 0}
	/>

	<GroupHeading title="Optional sources" />
	{#if fanart}
		<ConnectionCard
			connection={fanart}
			heading="h3"
			checking={connections.isChecking(fanart)}
			bind:dirty={fanartDirty}
			onSaved={(entry) => connections.saved(entry)}
			onCheck={() => connections.check(fanart)}
			quietSave
		>
			{#snippet always()}
				{#if fanart.id === null}
					<Row label="Used in runs" compact><span data-testid="fanart-unused">—</span></Row>
				{:else if switches.sources}
					{@const on = switches.sources.fanart_enabled}
					<Row label="Used in runs" compact>
						{#snippet end()}
							<Switch
								checked={on}
								label={on ? 'On' : 'Off'}
								disabled={switches.saving}
								onchange={(next) => setSource('fanart', next)}
								testid="fanart-switch"
							/>
						{/snippet}
					</Row>
				{/if}
			{/snippet}
		</ConnectionCard>
	{/if}
	{#if switches.sources}
		<MediuxCard
			sources={switches.sources}
			heading="h3"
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
