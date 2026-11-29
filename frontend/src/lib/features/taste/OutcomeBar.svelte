<script lang="ts">
	import type { EvaluationTally } from '#lib/api/types.ts';
	import { outcomeLabel, outcomeSegments } from './evaluation';

	/** Where the owner's hand-picked posters landed, as one stacked bar and a legend that says
	 *  every count in words, so colour never carries a number alone. */
	let { tally }: { tally: EvaluationTally } = $props();

	const segments = $derived(outcomeSegments(tally));
</script>

<div class="bar" role="img" aria-label={outcomeLabel(segments)} data-testid="outcome-bar">
	{#each segments as segment (segment.key)}
		{#if segment.count > 0}
			<span class="segment {segment.key}" style:width="{segment.share * 100}%"></span>
		{/if}
	{/each}
</div>
<ul class="legend" data-testid="outcome-legend">
	{#each segments as segment (segment.key)}
		<li>
			<span class="swatch {segment.key}" aria-hidden="true"></span>{segment.label}: {segment.count}
		</li>
	{/each}
</ul>

<style>
	.bar {
		display: flex;
		height: 22px;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		gap: 2px;
	}
	.segment {
		display: block;
		min-width: 3px;
	}
	.legend {
		list-style: none;
		margin: 14px 0 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 8px 20px;
		font-size: 13px;
		color: var(--muted);
	}
	li {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		white-space: nowrap;
	}
	.swatch {
		width: 9px;
		height: 9px;
		border-radius: 2px;
	}
	/* The same tokens the taste map colours "where it landed" with (app.css). */
	.top {
		background: var(--land-top);
	}
	.top3 {
		background: var(--land-top3);
	}
	.top5 {
		background: var(--land-top5);
	}
	.lower {
		background: var(--land-lower);
	}
	.gated {
		background: var(--land-gated);
	}
	.not_offered {
		background: var(--land-none);
	}
	.failed {
		background: var(--land-failed);
	}
</style>
