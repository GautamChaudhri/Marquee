<script lang="ts">
	/** Step 2: Radarr, then where its root folders are on this machine. The cards are the
	 *  Connections tab's own and save themselves; the folders card shows once Radarr answers,
	 *  since it lists Radarr's root folders. */
	import { onMount } from 'svelte';
	import ConnectionCard from '#lib/features/settings/ConnectionCard.svelte';
	import LibraryFoldersCard from '#lib/features/settings/LibraryFoldersCard.svelte';
	import Notice from '#lib/ui/Notice.svelte';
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
		/** Something was saved: read again what setup needs. */
		onChanged: () => void;
		onBack: () => void;
		onNext: () => void;
	} = $props();

	const connections = new SetupConnections();
	const radarr = $derived(connections.byKind('radarr'));
	let radarrDirty = $state(false);
	let foldersDirty = $state(false);
	const needs = $derived(unmet('library', missing));

	$effect(() => {
		dirty = radarrDirty || foldersDirty;
	});

	const load = () => void connections.load(['radarr']);

	onMount(load);
</script>

{#if connections.error && !connections.items}
	<Notice tone="bad" message="Failed to load: {connections.error}" onRetry={load} />
{:else if !radarr}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if connections.error}<Notice tone="bad" message={connections.error} />{/if}
	<ConnectionCard
		connection={radarr}
		checking={connections.isChecking(radarr)}
		bind:dirty={radarrDirty}
		onSaved={(entry) => {
			connections.saved(entry);
			onChanged();
		}}
		onCheck={() => connections.check(radarr)}
		quietSave={needs.length === 0}
	/>
	{#if radarr.id !== null && radarr.status === 'connected'}
		<LibraryFoldersCard
			bind:dirty={foldersDirty}
			onSaved={onChanged}
			quietSave={needs.length === 0}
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
