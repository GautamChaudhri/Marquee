<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A filter chip: a pill button that is on or off (`aria-pressed`), with an optional count
	 *  after its label. A row of them sits in a `role="group"` with a label. */
	let {
		on = false,
		count = null,
		testid,
		onclick,
		children
	}: {
		on?: boolean;
		count?: number | null;
		testid?: string;
		onclick: () => void;
		children: Snippet;
	} = $props();
</script>

<button class="chip" class:on type="button" aria-pressed={on} {onclick} data-testid={testid}>
	{@render children()}{#if count !== null}<span class="n">{count}</span>{/if}
</button>

<style>
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: 32px;
		padding: 0 13px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font: inherit;
		font-size: 13px;
		white-space: nowrap;
	}
	.chip:hover {
		color: var(--text);
	}
	.chip.on {
		background: var(--panel2);
		border-color: var(--faint);
		color: var(--text);
	}
	.n {
		color: var(--faint);
		font-variant-numeric: tabular-nums;
	}
	.on .n {
		color: var(--muted);
	}
</style>
