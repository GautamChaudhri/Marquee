<script lang="ts">
	import type { JobSummary } from '#lib/api/types.ts';
	import { formatDayKey, formatSeconds } from '#lib/format.ts';
	import Card from '#lib/ui/Card.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';

	/** Three figures and a small chart of jobs per day. The chart's numbers are also a list a
	 *  screen reader hears. */
	let { summary }: { summary: JobSummary } = $props();

	const peak = $derived(Math.max(1, ...summary.days.map((d) => d.jobs)));
	const typical = $derived(summary.typical_seconds['poster_run']);

	function dayLine(day: JobSummary['days'][number]): string {
		return `${formatDayKey(day.day)} · Jobs: ${day.jobs} · Failed: ${day.failed}`;
	}
</script>

<div class="tiles" data-testid="activity-tiles">
	<StatCard label="Jobs, last 24 h" value={String(summary.last_24h.jobs)} testid="tile-jobs" />
	<StatCard
		label="Failed, last 24 h"
		value={String(summary.last_24h.failed)}
		testid="tile-failed"
	/>
	<StatCard label="Typical run time" value={formatSeconds(typical)} testid="tile-typical" />
	<div class="days">
		<Card as="div" pad="even" testid="tile-days">
			<figure>
				<figcaption><LabelTerm label="Jobs per day, last 14 days" size="sm" /></figcaption>
				<div class="bars" aria-hidden="true">
					{#each summary.days as day (day.day)}
						<span
							class="bar"
							style:height="{Math.max(day.jobs ? 6 : 2, (day.jobs / peak) * 100)}%"
							title={dayLine(day)}
						>
							{#if day.failed}<span
									class="failed"
									style:height="{(day.failed / Math.max(day.jobs, 1)) * 100}%"
								></span>{/if}
						</span>
					{/each}
				</div>
				<ul class="sr-only">
					{#each summary.days as day (day.day)}
						<li>{dayLine(day)}</li>
					{/each}
				</ul>
			</figure>
		</Card>
	</div>
</div>

<style>
	.tiles {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(0, 1.6fr);
		gap: var(--space-12);
	}
	/* The chart's card is as tall as the figures', and the chart fills it. */
	.days,
	.days > :global(.card) {
		display: grid;
		min-width: 0;
	}
	figure {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		min-width: 0;
		margin: var(--space-2) 0 0;
	}
	.bars {
		display: flex;
		align-items: flex-end;
		gap: var(--space-4);
		flex: 1;
		min-height: 36px;
	}
	.bar {
		position: relative;
		display: flex;
		flex-direction: column;
		flex: 1;
		border-radius: calc(var(--radius-xs) / 2) calc(var(--radius-xs) / 2) 0 0;
		background: var(--faint2);
		overflow: hidden;
	}
	.failed {
		width: 100%;
		background: var(--bad);
	}
	@media (max-width: 1000px) {
		.tiles {
			grid-template-columns: repeat(3, minmax(0, 1fr));
		}
		.days {
			grid-column: 1 / -1;
		}
	}
	/* Two across, and the third figure on a row of its own, so no cell is left empty. */
	@media (max-width: 480px) {
		.tiles {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		.tiles > :global(:nth-child(3)) {
			grid-column: 1 / -1;
		}
		/* A card gives up some of its side space here; a figure's card does not. */
		figure {
			margin-inline: var(--space-4);
		}
	}
</style>
