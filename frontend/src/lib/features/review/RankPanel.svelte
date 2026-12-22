<script lang="ts">
	import { untrack } from 'svelte';
	import { flip } from 'svelte/animate';
	import {
		SHADOW_ITEM_MARKER_PROPERTY_NAME,
		dragHandleZone,
		type DndEvent
	} from 'svelte-dnd-action';
	import Button from '#lib/ui/Button.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import DesignDialog from './DesignDialog.svelte';
	import Lightbox from './Lightbox.svelte';
	import {
		bringBack,
		closeups,
		differsFromEngine,
		hate,
		moveDown,
		moveUp,
		rankProblem,
		rankingLine,
		showVariant,
		shownVariant,
		type Card,
		type Ranking,
		type Shown
	} from './panel';
	import ReviewCard from './ReviewCard.svelte';

	/** The rank panel: the designs in the owner's order, and the hate pile. Every move has a
	 *  button; dragging a card by its handle (pointer, touch, or keyboard) does the same.
	 *
	 *  A lone poster's card puts it in the page's preview, where a poster is chosen; a design
	 *  with variants opens in a popup (its Select puts a variant in the preview). A magnifier
	 *  in the popup shows one poster large.
	 *
	 *  Once the order or the hate pile differs from the engine's, "Save customised ranking"
	 *  appears beside the heading; saved, the ranking is locked until "Edit" and is sent with
	 *  the poster the owner uses. */
	let {
		runId,
		cards,
		shown = $bindable(),
		ranking = $bindable(),
		opened = $bindable(null),
		disabled = false,
		canUse = true,
		saved = false,
		previewed = null,
		source = null,
		onUse,
		onPreview,
		onSave,
		onEdit
	}: {
		runId: number;
		cards: Card[];
		shown: Shown;
		ranking: Ranking;
		/** The design open in the popup, by its card's key. */
		opened?: string | null;
		/** A source picked in the page's filter: designs with no poster from it are dimmed
		 *  (they keep their place, so the order stays whole). */
		source?: string | null;
		/** An answer is being sent. */
		disabled?: boolean;
		/** The run can be answered: the popup offers "Use this poster". */
		canUse?: boolean;
		/** The owner saved this ranking; moves are locked until they edit it. */
		saved?: boolean;
		/** The candidate in the page's preview: its card is marked. */
		previewed?: number | null;
		onUse: (candidateId: number) => void;
		/** Put a poster in the page's preview. */
		onPreview: (candidateId: number) => void;
		onSave: () => void;
		onEdit: () => void;
	} = $props();

	/** Moves are off while an answer is sent and while the ranking is saved. */
	const locked = $derived(disabled || saved);
	const changed = $derived(differsFromEngine(ranking, cards));
	const problem = $derived(rankProblem(cards, shown, ranking));
	const SAVE_TIP =
		'Sent when you click Use this poster (which moves to #1). Marquee learns the chosen poster as liked and hated designs in ranks 1–10 as disliked (max 8 per movie).';

	type Item = { id: string; [SHADOW_ITEM_MARKER_PROPERTY_NAME]?: boolean };
	const FLIP_MS = 150;
	const toItems = (keys: string[]): Item[] => keys.map((id) => ({ id }));
	const keysOf = (items: Item[]) => items.map((item) => item.id);

	// The zones' own lists. They follow `ranking`, and a drag writes `ranking` when it ends.
	let orderItems = $state.raw<Item[]>(untrack(() => toItems(ranking.order)));
	let hatedItems = $state.raw<Item[]>(untrack(() => toItems(ranking.hated)));

	$effect(() => {
		const next = ranking;
		untrack(() => {
			if (keysOf(orderItems).join() !== next.order.join()) orderItems = toItems(next.order);
			if (keysOf(hatedItems).join() !== next.hated.join()) hatedItems = toItems(next.hated);
		});
	});

	const byKey = $derived(new Map(cards.map((card) => [card.key, card])));
	const line = $derived(rankingLine(ranking, cards, saved));

	function apply(next: Ranking) {
		ranking = next;
	}

	// The poster shown large, by its card's key.
	let closeup = $state<{ key: string; id: number } | null>(null);

	/** Where a card stands: its place in the order, or in the hate pile, from 1. */
	function standing(key: string): { position: number; hated: boolean } {
		const hatedAt = ranking.hated.indexOf(key);
		return hatedAt >= 0
			? { position: hatedAt + 1, hated: true }
			: { position: ranking.order.indexOf(key) + 1, hated: false };
	}
	function titleOf(key: string): string {
		const { position, hated } = standing(key);
		return hated ? `Hated design ${position}` : `Design ${position}`;
	}

	const openedCard = $derived(opened === null ? undefined : byKey.get(opened));
	const closeupCard = $derived(closeup === null ? undefined : byKey.get(closeup.key));

	/** A card's poster: a lone poster goes to the preview; a design with variants opens. */
	function open(card: Card) {
		if (card.variants.length > 1) opened = card.key;
		else onPreview(shownVariant(card, shown).id);
	}

	function zoom(card: Card, candidateId: number) {
		closeup = { key: card.key, id: candidateId };
	}

	function considerOrder(e: CustomEvent<DndEvent<Item>>) {
		orderItems = e.detail.items;
	}
	function considerHated(e: CustomEvent<DndEvent<Item>>) {
		hatedItems = e.detail.items;
	}
	function finalizeOrder(e: CustomEvent<DndEvent<Item>>) {
		orderItems = e.detail.items;
		ranking = { order: keysOf(orderItems), hated: keysOf(hatedItems) };
	}
	function finalizeHated(e: CustomEvent<DndEvent<Item>>) {
		hatedItems = e.detail.items;
		ranking = { order: keysOf(orderItems), hated: keysOf(hatedItems) };
	}

	const zone = (items: Item[]) => ({
		items,
		flipDurationMs: FLIP_MS,
		type: 'design',
		dragDisabled: locked,
		dropTargetStyle: {},
		dropTargetClasses: ['drop-target'],
		// The handle sits in a corner of a tall card. Without this the card's middle decides
		// where it lands, well away from the pointer, and the hate pile is hard to hit.
		centreDraggedOnCursor: true,
		delayTouchStart: true
	});
</script>

<div class="panel">
	<p class="line" role="status" data-testid="ranking-line">{line}</p>

	<div class="order-head">
		<h3 id="order-heading">Your order</h3>
		{#if saved}
			<span class="saved" role="status" data-testid="ranking-saved">Ranking saved</span>
			<Button onclick={onEdit} {disabled}>Edit</Button>
			<InfoTip label="About a saved ranking" text={SAVE_TIP} />
		{:else if changed}
			<Button
				variant="primary"
				onclick={onSave}
				disabled={disabled || problem !== null}
				title={problem ?? undefined}
				data-testid="save-ranking">Save customized ranking</Button
			>
			<InfoTip label="About saving a ranking" text={SAVE_TIP} testid="save-ranking-tip" />
		{/if}
	</div>
	<div
		class="zone order"
		aria-labelledby="order-heading"
		data-testid="order-list"
		use:dragHandleZone={zone(orderItems)}
		onconsider={considerOrder}
		onfinalize={finalizeOrder}
	>
		{#each orderItems as item, i (item.id)}
			{@const card = byKey.get(item.id)}
			<div
				class="item"
				class:shadow={item[SHADOW_ITEM_MARKER_PROPERTY_NAME]}
				animate:flip={{ duration: FLIP_MS }}
			>
				{#if card}
					<ReviewCard
						{card}
						{shown}
						position={i + 1}
						first={i === 0}
						last={i === orderItems.length - 1}
						selected={card.variants.some((v) => v.id === previewed)}
						dimmed={source !== null && !card.variants.some((v) => v.provider === source)}
						disabled={locked}
						onUp={() => apply(moveUp(ranking, card.key))}
						onDown={() => apply(moveDown(ranking, card.key))}
						onHate={() => apply(hate(ranking, card.key))}
						onBringBack={() => apply(bringBack(ranking, card.key))}
						onOpen={() => open(card)}
					/>
				{/if}
			</div>
		{/each}
	</div>
	{#if orderItems.length === 0}
		<p class="empty">All designs hated. Bring one back to save a ranking.</p>
	{/if}

	<h3 id="hate-heading">Hate pile</h3>
	<div
		class="zone hated"
		aria-labelledby="hate-heading"
		data-testid="hate-pile"
		use:dragHandleZone={zone(hatedItems)}
		onconsider={considerHated}
		onfinalize={finalizeHated}
	>
		{#each hatedItems as item, i (item.id)}
			{@const card = byKey.get(item.id)}
			<div
				class="item"
				class:shadow={item[SHADOW_ITEM_MARKER_PROPERTY_NAME]}
				animate:flip={{ duration: FLIP_MS }}
			>
				{#if card}
					<ReviewCard
						{card}
						{shown}
						position={i + 1}
						hated
						selected={card.variants.some((v) => v.id === previewed)}
						dimmed={source !== null && !card.variants.some((v) => v.provider === source)}
						disabled={locked}
						onUp={() => {}}
						onDown={() => {}}
						onHate={() => {}}
						onBringBack={() => apply(bringBack(ranking, card.key))}
						onOpen={() => open(card)}
					/>
				{/if}
			</div>
		{/each}
	</div>
</div>

{#if openedCard}
	{@const card = openedCard}
	{@const at = standing(card.key)}
	<DesignDialog
		{runId}
		{card}
		{shown}
		position={at.position}
		hated={at.hated}
		disabled={locked}
		canUse={canUse && !disabled}
		onSelect={(id) => (shown = showVariant(shown, card, id))}
		onPreview={(id) => {
			shown = showVariant(shown, card, id);
			opened = null;
			onPreview(id);
		}}
		onUse={(id) => {
			opened = null;
			onUse(id);
		}}
		onHate={() => {
			// The card is read before the popup closes: closing it leaves no card to read.
			apply(hate(ranking, card.key));
			opened = null;
		}}
		onBringBack={() => {
			apply(bringBack(ranking, card.key));
			opened = null;
		}}
		onZoom={(id) => zoom(card, id)}
		onClose={() => (opened = null)}
	/>
{/if}

{#if closeup && closeupCard}
	<Lightbox
		items={closeups(closeupCard)}
		start={closeup.id}
		title={titleOf(closeupCard.key)}
		onClose={() => (closeup = null)}
	/>
{/if}

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.line {
		margin: 0;
		font-size: 13px;
		color: var(--muted);
	}
	/* Empty while the order is the engine's: out of the flow (no gap for it), but still on the
	 * page, so the first change is announced. */
	.line:empty {
		position: absolute;
	}
	h3 {
		margin: 8px 0 0;
		font-size: 14px;
	}
	.order-head {
		margin-top: 8px;
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 10px;
	}
	.order-head h3 {
		margin: 0;
	}
	.saved {
		color: var(--good);
		font-size: 12.5px;
		font-weight: 600;
	}
	.zone {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
		/* Every card in a row is as tall as the row. */
		align-items: stretch;
		gap: 10px;
		min-height: 60px;
		padding: 6px;
		border-radius: var(--radius);
		border: 1px dashed transparent;
	}
	.zone.hated {
		border-color: var(--line2);
		background: color-mix(in srgb, var(--bad) 5%, transparent);
	}
	.zone:global(.drop-target) {
		border-color: var(--gold);
	}
	.item {
		min-width: 0;
	}
	.item.shadow {
		opacity: 0.35;
	}
	.empty {
		margin: -4px 0 0;
		font-size: 12.5px;
		color: var(--faint);
	}
	@media (max-width: 720px) {
		.zone {
			grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
			gap: 8px;
			padding: 4px;
		}
	}
</style>
