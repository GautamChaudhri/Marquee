<script lang="ts">
	import { dragHandle } from 'svelte-dnd-action';
	import { formatScore } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import CountDot from '#lib/ui/CountDot.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import { answerable, shownVariant, type Card, type Shown } from './panel';
	import ScoreBar from './ScoreBar.svelte';
	import SourceLine from './SourceLine.svelte';

	/** One design in the owner's ranking or among the disliked. Every card has the same five rows,
	 *  so every card is the same height: the poster, the design's place and score, what the
	 *  score is made of, where the shown poster came from (and who made it), and the buttons
	 *  that move it, dislike it, or return it to the ranking.
	 *
	 *  The poster puts a lone poster in the page's preview, where it is chosen, or opens a
	 *  design with variants in a popup. The card in the preview is marked. Dragging uses the
	 *  handle; every move also has a button. */
	let {
		card,
		shown,
		position,
		hated = false,
		selected = false,
		dimmed = false,
		first = false,
		last = false,
		disabled = false,
		onUp,
		onDown,
		onHate,
		onBringBack,
		onOpen
	}: {
		card: Card;
		shown: Shown;
		/** Its place in the owner's ranking, or among the disliked designs, from 1. */
		position: number;
		hated?: boolean;
		/** One of its posters is in the page's preview. */
		selected?: boolean;
		/** None of its posters is from the source picked in the page's filter. */
		dimmed?: boolean;
		first?: boolean;
		last?: boolean;
		disabled?: boolean;
		onUp: () => void;
		onDown: () => void;
		onHate: () => void;
		onBringBack: () => void;
		onOpen: () => void;
	} = $props();

	const variant = $derived(shownVariant(card, shown));
	const ok = $derived(answerable(variant));
	const name = $derived(hated ? `disliked design ${position}` : `design ${position}`);
	const never = 'File not downloaded';
	const many = $derived(card.variants.length > 1);
</script>

<article
	class="card"
	class:pick={variant.is_pick}
	class:hated
	class:selected
	class:dimmed
	data-dimmed={dimmed || undefined}
	aria-current={selected || undefined}
	aria-label={hated ? `Disliked design ${position}` : `Design ${position}`}
	data-testid="review-card"
	data-key={card.key}
	data-candidate={variant.id}
>
	<div class="frame">
		<button
			class="open"
			onclick={onOpen}
			aria-label={many ? `View variants of ${name}` : `Preview ${name}`}
			aria-haspopup={many ? 'dialog' : undefined}
			title={many ? 'View variants' : 'Preview'}
			data-testid="open-design"
		>
			{#if variant.image_url}
				<img src={variant.image_url} alt="" width="500" height="750" loading="lazy" />
			{:else}
				<PosterPlaceholder fill label={never} />
			{/if}
			{#if card.variants.length > 1}
				<CountDot count={card.variants.length} label="Variants" testid="variant-count" />
			{/if}
		</button>
		{#if variant.is_pick}<span class="mark"><Badge tone="gold" filled>Top pick</Badge></span>{/if}
		<!-- A span, not a button: the drag library will not start a drag from an element that
		     has a value, which every button does. The action gives it its role and tab stop. -->
		<span
			class="grip"
			class:off={disabled}
			role="button"
			tabindex="0"
			use:dragHandle
			aria-label="Drag {name}"
			title="Drag to reorder or dislike"><Icon name="grip" size={16} stroke={3} /></span
		>
	</div>
	<div class="facts">
		{#if hated}
			<span class="rank faded">Disliked</span>
		{:else}
			<span class="rank" title="Position in your ranking" data-testid="design-rank"
				>#{position}</span
			>
		{/if}
		<span class="score">Score: {formatScore(variant.final_score)}</span>
	</div>
	<ScoreBar parts={variant.score_parts} />
	<SourceLine provider={variant.provider} creator={variant.creator} stacked />
	<div class="buttons">
		{#if hated}
			<Button size="sm" wide onclick={onBringBack} {disabled} aria-label="Return {name} to ranking"
				>Return to ranking</Button
			>
		{:else}
			<Button
				size="sm"
				icon="chevron-left"
				onclick={onUp}
				disabled={disabled || first}
				aria-label="Move {name} up"
				title="Move up"
			/>
			<Button
				size="sm"
				icon="chevron"
				onclick={onDown}
				disabled={disabled || last}
				aria-label="Move {name} down"
				title="Move down"
			/>
			<Button
				size="sm"
				variant="danger"
				wide
				onclick={onHate}
				disabled={disabled || !ok}
				aria-label="Dislike {name}"
				title={ok ? undefined : never}>Dislike</Button
			>
		{/if}
	</div>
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
	.open {
		position: absolute;
		inset: 0;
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
	.open img {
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
	/* The look of a round button over a picture (Button's `overlay`); it cannot be one. */
	.grip {
		position: absolute;
		right: var(--space-6);
		bottom: var(--space-6);
		display: grid;
		place-items: center;
		width: var(--control-h);
		height: var(--control-h);
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: color-mix(in srgb, var(--panel) 88%, transparent);
		color: var(--text);
		cursor: grab;
		user-select: none;
		touch-action: none;
	}
	.grip:hover {
		border-color: var(--faint);
	}
	.grip:focus-visible {
		outline-offset: -2px;
	}
	.grip.off {
		opacity: var(--disabled-opacity);
	}
	/* With a mouse the handle shows only while the pointer is on the poster, or while the
	   handle has the keyboard's focus. A touch screen has no hover, so there it stays. */
	@media (hover: hover) {
		.grip {
			opacity: 0;
			transition: opacity 0.18s ease;
		}
		.frame:hover .grip,
		.grip:focus-visible {
			opacity: 1;
		}
		.frame:hover .grip.off,
		.grip.off:focus-visible {
			opacity: var(--disabled-opacity);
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
	.buttons {
		display: flex;
		gap: var(--space-4);
		margin-top: auto;
	}
</style>
