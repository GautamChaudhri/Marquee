<script lang="ts">
	import type { ScheduleState } from '#lib/api/types.ts';
	import { formatSeconds } from '#lib/format.ts';
	import Icon from '#lib/ui/Icon.svelte';
	import { kindIcon, kindLabel } from './jobs';

	/** When each schedule is next due: one link to the Automation settings, at the foot of the
	 *  worker's card. */
	let { schedules, now }: { schedules: ScheduleState[]; now: number } = $props();

	function until(schedule: ScheduleState): string {
		if (schedule.interval <= 0 || !schedule.next_due_at) return 'Off';
		const seconds = (new Date(schedule.next_due_at).getTime() - now) / 1000;
		if (seconds <= 60) return 'Due now';
		// Minutes are enough here: "In 5 h 39 min", "In 12 min".
		return `In ${formatSeconds(Math.round(seconds / 60) * 60)}`;
	}
</script>

<a class="upnext" href="/settings?tab=automation" data-testid="up-next">
	<span class="label">Next scheduled</span>
	{#each schedules as schedule (schedule.name)}
		<span class="item" data-testid="up-next-{schedule.name}">
			<Icon name={kindIcon(schedule.name)} size={13} />
			<span class="words">{kindLabel(schedule.name)}: {until(schedule)}</span>
		</span>
	{/each}
	<span class="chevron" aria-hidden="true"><Icon name="chevron" size={16} /></span>
</a>

<style>
	.upnext {
		position: relative;
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-6) var(--space-20);
		padding: var(--space-12) var(--space-24) 0 0;
		border-top: 1px solid var(--line);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.item {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.words {
		color: var(--text);
	}
	.upnext:hover .words {
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	/* It leads somewhere, as a figure's card does. */
	.chevron {
		position: absolute;
		top: 14px;
		right: 0;
		display: grid;
		color: var(--faint);
	}
	.upnext:hover .chevron {
		color: var(--muted);
	}
</style>
