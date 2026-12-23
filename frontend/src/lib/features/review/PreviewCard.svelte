<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Candidate, CandidateEvidence, Poster } from '#lib/api/types.ts';
	import { thumbnailUrl } from '#lib/features/library/poster.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import EvidenceList from './EvidenceList.svelte';
	import { boxesOf, loadEvidence } from './evidence';
	import { isUnranked } from './panel';
	import RegionOverlay from './RegionOverlay.svelte';
	import { previewCaption, type Frame } from './rejected';
	import ScoreBlock from './ScoreBlock.svelte';
	import { sizeText } from './source.ts';
	import SourceLine from './SourceLine.svelte';

	/** The review page's preview: the poster in the movie's folder (when there is one), a
	 *  thin line, the previewed poster with the reader's boxes over it, and on the right its
	 *  score (a ranked poster) or why it was removed, then what the reader read. `actions`
	 *  is the row of buttons under it, where a poster is chosen. In a narrow card the posters
	 *  sit side by side, the buttons right under them, and the words below. A poster of an
	 *  unranked run was neither scored nor read: its source and its size are all there is. */
	let {
		runId,
		candidate,
		position = null,
		deployed,
		problem = null,
		onRetry,
		onShow,
		onZoom,
		actions
	}: {
		runId: number;
		candidate: Candidate | null;
		/** Its design's number in the ranked list; null when it has none there. */
		position?: number | null;
		/** The poster in the movie's folder; null when it has none. */
		deployed: Poster | null;
		/** Why the poster's large copy could not be fetched, and what fetches it again. */
		problem?: string | null;
		onRetry?: () => void;
		onShow: (candidateId: number) => void;
		/** Look closer at the previewed poster. */
		onZoom?: (candidateId: number) => void;
		actions?: Snippet;
	} = $props();

	let evidence = $state<CandidateEvidence | null>(null);
	let failed = $state<string | null>(null);
	let boxesOn = $state(true);
	let deployedBroken = $state(false);
	let shown = $state<{ id: number; frame: Frame } | null>(null);

	const picture = $derived(candidate ? (candidate.large_image_url ?? candidate.image_url) : null);
	const caption = $derived(candidate ? previewCaption(candidate, position) : '');
	const ranked = $derived(candidate?.group === 'ranked');
	const unranked = $derived(candidate !== null && isUnranked(candidate));
	const currentCaption = $derived(
		deployed?.origin === 'library'
			? 'Current poster · Origin: Yours'
			: deployed?.origin === 'marquee'
				? 'Current poster · Origin: Marquee'
				: 'Current poster'
	);

	const shownFrame = $derived(candidate && shown?.id === candidate.id ? shown.frame : null);

	async function load(id: number) {
		evidence = null;
		failed = null;
		const result = await loadEvidence(runId, id);
		if (candidate?.id !== id) return;
		if (result.ok) evidence = result.data;
		else failed = result.message;
	}

	$effect(() => {
		const id = candidate?.id;
		if (id === undefined || unranked) return;
		void load(id);
	});

	$effect(() => {
		void deployed?.version;
		deployedBroken = false;
	});

	function measure(id: number, e: Event) {
		const image = e.currentTarget as HTMLImageElement;
		if (image.naturalWidth > 0) {
			shown = { id, frame: { width: image.naturalWidth, height: image.naturalHeight } };
		}
	}
</script>

<section class="preview" aria-label="Preview" data-testid="preview">
	<div class="card" class:acts={actions !== undefined}>
		<div class="posters">
			{#if deployed}
				<figure data-testid="preview-deployed">
					<div class="frame current">
						{#if !deployedBroken}
							<img
								src={thumbnailUrl(deployed, 640)}
								width="640"
								height="960"
								alt="Current poster"
								onerror={() => (deployedBroken = true)}
							/>
						{:else}
							<div class="hold"><PosterPlaceholder fill label="Poster not loaded" /></div>
						{/if}
					</div>
					<figcaption>{currentCaption}</figcaption>
				</figure>
				<div class="rule" aria-hidden="true"></div>
			{/if}
			<figure class="previewed" data-testid="preview-poster">
				<div class="frame ring">
					{#if candidate && picture}
						{#key candidate.id}
							<img
								src={picture}
								alt="Previewed poster"
								width="500"
								height="750"
								data-candidate={candidate.id}
								onload={(e) => candidate && measure(candidate.id, e)}
							/>
						{/key}
						{#if evidence && boxesOn && evidence.candidate_id === candidate.id}
							<RegionOverlay {evidence} shown={shownFrame} />
						{/if}
						{#if onZoom}
							{@const id = candidate.id}
							<span class="zoom">
								<Button
									icon="zoom-in"
									look="overlay"
									onclick={() => onZoom(id)}
									aria-label="Zoom previewed poster"
									title="Zoom"
									data-testid="preview-zoom"
								/>
							</span>
						{/if}
					{:else}
						<div class="hold">
							<PosterPlaceholder
								fill
								label={candidate ? 'File not downloaded' : 'No poster'}
								testid="preview-no-file"
							/>
						</div>
					{/if}
				</div>
				<figcaption data-testid="preview-caption">{caption}</figcaption>
			</figure>
		</div>

		<div class="details">
			<p class="sr-only" aria-live="polite" data-testid="preview-announce">
				{candidate ? `${caption}${candidate.reason ? ` · ${candidate.reason}` : ''}` : ''}
			</p>
			{#if candidate && ranked}
				<div class="score" data-testid="preview-score">
					<ScoreBlock {candidate} sourceTestid="preview-source" />
				</div>
			{:else if candidate}
				<SourceLine
					provider={candidate.provider}
					creator={candidate.creator}
					wrap
					testid="preview-source"
				/>
			{/if}
			{#if candidate && unranked}
				{#if candidate.size}
					<p class="size" data-testid="preview-size">{sizeText(candidate.size)}</p>
				{/if}
				{#if problem}<Notice plain tone="bad" message={problem} {onRetry} />{/if}
			{:else if candidate && failed}
				<Notice
					tone="bad"
					message="Failed to load evidence: {failed}"
					onRetry={() => candidate && void load(candidate.id)}
				/>
			{:else if candidate && !evidence}
				<Notice tone="loading" message="Loading…" />
			{:else if candidate && evidence}
				<EvidenceList {evidence} {onShow} />
				{#if boxesOf(evidence).length > 0}
					<Switch bind:checked={boxesOn} label="Show text boxes" testid="boxes-toggle" />
				{/if}
			{/if}
		</div>

		{#if actions}
			<div class="actions" data-testid="preview-actions">{@render actions()}</div>
		{/if}
	</div>
</section>

<style>
	/* Everything in here is measured against the card itself, so it fits whatever stands
	   beside it. */
	.preview {
		container-type: inline-size;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		scroll-margin-top: calc(var(--header-h) + var(--space-12));
	}
	/* The posters and the words side by side, and the buttons across the card under both. */
	.card {
		--poster-h: min(390px, 40cqw);
		display: grid;
		grid-template: 'posters details' auto / max-content minmax(0, 1fr);
		align-items: start;
		gap: var(--space-16) var(--space-24);
		padding: var(--space-16);
	}
	.card.acts {
		grid-template-areas: 'posters details' 'actions actions';
	}
	/* The two posters are one height (--poster-h); each is as wide as its own shape makes it. */
	.posters {
		grid-area: posters;
		display: flex;
		align-items: flex-start;
		gap: 14px;
	}
	figure {
		flex: none;
		/* As wide as the picture: a caption wider than it wraps instead of widening it. */
		width: min-content;
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}
	.rule {
		align-self: stretch;
		width: 1px;
		background: var(--line2);
	}
	.frame {
		position: relative;
		overflow: hidden;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	/* Blue marks what the preview shows, here and on the posters below it. */
	.ring {
		outline: 2px solid var(--info);
		outline-offset: 2px;
	}
	/* The picture keeps its own shape, so the boxes drawn over it land where they were read. */
	.frame img {
		display: block;
		height: var(--poster-h);
		width: auto;
		max-width: none;
	}
	.current img {
		aspect-ratio: 2 / 3;
		object-fit: cover;
	}
	.hold {
		position: relative;
		height: var(--poster-h);
		aspect-ratio: 2 / 3;
	}
	.zoom {
		position: absolute;
		right: var(--space-8);
		bottom: var(--space-8);
	}
	figcaption {
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.previewed figcaption {
		color: var(--text);
		font-weight: 600;
	}
	.details {
		grid-area: details;
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		min-width: 0;
	}
	.score {
		padding-bottom: var(--space-12);
		border-bottom: 1px solid var(--line);
	}
	/* The source's own line, and the size under it: one short list of facts. */
	.size {
		margin: calc(-1 * var(--space-8)) 0 0;
		color: var(--muted);
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
	}
	.details :global([role='switch']) {
		align-self: flex-start;
	}
	.actions {
		grid-area: actions;
		padding-top: var(--space-16);
		border-top: 1px solid var(--line);
	}
	/* Too narrow for the words beside the posters: the two posters and the line between them
	   share the card's width, and the buttons come before the words, in sight. */
	@container (max-width: 859px) {
		.card {
			--poster-h: min(340px, calc((100cqw - 56px) * 0.71));
			grid-template: 'posters' 'details' / minmax(0, 1fr);
			padding: var(--space-12);
		}
		.card.acts {
			grid-template-areas: 'posters' 'actions' 'details';
			/* The keyboard goes the way the card is seen, where the browser can. */
			reading-flow: grid-rows;
		}
		.posters {
			gap: 10px;
		}
		.actions {
			padding-top: 0;
			padding-bottom: var(--space-16);
			border-top: 0;
			border-bottom: 1px solid var(--line);
		}
	}
</style>
