<script lang="ts">
	import TextLink from '#lib/ui/TextLink.svelte';
	import { progressLine } from './evaluation';
	import type { EvaluationRun } from './evaluationRun.svelte.ts';

	/** The blind evaluation running now, in one line with its two links; nothing when none
	 *  runs. The page's panel and the popup show the same line. */
	let { run }: { run: EvaluationRun } = $props();
</script>

{#if run.current}
	<p role="status" data-testid="evaluation-progress">
		Blind evaluation {run.current.id} · {progressLine(run.current)}
		{#if run.batch}<TextLink inline href="/activity?job={run.batch.id}">View in Activity</TextLink
			>{/if}
		<TextLink inline href="/taste/evaluations/{run.current.id}">View results</TextLink>
	</p>
{/if}

<style>
	p {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4) var(--space-12);
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
	}
</style>
