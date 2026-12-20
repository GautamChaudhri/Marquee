<script lang="ts">
	import { formatScore } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import EvidencePanel from './EvidencePanel.svelte';
	import { answerable, shownVariant, type Card, type Shown } from './panel';
	import ScoreBar from './ScoreBar.svelte';
	import ScoreBreakdown from './ScoreBreakdown.svelte';
	import SourceLine from './SourceLine.svelte';

	/** A design with variants, opened. On top the selected variant, larger, with its file's
	 *  size under it, and beside it its score, part by part, and what the reader read; along
	 *  the bottom a row of the design's variants, numbered within the design (a long row
	 *  scrolls sideways). Selecting a variant makes it the one the card shows, so a saved
	 *  ranking names it.
	 *
	 *  Its buttons: Hate (or Bring back), Select (puts the variant in the page's preview and
	 *  records nothing), and Use this poster (the preview's own act, for this variant). */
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
		/** The design's place in the owner's order, or in the hate pile, from 1. */
		position: number;
		hated?: boolean;
		/** Moves are off: an answer is being sent, or the ranking is saved. */
		disabled?: boolean;
		/** The run can be answered and nothing is being sent. */
		canUse?: boolean;
		onSelect: (candidateId: number) => void;
		onPreview: (candidateId: number) => void;
		onUse: (candidateId: number) => void;
		onHate: () => void;
		onBringBack: () => void;
		onZoom: (candidateId: number) => void;
		onClose: () => void;
	} = $props();

	const selected = $derived(shownVariant(card, shown));
	const place = $derived(card.variants.findIndex((v) => v.id === selected.id) + 1);
	const many = $derived(card.variants.length > 1);
	const ok = $derived(answerable(selected));
	const title = $derived(hated ? `Hated design ${position}` : `Design ${position}`);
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

<Modal label={title} {onClose} maxWidth="860px" testid="design-dialog">
	<header class="head">
		<h2>{title}</h2>
		<button class="close" onclick={onClose} aria-label="Close"><Icon name="x" size={18} /></button>
	</header>

	<div class="body">
		<section class="detail" aria-label="Selected poster and score" data-testid="design-detail">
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
						<span class="poster none">File not downloaded</span>
					{/if}
					<button
						class="zoom"
						onclick={() => onZoom(selected.id)}
						disabled={!picture}
						aria-label="Zoom selected poster"
						title="Zoom"
						data-testid="zoom"
					>
						<Icon name="zoom-in" size={16} />
					</button>
				</div>
				<p class="resolution" data-testid="poster-resolution">{resolution ?? '\u00a0'}</p>
			</div>
			<div class="scores" data-testid="design-scores">
				<div>
					<div class="big">
						<span class="label">Score:</span>
						{formatScore(selected.final_score)}
					</div>
				</div>
				<SourceLine
					provider={selected.provider}
					creator={selected.creator}
					testid="design-source"
				/>
				<ScoreBar parts={selected.score_parts} large />
				<ScoreBreakdown parts={selected.score_parts} />
				<EvidencePanel {runId} candidateId={selected.id} />
			</div>
		</section>

		{#if many}
			<ul class="gallery" aria-label="Variants of this design" data-testid="variants">
				{#each card.variants as variant, i (variant.id)}
					{@const on = variant.id === selected.id}
					<li class="tile" class:on data-testid="variant" data-candidate={variant.id}>
						<div class="frame">
							<button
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
									<span class="poster none">File not downloaded</span>
								{/if}
							</button>
							{#if on}<span class="tick"><Icon name="check" size={13} stroke={3} /></span>{/if}
							<button
								class="zoom"
								onclick={() => onZoom(variant.id)}
								disabled={!variant.image_url}
								aria-label="Zoom variant {i + 1}"
								title="Zoom"
							>
								<Icon name="zoom-in" size={15} />
							</button>
						</div>
						<div class="facts">
							<span class="rank" title="Variant rank">#{i + 1}</span>
							<span class="score">Score: {formatScore(variant.final_score)}</span>
						</div>
						<ScoreBar parts={variant.score_parts} />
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
	</div>

	<footer class="foot">
		<p class="say" role="status" data-testid="design-selection">
			{#if !ok}
				File not downloaded
			{:else if many}
				Variant {place} of {card.variants.length} selected
			{:else}
				Single poster in this design
			{/if}
		</p>
		{#if hated}
			<Button onclick={onBringBack} {disabled}>Bring back</Button>
		{:else}
			<Button
				variant="danger"
				onclick={onHate}
				disabled={disabled || !ok}
				aria-label="Hate this design">Hate</Button
			>
		{/if}
		<Button variant="primary" onclick={() => onPreview(selected.id)} data-testid="select-variant"
			>Select</Button
		>
		{#if canUse}
			<Button
				variant="good"
				onclick={() => onUse(selected.id)}
				disabled={!ok}
				data-testid="use-this-one">Use this poster</Button
			>
		{/if}
	</footer>
</Modal>

<style>
	.head {
		display: flex;
		align-items: baseline;
		gap: 10px;
		padding: 14px 18px;
		border-bottom: 1px solid var(--line);
	}
	h2 {
		margin: 0;
		font-size: 15px;
	}
	.close {
		margin-left: auto;
		align-self: center;
		display: grid;
		place-items: center;
		width: 30px;
		height: 30px;
		padding: 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--muted);
	}
	.close:hover {
		background: var(--panel2);
		color: var(--text);
	}
	/* The selected poster and its details on top, the variants in a row along the bottom.
	   What does not fit scrolls: the details beside the poster downwards, the row sideways,
	   and on a short window the body as a whole. */
	.body {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 15px;
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
	}
	.detail {
		--hero-w: 200px;
		display: flex;
		align-items: flex-start;
		gap: 20px;
		min-width: 0;
		padding: 3px;
	}
	.hero {
		flex: none;
		width: var(--hero-w);
	}
	.scores {
		flex: 1 1 0;
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
		/* As tall as the poster beside it; a long breakdown scrolls inside. */
		max-height: calc(var(--hero-w) * 1.5 + 24px);
		overflow-y: auto;
		overscroll-behavior: contain;
		padding-right: 4px;
	}
	.resolution {
		margin: 6px 0 0;
		color: var(--faint);
		font-size: 12px;
		font-variant-numeric: tabular-nums;
	}
	.gallery {
		list-style: none;
		margin: 0;
		/* Room for the selected poster's ring, which the scroll box would cut off. */
		padding: 3px 3px 6px;
		display: flex;
		gap: 12px;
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
		gap: 6px;
		min-width: 0;
	}
	.frame {
		position: relative;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		outline: 2px solid transparent;
		outline-offset: 1px;
	}
	.tile.on .frame {
		outline-color: var(--gold);
	}
	.choose {
		display: block;
		width: 100%;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		cursor: pointer;
	}
	.choose:focus-visible {
		outline: 2px solid var(--text);
		outline-offset: -2px;
	}
	.poster {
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
	.tick {
		position: absolute;
		top: 6px;
		right: 6px;
		width: 22px;
		height: 22px;
		display: grid;
		place-items: center;
		border-radius: var(--radius-pill);
		background: var(--gold);
		color: var(--on-gold);
		pointer-events: none;
	}
	.zoom {
		position: absolute;
		right: 6px;
		bottom: 6px;
		width: 30px;
		height: 30px;
		padding: 0;
		display: grid;
		place-items: center;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: color-mix(in srgb, var(--panel) 88%, transparent);
		color: var(--text);
		cursor: zoom-in;
	}
	.zoom:hover:not(:disabled) {
		border-color: var(--gold-deep);
		color: var(--gold-copy);
	}
	.zoom:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}
	/* With a mouse a magnifier shows only while the pointer is on its poster, or while it has
	   the keyboard's focus. A touch screen has no hover, so there it stays. */
	@media (hover: hover) {
		.zoom {
			opacity: 0;
			transition: opacity 0.18s ease;
		}
		.frame:hover .zoom,
		.zoom:focus-visible {
			opacity: 1;
		}
		.frame:hover .zoom:disabled {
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
		font-size: 14px;
		font-weight: 650;
	}
	.score {
		color: var(--muted);
		font-size: 12px;
	}
	.big {
		font-size: 26px;
		font-weight: 700;
		line-height: 1.1;
		font-variant-numeric: tabular-nums;
	}
	/* "Score:" beside the number, smaller and quieter than the number itself. */
	.big .label {
		font-size: 13px;
		font-weight: 500;
		color: var(--muted);
	}
	.foot {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
		padding: 12px 18px;
		border-top: 1px solid var(--line);
	}
	.say {
		margin: 0 auto 0 0;
		color: var(--muted);
		font-size: 12.5px;
	}
	/* On a phone the poster stands over its details, the row of variants under them. */
	@media (max-width: 760px) {
		.body {
			padding: 11px;
		}
		.detail {
			flex-direction: column;
			align-items: stretch;
		}
		.hero {
			align-self: center;
		}
		.scores {
			max-height: none;
			overflow: visible;
		}
		.tile {
			width: 84px;
		}
	}
</style>
