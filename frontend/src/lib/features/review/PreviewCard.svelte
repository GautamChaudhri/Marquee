<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Candidate, CandidateEvidence, Poster } from '#lib/api/types.ts';
	import { thumbnailUrl } from '#lib/features/library/poster.ts';
	import { formatScore } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import EvidenceList from './EvidenceList.svelte';
	import { boxesOf, loadEvidence } from './evidence';
	import RegionOverlay from './RegionOverlay.svelte';
	import { previewCaption, type Frame } from './rejected';
	import ScoreBar from './ScoreBar.svelte';
	import ScoreBreakdown from './ScoreBreakdown.svelte';
	import SourceLine from './SourceLine.svelte';

	/** The review page's preview: the poster in the movie's folder (when there is one), a
	 *  thin line, the previewed poster with the reader's boxes over it, and on the right its
	 *  score (a ranked poster) or why it was removed, then what the reader read. `actions`
	 *  is the row of buttons under it, where a poster is chosen. On a phone the posters sit
	 *  side by side above the words. */
	let {
		runId,
		candidate,
		position = null,
		deployed,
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
	const currentCaption = $derived(
		deployed?.origin === 'library'
			? 'Current · Yours'
			: deployed?.origin === 'marquee'
				? 'Current · Marquee'
				: 'Current'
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
		if (id === undefined) return;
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
	<div class="posters" class:pair={deployed !== null}>
		{#if deployed}
			<figure class="deployed" data-testid="preview-deployed">
				{#if !deployedBroken}
					<img
						src={thumbnailUrl(deployed, 640)}
						width="640"
						height="960"
						alt="Current poster"
						onerror={() => (deployedBroken = true)}
					/>
				{:else}
					<div class="none">Poster unavailable</div>
				{/if}
				<figcaption>{currentCaption}</figcaption>
			</figure>
			<div class="rule" aria-hidden="true"></div>
		{/if}
		<figure class="previewed" data-testid="preview-poster">
			<div class="frame">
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
						<button
							class="zoom"
							type="button"
							onclick={() => onZoom(id)}
							aria-label="Zoom previewed poster"
							title="Zoom"
							data-testid="preview-zoom"
						>
							<Icon name="zoom-in" size={16} />
						</button>
					{/if}
				{:else}
					<div class="none" data-testid="preview-no-file">
						{candidate ? 'File not downloaded' : 'Nothing to preview'}
					</div>
				{/if}
			</div>
			<figcaption data-testid="preview-caption">{caption}</figcaption>
		</figure>
	</div>

	<div class="details">
		<p class="sr-only" aria-live="polite" data-testid="preview-announce">
			{candidate ? `${caption}${candidate.reason ? `: ${candidate.reason}` : ''}` : ''}
		</p>
		{#if candidate}
			<SourceLine
				provider={candidate.provider}
				creator={candidate.creator}
				testid="preview-source"
			/>
		{/if}
		{#if candidate && ranked}
			<div class="score" data-testid="preview-score">
				<div class="big">
					<span class="label">Score:</span>
					{formatScore(candidate.final_score)}
				</div>
				<ScoreBar parts={candidate.score_parts} large />
				<ScoreBreakdown parts={candidate.score_parts} />
			</div>
		{/if}
		{#if !candidate}
			<Notice message="No poster to preview." />
		{:else if failed}
			<Notice tone="bad" message="Evidence failed to load: {failed}">
				{#snippet action()}
					<Button onclick={() => candidate && load(candidate.id)}>Try again</Button>
				{/snippet}
			</Notice>
		{:else if !evidence}
			<Notice tone="loading" message="Loading…" />
		{:else}
			<EvidenceList {evidence} {onShow} />
			{#if boxesOf(evidence).length > 0}
				<Switch bind:checked={boxesOn} label="Show text boxes" testid="boxes-toggle" />
			{/if}
		{/if}
	</div>
	{#if actions}
		<div class="actions" data-testid="preview-actions">{@render actions()}</div>
	{/if}
</section>

<style>
	.preview {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 22px;
		align-items: start;
		padding: 16px;
		border-radius: var(--radius);
		border: 1px solid var(--line);
		background: var(--panel);
		scroll-margin-top: calc(var(--header-h) + 12px);
	}
	/* The two posters are one height (--poster-h), whatever the window; each is as wide as
	   its own shape makes it. */
	.posters {
		--poster-h: 390px;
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
		gap: 6px;
	}
	.deployed img,
	.deployed .none {
		height: var(--poster-h);
		width: auto;
		max-width: none;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line);
		background: var(--panel2);
	}
	.rule {
		align-self: stretch;
		width: 1px;
		background: var(--line2);
	}
	.frame {
		position: relative;
		border-radius: var(--radius-sm);
		outline: 2px solid var(--gold);
		outline-offset: 2px;
		background: var(--panel2);
		overflow: hidden;
	}
	/* The picture keeps its own shape, so the boxes drawn over it land where they were read. */
	.frame img {
		display: block;
		height: var(--poster-h);
		width: auto;
		max-width: none;
	}
	.zoom {
		position: absolute;
		right: 8px;
		bottom: 8px;
		width: 32px;
		height: 32px;
		padding: 0;
		display: grid;
		place-items: center;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: color-mix(in srgb, var(--panel) 88%, transparent);
		color: var(--text);
		cursor: zoom-in;
	}
	.zoom:hover {
		border-color: var(--gold-deep);
		color: var(--gold-copy);
	}
	.zoom:focus-visible {
		outline: 2px solid var(--text);
		outline-offset: 2px;
	}
	.none {
		display: grid;
		place-items: center;
		height: var(--poster-h);
		width: auto;
		aspect-ratio: 2 / 3;
		padding: 10px;
		color: var(--faint);
		font-size: 12px;
		text-align: center;
	}
	figcaption {
		font-size: 12px;
		color: var(--muted);
	}
	.previewed figcaption {
		color: var(--text);
		font-weight: 600;
	}
	.details {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
	}
	.score {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding-bottom: 12px;
		border-bottom: 1px solid var(--line);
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
	.details :global([role='switch']) {
		align-self: flex-start;
	}
	/* The row of buttons spans the card under the posters and the words. */
	.actions {
		grid-column: 1 / -1;
		padding-top: 14px;
		border-top: 1px solid var(--line);
	}
	.sr-only {
		position: absolute;
		width: 1px;
		height: 1px;
		margin: -1px;
		padding: 0;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
	@media (max-width: 1000px) {
		.posters {
			--poster-h: 300px;
		}
	}
	/* A phone: the posters side by side on one row, the words below. */
	@media (max-width: 720px) {
		.preview {
			grid-template-columns: minmax(0, 1fr);
			gap: 16px;
			padding: 12px;
		}
		/* Two posters and the line between them fit across the card. */
		.posters {
			--poster-h: min(300px, calc((100vw - 96px) * 0.72));
			gap: 10px;
		}
	}
</style>
