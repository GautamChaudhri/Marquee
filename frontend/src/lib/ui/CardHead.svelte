<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A card's first line: its title, then a status or a fact (`children`), then its actions
	 *  at the right end. `term` is the engine's word for the title, smaller beneath it, as a
	 *  LabelTerm sets it. */
	let {
		title,
		term = null,
		id,
		as = 'h2',
		actions,
		children
	}: {
		title: string;
		term?: string | null;
		/** For the card's `labelledby`. */
		id?: string;
		as?: 'h2' | 'h3' | 'h4';
		actions?: Snippet;
		children?: Snippet;
	} = $props();
</script>

<div class="head" class:termed={term}>
	<svelte:element this={as} class="title" {id}
		>{title}{#if term}<span class="term">{term}</span>{/if}</svelte:element
	>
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
	/* The title stands where it does without a term, with the term under it. */
	.termed {
		align-items: flex-start;
	}
	.termed .title {
		padding-top: var(--space-6);
	}
	.term {
		display: block;
		margin-top: 3px;
		color: var(--faint);
		font-size: var(--fs-label);
		font-weight: 400;
		line-height: 1.2;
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
	/* A quiet action's words end where the card's content does, not its invisible edge. */
	.actions > :global(.link:last-child) {
		margin-right: -11px;
	}
</style>
