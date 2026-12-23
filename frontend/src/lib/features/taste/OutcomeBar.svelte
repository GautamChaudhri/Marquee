<script lang="ts">
	import type { EvaluationTally } from '#lib/api/types.ts';
	import { outcomeLabel, outcomeSegments, percentOf } from './evaluation';

	/** Where the owner's library posters placed, as one stacked bar and a legend that says
	 *  every count in words, so colour never carries a number alone. An outcome that counts
	 *  nothing is left out of the legend. `table` lays the legend out in two columns with each
	 *  outcome's percent (the popup); with `fill` as well, each outcome is one unit of label,
	 *  count, and percent, and the units share the row evenly (the results page, at any
	 *  width); otherwise it is one wrapping line. */
	let {
		tally,
		table = false,
		fill = false
	}: { tally: EvaluationTally; table?: boolean; fill?: boolean } = $props();

	const segments = $derived(outcomeSegments(tally).filter((s) => s.count > 0));
</script>

<div class="bar" role="img" aria-label={outcomeLabel(segments)} data-testid="outcome-bar">
	{#each segments as segment (segment.key)}
		<span class="segment {segment.key}" style:width="{segment.share * 100}%"></span>
	{/each}
</div>
{#if table}
	<dl
		class="table"
		class:fill
		style:--rows={Math.ceil(segments.length / 2)}
		data-testid="outcome-legend"
	>
		{#each segments as segment (segment.key)}
			<div class="row">
				<dt><span class="swatch {segment.key}" aria-hidden="true"></span>{segment.label}</dt>
				<dd class="count">{segment.count}</dd>
				<dd class="pct">{percentOf(segment.count, tally.evaluated) ?? 0}%</dd>
			</div>
		{/each}
	</dl>
{:else}
	<ul class="legend" data-testid="outcome-legend">
		{#each segments as segment (segment.key)}
			<li>
				<span class="swatch {segment.key}" aria-hidden="true"></span>{segment.label}: {segment.count}
			</li>
		{/each}
	</ul>
{/if}

<style>
	.bar {
		display: flex;
		height: 22px;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		gap: var(--space-2);
	}
	.segment {
		display: block;
		min-width: 3px;
	}
	.legend {
		list-style: none;
		margin: var(--space-12) 0 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8) var(--space-20);
		font-size: var(--fs-control);
		color: var(--muted);
	}
	li {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
		white-space: nowrap;
	}
	.table {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		/* Down the first column, then the second: the ranked outcomes read together. */
		grid-template-rows: repeat(var(--rows), auto);
		grid-auto-flow: column;
		column-gap: var(--space-24);
		margin: var(--space-12) 0 0;
		font-size: var(--fs-control);
	}
	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 44px 48px;
		align-items: baseline;
		padding: var(--space-6) 0;
		border-bottom: 1px solid var(--line);
		font-variant-numeric: tabular-nums;
	}
	dt {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		min-width: 0;
	}
	dd {
		margin: 0;
		text-align: right;
	}
	.pct {
		color: var(--muted);
	}
	.swatch {
		flex: none;
		width: 8px;
		height: 8px;
		border-radius: calc(var(--radius-xs) / 2);
	}
	/* The same tokens the taste map colours the placement with (app.css). */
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
	/* The units fill the row in order, as many across as fit (six on a wide window), each
	   keeping its count and percent beside its label however wide the unit grows. */
	.table.fill {
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr));
		grid-template-rows: none;
		grid-auto-flow: row;
		column-gap: var(--space-24);
	}
	.fill .row {
		grid-template-columns: auto auto auto;
		justify-content: start;
		column-gap: var(--space-8);
	}
	.fill dd {
		text-align: left;
	}
	@media (max-width: 480px) {
		.table,
		.table.fill {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: none;
			grid-auto-flow: row;
		}
	}
</style>
