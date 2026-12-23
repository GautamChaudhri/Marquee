<script lang="ts" module>
	import { setAriaStrings } from 'svelte-dnd-action';

	// What a drag by keyboard says to a screen reader. The library names a card and a list by
	// their `aria-label`, and keeps the card's name from the start of the drag to its end.
	setAriaStrings({
		dragStarted: ({ itemLabel }) =>
			`${itemLabel}: Picked up. Arrow keys move it; Tab moves it to the other list.`,
		movedToPosition: ({ itemLabel, position }) => `${itemLabel}: Position ${position}`,
		movedToZoneStart: ({ itemLabel, zoneLabel, position }) =>
			`${itemLabel}: ${zoneLabel}, position ${position}`,
		movedToZoneEnd: ({ itemLabel, zoneLabel, position }) =>
			`${itemLabel}: ${zoneLabel}, position ${position}`,
		dropped: ({ itemLabel }) => `${itemLabel}: Dropped`
	});
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	import { flip } from 'svelte/animate';
	import {
		SHADOW_ITEM_MARKER_PROPERTY_NAME,
		SOURCES,
		TRIGGERS,
		dragHandleZone,
		type DndEvent
	} from 'svelte-dnd-action';
	import Button from '#lib/ui/Button.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Note from '#lib/ui/Note.svelte';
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

	/** The rank panel: the owner's ranking of the designs, and the ones they dislike. Every
	 *  move has a button; dragging a card by its handle (pointer, touch, or keyboard) does the
	 *  same.
	 *
	 *  A lone poster's card puts it in the page's preview, where a poster is chosen; a design
	 *  with variants opens in a popup (its Preview puts a variant in the preview). A magnifier
	 *  in the popup shows one poster large.
	 *
	 *  Once the ranking or the disliked designs differ from the engine's, "Save ranking"
	 *  appears beside the heading; saved, the ranking is locked until "Edit" and is sent with
	 *  the poster the owner uses. */
	let {
		runId,
		cards,
		shown = $bindable(),
		ranking = $bindable(),
		opened = $bindable(null),
		dragging = $bindable(false),
		disabled = false,
		canUse = true,
		saved = false,
		answered = false,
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
		/** A design is picked up, by pointer or by keyboard. */
		dragging?: boolean;
		/** A source picked in the page's filter: designs with no poster from it are dimmed
		 *  (they keep their place, so the order stays whole). */
		source?: string | null;
		/** An answer is being sent. */
		disabled?: boolean;
		/** The run can be answered: the popup offers "Use this poster". */
		canUse?: boolean;
		/** The owner saved this ranking; moves are locked until they edit it. */
		saved?: boolean;
		/** The page shows an answer's result, whose "Next run" is then the gold button. */
		answered?: boolean;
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
		'Sent with: Use this poster · Learned as liked: The poster used, which moves to #1 · Learned as disliked: Disliked designs in ranks 1–10, 8 per movie at most';
	const uid = $props.id();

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

	/** Where a card stands: its place in the ranking, or among the disliked designs, from 1. */
	function standing(key: string): { position: number; hated: boolean } {
		const hatedAt = ranking.hated.indexOf(key);
		return hatedAt >= 0
			? { position: hatedAt + 1, hated: true }
			: { position: ranking.order.indexOf(key) + 1, hated: false };
	}
	function titleOf(key: string): string {
		const { position, hated } = standing(key);
		return nameAt(position, hated);
	}
	function nameAt(position: number, hated: boolean): string {
		return hated ? `Disliked design ${position}` : `Design ${position}`;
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

	let orderZone = $state<HTMLElement>();
	let hatedZone = $state<HTMLElement>();
	/** The design picked up by keyboard, by its card's key. */
	let carried: string | null = null;

	/** A pointer's drag ends with its drop; one by keyboard finalizes every step and says when
	 *  it stops. */
	function follow({ trigger, id, source: by }: DndEvent<Item>['info'], final: boolean) {
		if (trigger === TRIGGERS.DRAG_STARTED) {
			dragging = true;
			carried = by === SOURCES.KEYBOARD ? id : null;
		} else if (trigger === TRIGGERS.DRAG_STOPPED || (final && by === SOURCES.POINTER)) {
			dragging = false;
			carried = null;
		}
	}

	/** Tab takes a design picked up by keyboard straight to the other list, as its
	 *  announcement says. The library moves it when that list gets the focus, which Tab alone
	 *  reaches only after every button in between. */
	function carry(e: KeyboardEvent) {
		if (e.key !== 'Tab' || carried === null) return;
		e.preventDefault();
		(keysOf(hatedItems).includes(carried) ? orderZone : hatedZone)?.focus();
	}
	function considerOrder(e: CustomEvent<DndEvent<Item>>) {
		follow(e.detail.info, false);
		orderItems = e.detail.items;
	}
	function considerHated(e: CustomEvent<DndEvent<Item>>) {
		follow(e.detail.info, false);
		hatedItems = e.detail.items;
	}
	function finalizeOrder(e: CustomEvent<DndEvent<Item>>) {
		follow(e.detail.info, true);
		orderItems = e.detail.items;
		ranking = { order: keysOf(orderItems), hated: keysOf(hatedItems) };
	}
	function finalizeHated(e: CustomEvent<DndEvent<Item>>) {
		follow(e.detail.info, true);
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
		// where it lands, well away from the pointer, and the disliked designs are hard to hit.
		centreDraggedOnCursor: true,
		delayTouchStart: true
	});
</script>

<svelte:window onkeydown={carry} />

<div class="panel">
	<div class="head">
		<h2>Your ranking</h2>
		<p class="line" role="status" data-testid="ranking-line">{line}</p>
		{#if saved}
			<span class="saved" role="status" data-testid="ranking-saved">Saved</span>
			<Button onclick={onEdit} {disabled}>Edit</Button>
			<InfoTip label="About saved rankings" text={SAVE_TIP} />
		{:else if changed}
			<Button
				variant={answered ? 'secondary' : 'primary'}
				onclick={onSave}
				disabled={disabled || problem !== null}
				title={problem ?? undefined}
				aria-describedby={problem ? `${uid}-problem` : undefined}
				data-testid="save-ranking">Save ranking</Button
			>
			<InfoTip label="About saved rankings" text={SAVE_TIP} testid="save-ranking-tip" />
		{/if}
	</div>
	<!-- Why Save is off, where a touch screen can read it too. With no design left the line
	     under the empty ranking says it. -->
	{#if problem && changed && !saved && orderItems.length > 0}
		<Note tone="bad" id="{uid}-problem" testid="ranking-problem">{problem}</Note>
	{/if}
	<div
		bind:this={orderZone}
		class="zone order"
		aria-label="Your ranking"
		data-testid="order-list"
		use:dragHandleZone={zone(orderItems)}
		onconsider={considerOrder}
		onfinalize={finalizeOrder}
	>
		{#each orderItems as item, i (item.id)}
			{@const card = byKey.get(item.id)}
			<div
				class="item"
				role="listitem"
				class:shadow={item[SHADOW_ITEM_MARKER_PROPERTY_NAME]}
				aria-label={nameAt(i + 1, false)}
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
		<Note id="{uid}-problem">All designs are disliked. Return one to the ranking to save it.</Note>
	{/if}

	<h2 class="second">Disliked designs</h2>
	<div
		bind:this={hatedZone}
		class="zone hated"
		aria-label="Disliked designs"
		data-testid="hate-pile"
		use:dragHandleZone={zone(hatedItems)}
		onconsider={considerHated}
		onfinalize={finalizeHated}
	>
		{#each hatedItems as item, i (item.id)}
			{@const card = byKey.get(item.id)}
			<div
				class="item"
				role="listitem"
				class:shadow={item[SHADOW_ITEM_MARKER_PROPERTY_NAME]}
				aria-label={nameAt(i + 1, true)}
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
	/* As tall with its buttons as without them, so the cards do not move at the first change. */
	.head {
		position: relative;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-12);
		min-height: var(--control-h);
	}
	h2 {
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
	}
	h2.second {
		margin-top: var(--space-12);
	}
	.line {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	/* Empty while the ranking is the engine's: out of the flow (no gap for it), but still on
	 * the page, so the first change is announced. */
	.line:empty {
		position: absolute;
	}
	.saved {
		color: var(--good);
		font-size: var(--fs-control);
		font-weight: 600;
	}
	.zone {
		display: grid;
		/* The least width a card's three buttons fit in. */
		grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
		/* Every card in a row is as tall as the row. */
		align-items: stretch;
		gap: 10px;
		min-height: 60px;
		padding: var(--space-6);
		border: 1px dashed transparent;
		border-radius: var(--radius);
	}
	/* Its border is not seen, so its cards stand under the heading's first letter. */
	.zone:not(.hated) {
		margin-inline: calc(-1px - var(--space-6));
	}
	/* Dashed, because cards are dropped here: it must be seen while it is empty. */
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
	@media (max-width: 720px) {
		.zone {
			gap: var(--space-8);
			padding: var(--space-4);
		}
		.zone:not(.hated) {
			margin-inline: calc(-1px - var(--space-4));
		}
	}
</style>
