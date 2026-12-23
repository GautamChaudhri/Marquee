<script lang="ts">
	import type { Snippet } from 'svelte';
	import { formatScore } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import CountDot from '#lib/ui/CountDot.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import { isUnranked, shownVariant, type Card, type Shown } from './panel';
	import ScoreBar from './ScoreBar.svelte';
	import SourceLine from './SourceLine.svelte';

	/** One design as every page shows it: the poster with its marks, the design's place and
	 *  score, what the score is made of, and where the shown poster came from (and who made it).
	 *  Every card has the same rows, so every card is the same height.
	 *
	 *  A design of an unranked run has no place and no score: its card is the poster and its
	 *  source alone.
	 *
	 *  By itself it only shows. With `onOpen` the poster is a button, named by what it does: it
	 *  previews a lone poster and opens a design with variants. The ranking adds its handle over
	 *  the poster (`handle`) and its buttons under the rest (`buttons`); see ReviewCard. With
	 *  `onZoom` the poster has a magnifier. */
	let {
		card,
		shown,
		position,
		hated = false,
		selected = false,
		dimmed = false,
		rankTip = undefined,
		testid = 'design-card',
		onOpen,
		onZoom,
		handle,
		buttons
	}: {
		card: Card;
		shown: Shown;
		/** Its place in the list it stands in, from 1. */
		position: number;
		hated?: boolean;
		/** One of its posters is in the page's preview. */
		selected?: boolean;
		/** None of its posters is from the source picked in the page's filter. */
		dimmed?: boolean;
		/** What the place is a place in, as a tooltip. */
		rankTip?: string;
		testid?: string;
		onOpen?: () => void;
		/** Look closer at the poster the card shows. */
		onZoom?: (candidateId: number) => void;
		handle?: Snippet;
		buttons?: Snippet;
	} = $props();

	const variant = $derived(shownVariant(card, shown));
	const unranked = $derived(isUnranked(variant));
	const many = $derived(card.variants.length > 1);
	const name = $derived(hated ? `disliked design ${position}` : `design ${position}`);
</script>

{#snippet poster()}
	{#if variant.image_url}
		<img src={variant.image_url} alt="" width="500" height="750" loading="lazy" />
	{:else}
		<PosterPlaceholder fill label="File not downloaded" />
	{/if}
	{#if many}
		<CountDot count={card.variants.length} label="Variants" testid="variant-count" />
	{/if}
{/snippet}

<article
	class="card"
	class:pick={variant.is_pick}
	class:hated
	class:selected
	class:dimmed
	data-dimmed={dimmed || undefined}
	aria-current={selected || undefined}
	aria-label={hated ? `Disliked design ${position}` : `Design ${position}`}
	data-testid={testid}
	data-key={card.key}
	data-candidate={variant.id}
>
	<div class="frame">
		{#if onOpen}
			<button
				class="poster open"
				onclick={onOpen}
				aria-label={many ? `View variants of ${name}` : `Preview ${name}`}
				aria-haspopup={many ? 'dialog' : undefined}
				title={many ? 'View variants' : 'Preview'}
				data-testid="open-design">{@render poster()}</button
			>
		{:else}
			<div class="poster">{@render poster()}</div>
		{/if}
		{#if variant.is_pick}<span class="mark"><Badge tone="gold" filled>Top pick</Badge></span>{/if}
		{@render handle?.()}
		{#if onZoom && variant.image_url}
			<span class="zoom">
				<Button
					size="sm"
					icon="zoom-in"
					look="overlay"
					onclick={() => onZoom(variant.id)}
					aria-label="Zoom {name}"
					title="Zoom"
					data-testid="card-zoom"
				/>
			</span>
		{/if}
	</div>
	{#if !unranked}
		<div class="facts">
			{#if hated}
				<span class="rank faded">Disliked</span>
			{:else}
				<span class="rank" title={rankTip} data-testid="design-rank">#{position}</span>
			{/if}
			<span class="score">Score: {formatScore(variant.final_score)}</span>
		</div>
		<ScoreBar parts={variant.score_parts} />
	{/if}
	<SourceLine provider={variant.provider} creator={variant.creator} stacked />
	{@render buttons?.()}
</article>

<style>
	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		height: 100%;
		min-width: 0;
		padding: var(--space-6);
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.card.dimmed {
		opacity: 0.35;
	}
	.card.pick {
		border-color: var(--gold-deep);
	}
	/* The card in the preview: a blue ring outside the border, so it never reads as the top
	   pick's gold. */
	.card.selected {
		outline: 2px solid var(--info);
		outline-offset: 2px;
	}
	.card.hated {
		border-style: dashed;
	}
	.frame {
		position: relative;
		aspect-ratio: 2 / 3;
		overflow: hidden;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.frame:hover {
		border-color: var(--faint);
	}
	.poster {
		position: absolute;
		inset: 0;
	}
	.open {
		display: block;
		width: 100%;
		padding: 0;
		border: 0;
		background: none;
	}
	/* Inside the frame, which cuts off what is outside it. */
	.open:focus-visible {
		outline-offset: -2px;
	}
	img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.mark {
		position: absolute;
		top: var(--space-6);
		left: var(--space-6);
		display: flex;
		pointer-events: none;
	}
	.zoom {
		position: absolute;
		right: var(--space-6);
		bottom: var(--space-6);
	}
	/* With a mouse the magnifier shows only while the pointer is on its poster, or while it has
	   the keyboard's focus. A touch screen has no hover, so there it stays. */
	@media (hover: hover) {
		.zoom {
			opacity: 0;
			transition: opacity 0.18s ease;
		}
		.frame:hover .zoom,
		.zoom:focus-within {
			opacity: 1;
		}
	}
	.facts {
		display: flex;
		align-items: baseline;
		gap: var(--space-8);
		font-variant-numeric: tabular-nums;
	}
	.rank {
		font-weight: 600;
		line-height: 1.3;
	}
	.rank.faded {
		color: var(--muted);
	}
	.score {
		color: var(--muted);
		font-size: var(--fs-note);
	}
</style>
