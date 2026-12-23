<script lang="ts">
	import './design-grid.css';
	import DesignCard from './DesignCard.svelte';
	import DesignDialog from './DesignDialog.svelte';
	import { isUnranked, showVariant, shownVariant, type Card, type Shown } from './panel';

	/** A run's designs with nothing to order: those of a run that cannot be answered, best first,
	 *  or those of an unranked run. They open as they do in the ranking: a lone poster goes into
	 *  the page's preview, and a design with variants opens in a popup, whose Preview puts one of
	 *  them there. `onUse` gives the popup "Use this poster", for a run that can be answered. */
	let {
		runId,
		cards,
		shown = $bindable(),
		opened = $bindable(null),
		previewed = null,
		source = null,
		disabled = false,
		onPreview,
		onZoom,
		onUse
	}: {
		runId: number;
		cards: Card[];
		shown: Shown;
		/** The design open in the popup, by its card's key. */
		opened?: string | null;
		/** The candidate in the page's preview: its card is marked. */
		previewed?: number | null;
		/** A source picked in the page's filter: designs with no poster from it are dimmed. */
		source?: string | null;
		/** An answer is being sent. */
		disabled?: boolean;
		onPreview: (candidateId: number) => void;
		/** Look at a poster large, with the other variants of its design. */
		onZoom: (candidateId: number) => void;
		onUse?: (candidateId: number) => void;
	} = $props();

	const openedAt = $derived(cards.findIndex((card) => card.key === opened));
	const openedCard = $derived(cards[openedAt]);

	function open(card: Card) {
		if (card.variants.length > 1) opened = card.key;
		else onPreview(shownVariant(card, shown).id);
	}
</script>

<ol class="design-grid" data-testid="design-grid">
	{#each cards as card, i (card.key)}
		<li>
			<DesignCard
				{card}
				{shown}
				position={i + 1}
				selected={card.variants.some((v) => v.id === previewed)}
				dimmed={source !== null && !card.variants.some((v) => v.provider === source)}
				onOpen={() => open(card)}
				onZoom={isUnranked(card.variants[0]!) ? onZoom : undefined}
			/>
		</li>
	{/each}
</ol>

{#if openedCard}
	{@const card = openedCard}
	<DesignDialog
		{runId}
		{card}
		{shown}
		position={openedAt + 1}
		onSelect={(id) => (shown = showVariant(shown, card, id))}
		onPreview={(id) => {
			shown = showVariant(shown, card, id);
			opened = null;
			onPreview(id);
		}}
		canUse={!disabled}
		onUse={onUse
			? (id) => {
					opened = null;
					onUse(id);
				}
			: undefined}
		{onZoom}
		onClose={() => (opened = null)}
	/>
{/if}

<style>
	ol {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	li {
		min-width: 0;
	}
</style>
