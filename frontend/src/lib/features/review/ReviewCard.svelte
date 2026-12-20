<script lang="ts">
	import { dragHandle } from 'svelte-dnd-action';
	import { formatScore } from '#lib/format.ts';
	import CountDot from '#lib/ui/CountDot.svelte';
	import { answerable, shownVariant, type Card, type Shown } from './panel';
	import ScoreBar from './ScoreBar.svelte';
	import SourceLine from './SourceLine.svelte';

	/** One design in the owner's order or in the hate pile. Every card has the same five rows,
	 *  so every card is the same height: the poster, the design's place and score, what the
	 *  score is made of, where the shown poster came from (and who made it), and the buttons
	 *  that move, hate, or bring it back.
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
		/** Its place in the owner's order, or in the hate pile, from 1. */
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
	const name = $derived(hated ? `hated design ${position}` : `design ${position}`);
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
	aria-label={hated ? `Hated design ${position}` : `Design ${position}`}
	data-testid="review-card"
	data-key={card.key}
	data-candidate={variant.id}
>
	<div class="frame">
		<button
			class="open"
			onclick={onOpen}
			aria-label={many ? `Open ${name}` : `Preview ${name}`}
			aria-haspopup={many ? 'dialog' : undefined}
			title={many ? 'View variants' : 'Preview'}
			data-testid="open-design"
		>
			{#if variant.image_url}
				<img src={variant.image_url} alt="" width="500" height="750" loading="lazy" />
			{:else}
				<span class="none">File not downloaded</span>
			{/if}
			{#if card.variants.length > 1}
				<CountDot count={card.variants.length} word="variants" testid="variant-count" />
			{/if}
		</button>
		{#if variant.is_pick}<span class="mark">Top pick</span>{/if}
		<!-- A span, not a button: the drag library will not start a drag from an element that
		     has a value, which every button does. The action gives it its role and tab stop. -->
		<span
			class="grip"
			class:off={disabled}
			role="button"
			tabindex="0"
			use:dragHandle
			aria-label="Drag {name}"
			title="Drag to reorder or move to Hate pile">⠿</span
		>
	</div>
	<div class="facts">
		{#if hated}
			<span class="rank faded">Hated</span>
		{:else}
			<span class="rank" title="Position in your order" data-testid="design-rank">#{position}</span>
		{/if}
		<span class="score">Score: {formatScore(variant.final_score)}</span>
	</div>
	<ScoreBar parts={variant.score_parts} />
	<SourceLine provider={variant.provider} creator={variant.creator} stacked />
	<div class="buttons">
		{#if hated}
			<button class="wide" onclick={onBringBack} {disabled} aria-label="Bring back {name}"
				>Bring back</button
			>
		{:else}
			<button
				class="arrow"
				onclick={onUp}
				disabled={disabled || first}
				aria-label="Move {name} up"
				title="Move up">↑</button
			>
			<button
				class="arrow"
				onclick={onDown}
				disabled={disabled || last}
				aria-label="Move {name} down"
				title="Move down">↓</button
			>
			<button
				class="hate wide"
				onclick={onHate}
				disabled={disabled || !ok}
				aria-label="Hate {name}"
				title={ok ? undefined : never}>Hate</button
			>
		{/if}
	</div>
</article>

<style>
	.card {
		display: flex;
		flex-direction: column;
		gap: 7px;
		height: 100%;
		min-width: 0;
		padding: 6px;
		border-radius: var(--radius);
		border: 1px solid var(--line);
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
		opacity: 0.85;
		border-style: dashed;
	}
	.frame {
		position: relative;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
	}
	.open {
		position: relative;
		display: block;
		width: 100%;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		cursor: pointer;
	}
	.open:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
	.open img,
	.none {
		display: block;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
	}
	.none {
		display: grid;
		place-items: center;
		padding: 8px;
		color: var(--faint);
		font-size: 12px;
		text-align: center;
	}
	.mark {
		position: absolute;
		top: 6px;
		left: 6px;
		padding: 2px 8px;
		border-radius: var(--radius-pill);
		background: var(--gold);
		color: var(--on-gold);
		font-size: 11px;
		font-weight: 700;
		pointer-events: none;
	}
	.grip {
		position: absolute;
		right: 6px;
		bottom: 6px;
		width: 30px;
		height: 30px;
		padding: 0;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: color-mix(in srgb, var(--panel) 88%, transparent);
		display: grid;
		place-items: center;
		color: var(--muted);
		cursor: grab;
		font-size: 15px;
		line-height: 1;
		user-select: none;
		touch-action: none;
	}
	.grip.off {
		opacity: 0.45;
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
			opacity: 0.45;
		}
	}
	.facts {
		display: flex;
		align-items: baseline;
		gap: 8px;
		font-variant-numeric: tabular-nums;
	}
	.rank {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.2;
	}
	.rank.faded {
		font-size: 12.5px;
		line-height: 18px;
		color: var(--muted);
	}
	.score {
		color: var(--muted);
		font-size: 12px;
	}
	.buttons {
		display: flex;
		gap: 4px;
		margin-top: auto;
	}
	.buttons button {
		min-height: 30px;
		padding: 0 8px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--panel2);
		color: var(--text);
		font-size: 12px;
	}
	.buttons .arrow {
		flex: none;
		width: 30px;
		padding: 0;
	}
	.buttons .wide {
		flex: 1 1 auto;
		min-width: 0;
	}
	.buttons .hate {
		color: var(--bad);
	}
	.buttons button:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}
</style>
