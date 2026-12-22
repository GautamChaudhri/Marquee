<script lang="ts">
	import type { Candidate } from '#lib/api/types.ts';
	import { formatScore } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import { rankedCandidates } from './runs';

	/** A run's ranked candidates, best first, read-only: choosing one is the Review page's.
	 *  With `onSelect`, each poster is a button that hands its candidate to the page (the
	 *  review page previews it). */
	let {
		candidates,
		onSelect,
		scoreTip = 'Final score',
		stackTip = 'Design stack'
	}: {
		candidates: Candidate[];
		onSelect?: (candidateId: number) => void;
		/** The score's and the design label's tooltips; the movie page names them shorter. */
		scoreTip?: string;
		stackTip?: string;
	} = $props();
	const ranked = $derived(rankedCandidates(candidates));
</script>

<ol class="candidates" data-testid="candidates">
	{#each ranked as candidate (candidate.id)}
		<li class:pick={candidate.is_pick}>
			<div class="frame">
				{#if onSelect}
					<button
						type="button"
						class="select"
						aria-label="Preview rank {candidate.rank}"
						onclick={() => onSelect(candidate.id)}
					>
						{#if candidate.image_url}
							<img src={candidate.image_url} alt="" loading="lazy" />
						{:else}
							<PosterPlaceholder fill label="No image" />
						{/if}
					</button>
				{:else if candidate.image_url}
					<img src={candidate.image_url} alt="Poster ranked {candidate.rank}" loading="lazy" />
				{:else}
					<PosterPlaceholder fill label="No image" />
				{/if}
				{#if candidate.is_pick}<span class="mark"><Badge tone="gold" filled>Top pick</Badge></span
					>{/if}
			</div>
			<div class="facts">
				<span class="rank">#{candidate.rank}</span>
				<span class="score" title={scoreTip}>{formatScore(candidate.final_score)}</span>
				{#if candidate.stack}<span class="stack" title={stackTip}>{candidate.stack}</span>{/if}
			</div>
		</li>
	{/each}
</ol>

<style>
	.candidates {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
		gap: var(--space-16) var(--space-12);
	}
	li {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	.frame {
		position: relative;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		border: 1px solid var(--line);
	}
	/* Outside the frame, so the picture is as large as its neighbours. */
	.pick .frame {
		outline: 2px solid var(--gold);
	}
	img {
		width: 100%;
		height: 100%;
		object-fit: cover;
		display: block;
	}
	.select {
		display: block;
		width: 100%;
		height: 100%;
		padding: 0;
		border: 0;
		background: none;
		cursor: pointer;
	}
	/* Inside the frame, which cuts off what is outside it. */
	.select:focus-visible {
		outline: 2px solid var(--focus-ring);
		outline-offset: -2px;
	}
	.mark {
		position: absolute;
		top: var(--space-6);
		left: var(--space-6);
		display: flex;
		pointer-events: none;
	}
	.facts {
		display: flex;
		gap: var(--space-8);
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
	}
	.rank {
		font-weight: 600;
	}
	.score {
		color: var(--muted);
	}
	.stack {
		margin-left: auto;
		color: var(--faint);
		font-family: var(--font-mono);
	}
	@media (max-width: 720px) {
		.candidates {
			grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
		}
	}
</style>
