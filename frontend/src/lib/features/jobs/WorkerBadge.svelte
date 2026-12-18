<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { WorkerInfo } from '#lib/api/types.ts';
	import { badgeLine, workerView } from '#lib/features/jobs/activity.ts';
	import { poll } from '#lib/poll.ts';
	import StatusDot from '#lib/ui/StatusDot.svelte';

	/** The top bar's worker badge on every page: the state's word in its colour, the jobs that
	 *  run and wait, and the open issues. The Activity page uses the same rule. */
	const EVERY_MS = 15_000;

	let info = $state<WorkerInfo | null>(null);
	let unreachable = $state(false);

	onMount(() =>
		poll(async () => {
			const result = await call(api.GET('/api/worker'));
			unreachable = !result.ok;
			if (result.ok) info = result.data;
		}, EVERY_MS)
	);

	const view = $derived(workerView(info, unreachable));
	const line = $derived(badgeLine(view));
</script>

<a class="badge" href="/activity" title={line.title} data-testid="worker-badge">
	<StatusDot inline quiet tone={view.tone} label={line.label} testid="worker-badge-dot" />
	<span class="label" aria-hidden="true">{line.label}</span>
	{#if line.detail}
		<span class="sep" aria-hidden="true">·</span>
		<span class="detail" aria-hidden="true">{line.detail}</span>
	{/if}
	{#if view.issues > 0}
		<span class="sep" aria-hidden="true">·</span>
		<span class="issues" aria-hidden="true">Issues: {view.issues}</span>
	{/if}
	<span class="sr-only">{line.title}</span>
</a>

<style>
	.badge {
		display: flex;
		align-items: center;
		gap: 7px;
		height: 32px;
		padding: 0 10px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel);
		color: var(--muted);
		font-size: 12.5px;
		white-space: nowrap;
		min-width: 0;
	}
	.badge:hover {
		color: var(--text);
	}
	.detail,
	.sep {
		color: var(--faint);
	}
	.issues {
		color: var(--warn-copy);
	}
	@media (max-width: 720px) {
		.label,
		.sep,
		.detail,
		.issues {
			display: none;
		}
		.badge {
			padding: 0 11px;
		}
	}
</style>
