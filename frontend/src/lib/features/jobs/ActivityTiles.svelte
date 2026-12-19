<script lang="ts">
	import type { JobSummary } from '#lib/api/types.ts';
	import StatCard from '#lib/ui/StatCard.svelte';
	import { formatSeconds } from './activity';

	/** Three figures and a small chart of jobs per day. The chart's numbers are also a list a
	 *  screen reader hears. */
	let { summary }: { summary: JobSummary } = $props();

	const peak = $derived(Math.max(1, ...summary.days.map((d) => d.jobs)));
	const typical = $derived(summary.typical_seconds['poster_run']);

	function dayLabel(day: string): string {
		const [y, m, d] = day.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, d, 12)).toLocaleDateString(undefined, {
			timeZone: 'UTC',
			month: 'short',
			day: 'numeric'
		});
	}
</script>

<div class="tiles" data-testid="activity-tiles">
	<StatCard label="Jobs, last 24 h" value={String(summary.last_24h.jobs)} testid="tile-jobs" />
	<StatCard
		label="Failed, last 24 h"
		value={String(summary.last_24h.failed)}
		testid="tile-failed"
	/>
	<StatCard
		label="Typical run"
		value={typical === undefined ? '—' : formatSeconds(typical)}
		testid="tile-typical"
	/>
	<figure class="chart" data-testid="tile-days">
		<figcaption>Jobs per day, last 14 days</figcaption>
		<div class="bars" aria-hidden="true">
			{#each summary.days as day (day.day)}
				<span
					class="bar"
					style:height="{Math.max(day.jobs ? 6 : 2, (day.jobs / peak) * 100)}%"
					title="{dayLabel(day.day)} · Jobs: {day.jobs} · Failed: {day.failed}"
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
				<li>{dayLabel(day.day)} · Jobs: {day.jobs} · Failed: {day.failed}</li>
			{/each}
		</ul>
	</figure>
</div>

<style>
	.tiles {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(0, 1.6fr);
		gap: 12px;
	}
	.tiles :global(.card) {
		padding: 14px 16px 16px;
		gap: 8px;
	}
	.chart {
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
		margin: 0;
		padding: 14px 16px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	figcaption {
		color: var(--muted);
		font-size: 12.5px;
	}
	.bars {
		display: flex;
		align-items: flex-end;
		gap: 4px;
		flex: 1;
		min-height: 44px;
	}
	.bar {
		position: relative;
		display: flex;
		flex-direction: column;
		flex: 1;
		border-radius: 2px 2px 0 0;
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
		.chart {
			grid-column: 1 / -1;
		}
	}
	/* Two across, and the third figure on a row of its own, so no cell is left empty. */
	@media (max-width: 560px) {
		.tiles {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		.tiles > :global(:nth-child(3)) {
			grid-column: 1 / -1;
		}
	}
</style>
