<script lang="ts">
	import type { Candidate } from '#lib/api/types.ts';
	import { formatScore } from '#lib/format.ts';
	import ScoreBar from './ScoreBar.svelte';
	import ScoreBreakdown from './ScoreBreakdown.svelte';
	import SourceLine from './SourceLine.svelte';

	/** One ranked poster's score, beside its picture in the page's preview and in a design's
	 *  popup: the score itself, where the poster came from, and what the score is made of. */
	let {
		candidate,
		sourceTestid
	}: {
		candidate: Pick<Candidate, 'final_score' | 'provider' | 'creator' | 'score_parts'>;
		sourceTestid: string;
	} = $props();
</script>

<div class="score">
	<p class="big">
		<span class="label">Score:</span>
		{formatScore(candidate.final_score)}
	</p>
	<SourceLine
		provider={candidate.provider}
		creator={candidate.creator}
		wrap
		testid={sourceTestid}
	/>
	<ScoreBar parts={candidate.score_parts} large />
	<ScoreBreakdown parts={candidate.score_parts} />
</div>

<style>
	.score {
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
	}
	.big {
		margin: 0;
		font-size: var(--fs-figure);
		font-weight: 700;
		line-height: 1.1;
		font-variant-numeric: tabular-nums;
	}
	/* "Score:" beside the number, smaller and quieter than the number itself. */
	.label {
		color: var(--muted);
		font-size: var(--fs-control);
		font-weight: 500;
	}
</style>
