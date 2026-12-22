<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A page's row of controls: what filters the page at the left (`children`), what acts on
	 *  it at the right (`actions`). On a narrow window the right group moves to a line of its
	 *  own as one. Everything stands on one base line, so a filter with a label above it lines
	 *  up with the buttons. The left group takes the room the right one leaves, so what is in it
	 *  may fill the line. */
	let {
		label,
		testid,
		actions,
		children
	}: { label?: string; testid?: string; actions?: Snippet; children?: Snippet } = $props();
</script>

<div class="bar" role={label ? 'group' : undefined} aria-label={label} data-testid={testid}>
	{#if children}<div class="side">{@render children()}</div>{/if}
	{#if actions}<div class="side end">{@render actions()}</div>{/if}
</div>

<style>
	.bar {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-12) var(--space-16);
	}
	.side {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-8);
		min-width: 0;
	}
	.side:not(.end) {
		flex: 1 1 auto;
	}
	.end {
		justify-content: flex-end;
		margin-left: auto;
	}
</style>
