<script lang="ts">
	/** The Engine tab's Processor row: where runs and the other GPU jobs compute. The choices
	 *  are those the worker found usable when it started; a change saves at once and applies
	 *  from the next job, without a restart. Not part of the tab's Save or Reset. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { ProcessorInfo, ProcessorValue } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import { processorNotes, processorOptions } from './processor.ts';

	let info = $state<ProcessorInfo | null>(null);
	let value = $state<ProcessorValue>('auto');
	let failed = $state<string | null>(null);

	const options = $derived(info ? processorOptions(info) : []);
	const notes = $derived(info ? processorNotes(info) : []);

	function apply(next: ProcessorInfo) {
		info = next;
		value = next.value;
	}

	async function load() {
		failed = null;
		const result = await call(api.GET('/api/settings/processor'));
		if (result.ok) apply(result.data);
		else failed = result.message;
	}

	async function choose(next: ProcessorValue) {
		const result = await call(api.PUT('/api/settings/processor', { body: { processor: next } }));
		if (!result.ok) {
			if (info) value = info.value;
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		apply(result.data);
		toast('Saved', 'good');
	}

	onMount(() => void load());
</script>

{#snippet lines()}
	{#each notes as note (note.text)}
		<span class="line" class:bad={note.bad}>{note.text}</span>
	{/each}
{/snippet}

<Card labelledby="hardware" testid="processor-card">
	<CardHead title="Hardware" id="hardware" />
	{#if failed}
		<Notice plain tone="bad" message="Failed to load: {failed}" onRetry={load} />
	{:else if !info}
		<Notice plain tone="loading" message="Loading…" />
	{:else}
		<Row
			label="Processor"
			labelId="processor-label"
			note={notes.length > 0 ? lines : null}
			noteTestid="processor-notes"
		>
			<Segmented
				name="processor"
				labelledby="processor-label"
				{options}
				bind:value
				onchange={choose}
				testid="processor"
				stack
			/>
		</Row>
	{/if}
</Card>

<style>
	.line {
		display: block;
	}
	.bad {
		color: var(--bad);
	}
</style>
