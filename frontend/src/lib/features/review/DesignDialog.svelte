<script lang="ts">
	import { formatScore } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import EvidencePanel from './EvidencePanel.svelte';
	import { answerable, isUnranked, shownVariant, type Card, type Shown } from './panel';
	import ScoreBar from './ScoreBar.svelte';
	import ScoreBlock from './ScoreBlock.svelte';
	import { sizeText } from './source.ts';
	import SourceLine from './SourceLine.svelte';

	/** A design with variants, opened. On top the selected variant, larger, with its place and
	 *  its file's size under it, and beside it its score, part by part; then a row of the
	 *  design's variants, numbered within the design (a long row scrolls sideways), and what
	 *  the reader read on the selected one. Selecting a variant makes it the one the card
	 *  shows, so a saved ranking names it.
	 *
	 *  Its buttons: Dislike (or Return to ranking) set apart at the left, Preview (puts the
	 *  variant in the page's preview and records nothing), and Use this poster (the preview's
	 *  own act, for this variant). A run that cannot be answered gives no `onHate`, `onBringBack`,
	 *  or `onUse`, and the popup then has Preview alone.
	 *
	 *  A design of an unranked run has no scores and nothing read: beside the selected variant
	 *  stands its source alone. */
	let {
		runId,
		card,
		shown,
		position,
		hated = false,
		disabled = false,
		canUse = true,
		onSelect,
		onPreview,
		onUse,
		onHate,
		onBringBack,
		onZoom,
		onClose
	}: {
		runId: number;
		card: Card;
		shown: Shown;
		/** The design's place in the owner's ranking, or among the disliked, from 1. */
		position: number;
		hated?: boolean;
		/** Moves are off: an answer is being sent, or the ranking is saved. */
		disabled?: boolean;
		/** The run can be answered and nothing is being sent. */
		canUse?: boolean;
		onSelect: (candidateId: number) => void;
		onPreview: (candidateId: number) => void;
		onUse?: (candidateId: number) => void;
		onHate?: () => void;
		onBringBack?: () => void;
		onZoom: (candidateId: number) => void;
		onClose: () => void;
	} = $props();

	const selected = $derived(shownVariant(card, shown));
	const unranked = $derived(isUnranked(selected));
	const place = $derived(card.variants.findIndex((v) => v.id === selected.id) + 1);
	const many = $derived(card.variants.length > 1);
	const ok = $derived(answerable(selected));
	const title = $derived(hated ? `Disliked design ${position}` : `Design ${position}`);
	// The larger view shows the run's large copy when it kept one, else the 500 px file.
	const picture = $derived(selected.large_image_url ?? selected.image_url);

	// The size of the file in the larger view, known once it has loaded.
	let loaded = $state<{ id: number; width: number; height: number } | null>(null);
	const resolution = $derived(
		loaded?.id === selected.id ? `${loaded.width} × ${loaded.height} px` : null
	);

	function measure(id: number, e: Event) {
		const image = e.currentTarget as HTMLImageElement;
		if (image.naturalWidth > 0) {
			loaded = { id, width: image.naturalWidth, height: image.naturalHeight };
		}
	}
</script>

{#snippet moves()}
	{#if hated}
		<Button onclick={onBringBack} {disabled}>Return to ranking</Button>
	{:else}
		<Button
			variant="danger"
			onclick={onHate}
			disabled={disabled || !ok}
			title={ok ? undefined : 'File not downloaded'}
			aria-label="Dislike this design">Dislike</Button
		>
	{/if}
{/snippet}

<Modal
	label={title}
	{onClose}
	maxWidth="860px"
	testid="design-dialog"
	footStart={onHate ? moves : undefined}
>
	{#snippet head()}<ModalHead label={title} {onClose} />{/snippet}

	<div class="body">
		<section
			class="detail"
			aria-label={unranked ? 'Selected poster' : 'Selected poster and score'}
			data-testid="design-detail"
		>
			<div class="hero">
				<div class="frame">
					{#if picture}
						{#key selected.id}
							<img
								class="poster"
								src={picture}
								alt="{title}{many ? `, variant ${place}` : ''}"
								width="500"
								height="750"
								data-testid="selected-poster"
								data-candidate={selected.id}
								onload={(e) => measure(selected.id, e)}
							/>
						{/key}
					{:else}
						<div class="poster"><PosterPlaceholder fill label="File not downloaded" /></div>
					{/if}
					{#if picture}
						<span class="zoom">
							<Button
								icon="zoom-in"
								look="overlay"
								onclick={() => onZoom(selected.id)}
								aria-label="Zoom selected poster"
								title="Zoom"
								data-testid="zoom"
							/>
						</span>
					{/if}
				</div>
				{#if many}
					<p class="say" role="status" data-testid="design-selection">
						Selected variant: {place} of {card.variants.length}
					</p>
				{/if}
				{#if !unranked}
					<p class="resolution" data-testid="poster-resolution">{resolution ?? '\u00a0'}</p>
				{/if}
			</div>
			<div class="scores" data-testid="design-scores">
				{#if unranked}
					<SourceLine
						provider={selected.provider}
						creator={selected.creator}
						wrap
						testid="design-source"
					/>
					<!-- The poster's own size: the file shown here is a 500 px copy of it. -->
					{#if selected.size}
						<p class="size" data-testid="design-size">{sizeText(selected.size)}</p>
					{/if}
				{:else}
					<ScoreBlock candidate={selected} sourceTestid="design-source" />
				{/if}
			</div>
		</section>

		{#if many}
			<ul class="gallery" aria-label="Variants of this design" data-testid="variants">
				{#each card.variants as variant, i (variant.id)}
					{@const on = variant.id === selected.id}
					<li class="tile" class:on data-testid="variant" data-candidate={variant.id}>
						<div class="frame">
							<button
								type="button"
								class="choose"
								aria-pressed={on}
								aria-label="Select variant {i + 1}"
								onclick={() => onSelect(variant.id)}
							>
								{#if variant.image_url}
									<img
										class="poster"
										src={variant.image_url}
										alt=""
										width="500"
										height="750"
										loading="lazy"
									/>
								{:else}
									<span class="poster"
										><PosterPlaceholder fill small label="File not downloaded" /></span
									>
								{/if}
							</button>
							{#if variant.image_url}
								<span class="zoom">
									<Button
										size="sm"
										icon="zoom-in"
										look="overlay"
										onclick={() => onZoom(variant.id)}
										aria-label="Zoom variant {i + 1}"
										title="Zoom"
									/>
								</span>
							{/if}
						</div>
						{#if !unranked}
							<div class="facts">
								<span class="rank" title="Variant rank">#{i + 1}</span>
								<span class="score">Score: {formatScore(variant.final_score)}</span>
							</div>
							<ScoreBar parts={variant.score_parts} />
						{/if}
						<SourceLine
							provider={variant.provider}
							creator={variant.creator}
							wrap
							testid="variant-source"
						/>
					</li>
				{/each}
			</ul>
		{/if}

		{#if !unranked}<EvidencePanel {runId} candidateId={selected.id} />{/if}
	</div>

	{#snippet foot()}
		<Button onclick={() => onPreview(selected.id)} data-testid="select-variant">Preview</Button>
		{#if canUse && onUse}
			<Button
				variant="good"
				onclick={() => onUse(selected.id)}
				disabled={!ok}
				title={ok ? undefined : 'File not downloaded'}
				data-testid="use-this-one">Use this poster</Button
			>
		{/if}
	{/snippet}
</Modal>

<style>
	/* The popup's body scrolls as a whole, and the row of variants sideways. The row comes
	   before the long part, so it is in sight beside the poster it changes. */
	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
		min-width: 0;
	}
	.detail {
		display: flex;
		align-items: flex-start;
		gap: var(--space-20);
		min-width: 0;
	}
	.hero {
		flex: none;
		width: 200px;
	}
	.scores {
		flex: 1 1 0;
		min-width: 0;
	}
	.say,
	.resolution {
		margin: var(--space-6) 0 0;
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
	}
	.resolution {
		margin-top: var(--space-2);
		color: var(--muted);
	}
	.size {
		margin: var(--space-6) 0 0;
		color: var(--muted);
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
	}
	.gallery {
		list-style: none;
		margin: 0;
		/* Room for the selected poster's ring, which the scroll box would cut off. */
		padding: var(--space-4) var(--space-4) var(--space-6);
		display: flex;
		gap: var(--space-12);
		flex: none;
		min-width: 0;
		overflow-x: auto;
		overscroll-behavior: contain;
	}
	.tile {
		flex: none;
		width: 96px;
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	.frame {
		position: relative;
		overflow: hidden;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.tile .frame:hover {
		box-shadow: 0 0 0 1px var(--faint);
	}
	.tile.on .frame {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.choose {
		display: block;
		width: 100%;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
	}
	/* Inside the frame, which cuts off what is outside it. */
	.choose:focus-visible {
		outline-offset: -2px;
	}
	.poster {
		position: relative;
		display: block;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
	}
	.zoom {
		position: absolute;
		right: var(--space-6);
		bottom: var(--space-6);
	}
	/* With a mouse a magnifier shows only while the pointer is on its poster, or while it has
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
	}
	.score {
		color: var(--muted);
		font-size: var(--fs-note);
	}
	/* On a phone the poster stands over its details, the row of variants under them. */
	@media (max-width: 720px) {
		.detail {
			flex-direction: column;
			align-items: stretch;
		}
		.hero {
			align-self: center;
			width: 150px;
		}
	}
</style>
