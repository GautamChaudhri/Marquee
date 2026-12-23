<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A filter chip: a pill button that is on or off (`aria-pressed`), with an optional count
	 *  after its label, a space between them for a reader too ("Failed 3"). `small` is the size a
	 *  popup's filter row uses. A row of them sits in a `role="group"` with a label. */
	let {
		on = false,
		count = null,
		small = false,
		disabled = false,
		testid,
		onclick,
		children
	}: {
		on?: boolean;
		count?: number | null;
		small?: boolean;
		disabled?: boolean;
		testid?: string;
		onclick: () => void;
		children: Snippet;
	} = $props();
</script>

<button
	class="chip"
	class:on
	class:small
	type="button"
	aria-pressed={on}
	{disabled}
	{onclick}
	data-testid={testid}
>
	{@render children()}
	{#if count !== null}<span class="n">{count}</span>{/if}
</button>

<style>
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: var(--control-h);
		padding: 0 13px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font: inherit;
		font-size: var(--fs-control);
		white-space: nowrap;
	}
	.chip.small {
		min-height: var(--control-h-sm);
		padding: 0 11px;
	}
	.chip:hover:not(:disabled) {
		border-color: var(--faint);
		color: var(--text);
	}
	.chip.on,
	.chip.on:hover:not(:disabled) {
		background: var(--switched-bg);
		border-color: var(--switched-border);
		color: var(--switched-text);
	}
	.chip:disabled {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
	.n {
		color: var(--faint);
		font-variant-numeric: tabular-nums;
	}
	/* The fainter grey does not reach 4.5:1 on the soft gold. */
	.on .n {
		color: inherit;
	}
</style>
