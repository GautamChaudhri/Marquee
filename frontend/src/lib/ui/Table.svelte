<script lang="ts">
	import type { Snippet } from 'svelte';

	/** One look for a table: `head` holds the header row's cells, `children` the body rows. It
	 *  scrolls sideways inside its own box when it does not fit. `dense` is for many rows. A
	 *  cell of figures takes `class="num"` (right-aligned); a selected row `aria-selected`.
	 *  `grouped` is for rows in groups: the children bring a `<tbody>` for each. */
	let {
		label,
		dense = false,
		grouped = false,
		testid,
		head,
		children
	}: {
		/** Names the table for a screen reader. */
		label: string;
		dense?: boolean;
		grouped?: boolean;
		testid?: string;
		head?: Snippet;
		children: Snippet;
	} = $props();
</script>

<div class="scroll">
	<table class:dense aria-label={label} data-testid={testid}>
		{#if head}<thead><tr>{@render head()}</tr></thead>{/if}
		{#if grouped}{@render children()}{:else}<tbody>{@render children()}</tbody>{/if}
	</table>
</div>

<style>
	.scroll {
		overflow-x: auto;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
	}
	table :global(:is(th, td)) {
		padding: 9px var(--space-8);
		border-bottom: 1px solid var(--line);
		text-align: left;
		vertical-align: middle;
	}
	.dense :global(:is(th, td)) {
		padding-block: 5px;
	}
	table :global(thead th) {
		padding-block: var(--space-6);
		color: var(--muted);
		font-size: var(--fs-label);
		font-weight: 500;
	}
	table :global(tbody th) {
		color: var(--muted);
		font-weight: 500;
	}
	table :global(tbody tr:last-child > *) {
		border-bottom: 0;
	}
	table :global(.num) {
		text-align: right;
	}
	/* Everything secondary in a selected row takes the stronger tone: the plain ones fall
	   short of 4.5:1 on the soft gold. */
	table :global(tr[aria-selected='true']) {
		--muted: var(--muted-strong);
		--faint: var(--muted-strong);
	}
	table :global(tr[aria-selected='true'] > *) {
		background: var(--switched-bg);
	}
</style>
