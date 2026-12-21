<script lang="ts">
	/** The Engine tab's Processor row: where runs and the other GPU jobs compute. The choices
	 *  are those the worker found usable when it started; a change saves at once and applies
	 *  from the next job, without a restart. Not part of the tab's Save or Reset. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { ProcessorInfo, ProcessorValue } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Segmented from '#lib/ui/Segmented.svelte';
	import { processorNotes, processorOptions } from './processor.ts';
	import './settings-rows.css';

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

<section class="st-card" aria-labelledby="hardware" data-testid="processor-card">
	<div class="st-head"><h2 id="hardware">Hardware</h2></div>
	<div class="st-row">
		<span class="st-label" id="processor-label">Processor</span>
		<span class="notes" data-testid="processor-notes">
			{#if failed}
				<span class="st-note bad">Failed to load: {failed}</span>
			{/if}
			{#each notes as note (note.text)}
				<span class="st-note" class:bad={note.bad}>{note.text}</span>
			{/each}
		</span>
		<span class="st-end choice">
			{#if info}
				<Segmented
					name="processor"
					labelledby="processor-label"
					{options}
					bind:value
					onchange={choose}
					testid="processor"
				/>
			{/if}
		</span>
	</div>
</section>

<style>
	/* The GPU's name makes the choices too wide for a phone: below 640 px, where the row
	   stacks, they stack too, in the same outline. */
	@media (max-width: 640px) {
		.choice {
			align-self: stretch;
		}
		.choice :global(.seg) {
			flex-direction: column;
			width: 100%;
		}
		.choice :global(.seg label) {
			justify-content: flex-start;
		}
		.choice :global(.seg label + label) {
			border-left: 0;
			border-top: 1px solid var(--line2);
		}
	}
	.notes {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
		overflow-wrap: anywhere;
	}
</style>
