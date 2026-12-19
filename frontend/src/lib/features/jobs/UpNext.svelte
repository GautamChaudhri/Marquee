<script lang="ts">
	import type { ScheduleState } from '#lib/api/types.ts';
	import Icon from '#lib/ui/Icon.svelte';
	import { formatSeconds } from './activity';
	import { kindIcon, kindLabel } from './jobs';

	/** When each schedule is next due, as chips in one link to the Automation settings. */
	let { schedules, now }: { schedules: ScheduleState[]; now: number } = $props();

	function until(schedule: ScheduleState): string {
		if (schedule.interval <= 0 || !schedule.next_due_at) return 'Off';
		const seconds = (new Date(schedule.next_due_at).getTime() - now) / 1000;
		if (seconds <= 60) return 'Due now';
		// Minutes are enough here: "5 h 39 min", "12 min".
		return formatSeconds(Math.round(seconds / 60) * 60);
	}
</script>

<a class="upnext" href="/settings?tab=automation" data-testid="up-next">
	<span class="label">Up next</span>
	{#each schedules as schedule (schedule.name)}
		<span class="chip" data-testid="up-next-{schedule.name}">
			<Icon name={kindIcon(schedule.name)} size={13} />
			{kindLabel(schedule.name)} · {until(schedule)}
		</span>
	{/each}
</a>

<style>
	.upnext {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
		color: var(--muted);
		font-size: 12.5px;
		width: fit-content;
		max-width: 100%;
	}
	.label {
		margin-right: 2px;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 4px 10px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		color: var(--text);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.upnext:hover .chip {
		border-color: var(--faint);
	}
</style>
