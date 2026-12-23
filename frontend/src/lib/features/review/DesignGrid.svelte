<script lang="ts">
	import './design-grid.css';
	import DesignCard from './DesignCard.svelte';
	import DesignDialog from './DesignDialog.svelte';
	import Lightbox from './Lightbox.svelte';
	import { closeups, showVariant, shownVariant, type Card, type Shown } from './panel';

	/** The designs of a run that cannot be answered, best first. They open as they do in the
	 *  ranking: a lone poster goes into the page's preview, and a design with variants opens in
	 *  a popup, whose Preview puts one of them there. Nothing here answers the review. */
	let {
		runId,
		cards,
		shown = $bindable(),
		opened = $bindable(null),
		previewed = null,
		source = null,
		onPreview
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
		onPreview: (candidateId: number) => void;
	} = $props();

	const openedAt = $derived(cards.findIndex((card) => card.key === opened));
	const openedCard = $derived(cards[openedAt]);
	/** The poster shown large, of the design in the popup. */
	let closeup = $state<number | null>(null);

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
		onZoom={(id) => (closeup = id)}
		onClose={() => (opened = null)}
	/>
	{#if closeup !== null}
		<Lightbox
			items={closeups(card)}
			start={closeup}
			title="Design {openedAt + 1}"
			onClose={() => (closeup = null)}
		/>
	{/if}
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
