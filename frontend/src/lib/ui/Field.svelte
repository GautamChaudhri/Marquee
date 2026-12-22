<script lang="ts">
	import type { Snippet } from 'svelte';
	import { provideField } from './field-context.svelte.ts';

	/** A label over its control, with an optional note and error beneath. A TextField or a
	 *  Select inside takes its id, its description, and its invalid look from here; any other
	 *  control gets them as the snippet's argument. The label belongs to the first control; a
	 *  second one needs a name of its own (`aria-label`). `large` is the sign-in and account forms'
	 *  label. */
	let {
		label,
		for: target,
		note = null,
		noteTestid,
		error = null,
		errorTestid,
		large = false,
		testid,
		children
	}: {
		label: string;
		/** The control's id, when it needs one of its own; made up otherwise. */
		for?: string;
		/** Words, or a snippet for a note with more in it than words. */
		note?: string | Snippet | null;
		noteTestid?: string;
		error?: string | null;
		errorTestid?: string;
		large?: boolean;
		testid?: string;
		children: Snippet<[{ id: string; describedby: string | undefined; invalid: boolean }]>;
	} = $props();

	const uid = $props.id();
	const id = $derived(target ?? `${uid}-control`);
	const describedby = $derived(
		[note ? `${id}-note` : null, error ? `${id}-error` : null].filter(Boolean).join(' ') ||
			undefined
	);

	const field = provideField({
		get id() {
			return id;
		},
		get labelId() {
			return `${id}-label`;
		},
		get describedby() {
			return describedby;
		},
		get invalid() {
			return !!error;
		}
	});
</script>

<div class="field" class:large data-testid={testid}>
	<label for={field.target ?? id} id="{id}-label">{label}</label>
	{@render children({ id, describedby, invalid: !!error })}
	{#if note}
		<p class="note" id="{id}-note" data-testid={noteTestid}>
			{#if typeof note === 'function'}{@render note()}{:else}{note}{/if}
		</p>
	{/if}
	{#if error}
		<p class="error" id="{id}-error" role="alert" data-testid={errorTestid}>{error}</p>
	{/if}
</div>

<style>
	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		min-width: 0;
	}
	label {
		color: var(--muted);
		font-size: var(--fs-label);
	}
	.large label {
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
		font-size: var(--fs-note);
	}
	.note {
		color: var(--faint);
	}
	.error {
		color: var(--bad);
	}
</style>
