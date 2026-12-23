<script lang="ts">
	import './design-grid.css';
	import DesignCard from './DesignCard.svelte';
	import { groupIntoCards, initialShown } from './panel';
	import type { Candidate } from '#lib/api/types.ts';

	/** A run's designs in one row, best first, as the way into its review: a click anywhere on
	 *  the row opens `href`. What does not fit is cut off at the right edge and fades out there,
	 *  which says there is more. Nothing in the row is a control. */
	let { candidates, href }: { candidates: Candidate[]; href?: string } = $props();

	const cards = $derived(groupIntoCards(candidates));
	const shown = $derived(initialShown(cards));

	let list = $state<HTMLOListElement>();
	let width = $state(0);
	let cut = $state(false);

	/** Whether the last card stands beyond the row's right edge, or in a line below it. */
	$effect(() => {
		void cards;
		const last = list?.lastElementChild;
		cut =
			last instanceof HTMLElement &&
			(last.offsetTop > 0 || last.offsetLeft + last.offsetWidth > width);
	});
</script>

<div class="row" class:cut class:leads={href} bind:clientWidth={width} data-testid="design-row">
	<ol class="design-grid" bind:this={list}>
		{#each cards as card, i (card.key)}
			<li><DesignCard {card} {shown} position={i + 1} /></li>
		{/each}
	</ol>
	<!-- Over the cards and empty, so they are read out as they are and no second link is: the
	     card's own button leads to the same page. -->
	{#if href}<a class="cover" {href} tabindex="-1" aria-hidden="true" data-testid="design-row-link"
		></a>{/if}
</div>

<style>
	.row {
		position: relative;
		/* Cut off without a box that scrolls. */
		overflow: clip;
	}
	.cut {
		mask-image: linear-gradient(to left, transparent, var(--ink) 150px);
	}
	/* The Review page's grid, as wide as it is there: this one stands inside a card, so it
	   reaches as far past its right edge as the card's border and padding take on both sides.
	   Only its first line shows; the others have no height. */
	ol {
		grid-template-rows: auto;
		grid-auto-rows: 0;
		row-gap: 0;
		margin: 0 calc(-2 * (var(--card-inset) + 1px)) 0 0;
		padding: 0;
		list-style: none;
	}
	li {
		min-width: 0;
	}
	.cover {
		position: absolute;
		inset: 0;
	}
	.leads:hover :global(.frame) {
		border-color: var(--faint);
	}
</style>
