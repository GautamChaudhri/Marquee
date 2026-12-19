<script lang="ts">
	import { progressLine } from './evaluation';
	import type { EvaluationRun } from './evaluationRun.svelte.ts';

	/** The blind evaluation running now, in one line with its two links; nothing when none
	 *  runs. The page's panel and the popup show the same line. */
	let { run }: { run: EvaluationRun } = $props();
</script>

{#if run.current}
	<p class="running" role="status" data-testid="evaluation-progress">
		Evaluation {run.current.id} running: {progressLine(run.current)}
		{#if run.batch}<a href="/activity?job={run.batch.id}">View in Activity</a>{/if}
		<a href="/taste/evaluations/{run.current.id}">View results</a>
	</p>
{/if}

<style>
	.running {
		margin: 0;
		color: var(--muted);
		font-size: 13px;
		font-variant-numeric: tabular-nums;
	}
	a {
		margin-left: 6px;
		color: var(--gold-copy);
	}
</style>
