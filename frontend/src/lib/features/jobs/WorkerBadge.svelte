<script lang="ts">
	import { onMount } from 'svelte';
	import { badgeLine, workerView } from '#lib/features/jobs/activity.ts';
	import { poll } from '#lib/poll.ts';
	import { readWorker, worker } from '#lib/stores/worker.ts';
	import StatusDot from '#lib/ui/StatusDot.svelte';

	/** The top bar's worker badge on every page: the state's word in its colour, the jobs that
	 *  run and wait, and the open issues. It shows the shared read (`stores/worker.ts`), so on
	 *  the Activity page it changes when the page's panel does. */
	const EVERY_MS = 15_000;

	onMount(() => poll(readWorker, EVERY_MS));

	const view = $derived(workerView($worker.info, $worker.unreachable));
	const line = $derived(badgeLine(view));
</script>

<a class="badge" href="/activity" title={line.title} data-testid="worker-badge">
	<StatusDot inline quiet tone={view.tone} label={line.label} testid="worker-badge-dot" />
	<span class="label" aria-hidden="true">{line.label}</span>
	{#if line.detail}
		<span class="sep detail" aria-hidden="true">·</span>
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
		height: var(--control-h);
		padding: 0 var(--space-12);
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel);
		color: var(--muted);
		font-size: var(--fs-control);
		white-space: nowrap;
		min-width: 0;
	}
	.badge:hover {
		border-color: var(--faint);
		color: var(--text);
	}
	.detail,
	.sep {
		color: var(--faint);
	}
	.issues {
		color: var(--warn-copy);
	}
	/* No room for the counts beside the title: the tooltip and the name read aloud keep them. */
	@media (max-width: 1000px) {
		.detail {
			display: none;
		}
	}
	@media (max-width: 720px) {
		.label,
		.sep,
		.detail,
		.issues {
			display: none;
		}
		.badge {
			/* A circle as wide as the buttons beside it. */
			justify-content: center;
			width: var(--control-h);
			padding: 0;
		}
	}
</style>
