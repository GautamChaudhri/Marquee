<script lang="ts">
	import { dragHandle } from 'svelte-dnd-action';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import DesignCard from './DesignCard.svelte';
	import { answerable, shownVariant, type Card, type Shown } from './panel';

	/** One design in the owner's ranking or among the disliked: a DesignCard with a handle to
	 *  drag it by, and the buttons that move it, dislike it, or return it to the ranking.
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

	const ok = $derived(answerable(shownVariant(card, shown)));
	const name = $derived(hated ? `disliked design ${position}` : `design ${position}`);
</script>

<DesignCard
	{card}
	{shown}
	{position}
	{hated}
	{selected}
	{dimmed}
	{onOpen}
	rankTip="Position in your ranking"
	testid="review-card"
>
	{#snippet handle()}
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
	{/snippet}
	{#snippet buttons()}
		<div class="buttons">
			{#if hated}
				<Button
					size="sm"
					wide
					onclick={onBringBack}
					{disabled}
					aria-label="Return {name} to ranking">Return to ranking</Button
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
					title={ok ? undefined : 'File not downloaded'}>Dislike</Button
				>
			{/if}
		</div>
	{/snippet}
</DesignCard>

<style>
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
	/* With a mouse the handle shows only while the pointer is on the poster (DesignCard's
	   frame), or while the handle has the keyboard's focus. A touch screen has no hover, so
	   there it stays. */
	@media (hover: hover) {
		.grip {
			opacity: 0;
			transition: opacity 0.18s ease;
		}
		:global(.frame:hover) .grip,
		.grip:focus-visible {
			opacity: 1;
		}
		:global(.frame:hover) .grip.off,
		.grip.off:focus-visible {
			opacity: var(--disabled-opacity);
		}
	}
	.buttons {
		display: flex;
		gap: var(--space-4);
		margin-top: auto;
	}
</style>
