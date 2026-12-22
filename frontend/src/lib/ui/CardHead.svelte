<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A card's first line: its title, then a status or a fact (`children`), then its actions
	 *  at the right end. */
	let {
		title,
		id,
		as = 'h2',
		actions,
		children
	}: {
		title: string;
		/** For the card's `labelledby`. */
		id?: string;
		as?: 'h2' | 'h3' | 'h4';
		actions?: Snippet;
		children?: Snippet;
	} = $props();
</script>

<div class="head">
	<svelte:element this={as} class="title" {id}>{title}</svelte:element>
	{#if children}<div class="facts">{@render children()}</div>{/if}
	{#if actions}<div class="actions">{@render actions()}</div>{/if}
</div>

<style>
	/* As tall as a button, with or without one, so titles line up from card to card. */
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-6) var(--space-12);
		min-height: var(--control-h);
		margin-bottom: 10px;
	}
	.title {
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
		line-height: 1.3;
	}
	.facts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-12);
		min-width: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-8);
		margin-left: auto;
	}
</style>
