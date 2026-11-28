<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Evaluation, TasteStatus } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		compareLine,
		gateRows,
		headline,
		outcomeSegments,
		percentOf,
		progressLine,
		stateLine,
		trendPoints
	} from './evaluation';
	import type { EvaluationRun } from './evaluationRun.svelte.ts';
	import TrendChart from './TrendChart.svelte';

	/** The blind evaluation in full: the headline sentence, the trend across evaluations, the
	 *  breakdown, why gates removed posters, how it is measured, and the earlier ones. */
	let {
		evaluation,
		run,
		onClose
	}: { evaluation: TasteStatus['evaluation']; run: EvaluationRun; onClose: () => void } = $props();

	const latest = $derived(evaluation.latest);
	const current = $derived(run.current);

	let all = $state<Evaluation[] | null>(null);
	let error = $state<string | null>(null);

	async function load() {
		error = null;
		const result = await call(
			api.GET('/api/taste/evaluations', { params: { query: { page_size: 100 } } })
		);
		if (!result.ok) {
			error = result.message;
			return;
		}
		all = result.data.items;
	}

	onMount(() => {
		void load();
	});

	const points = $derived(trendPoints(all ?? []));
	const earlier = $derived(
		(all ?? []).filter((item) => item.id !== latest?.id && item.state !== 'running')
	);
	const segments = $derived(latest ? outcomeSegments(latest.summary.seed) : []);
	const gates = $derived(latest ? gateRows(latest.summary.seed.gated_by ?? {}) : []);
</script>

<Modal label="Where your posters landed" {onClose} maxWidth="760px" testid="evaluation-dialog">
	<ModalHead label="Where your posters landed" term="blind evaluation" {onClose} />
	<div class="body" data-testid="evaluation">
		{#if current}
			<p class="progress" role="status" data-testid="evaluation-progress">
				Evaluation {current.id} is running: {progressLine(current)}
				{#if run.batch}<a href="/activity?job={run.batch.id}">Activity</a>{/if}
				<a href="/taste/evaluations/{current.id}">Results so far</a>
			</p>
		{/if}

		{#if latest}
			<section class="lead">
				<p class="headline" data-testid="evaluation-headline">{headline(latest.summary.seed)}</p>
				{#if latest.summary.feedback.evaluated > 0}
					<p class="line">
						Posters you chose from Marquee’s top picks are counted apart: {latest.summary.feedback
							.same_design} of {latest.summary.feedback.evaluated} were the blind top pick’s design.
					</p>
				{/if}
				{#if stateLine(latest)}<p class="line warn">{stateLine(latest)}</p>{/if}
				<details>
					<summary>Details</summary>
					<p class="line">
						Evaluation {latest.id}, {formatWhen(latest.finished_at ?? latest.created_at)}, ranked by
						the {latest.scorer} scorer.
					</p>
				</details>
			</section>

			<section>
				<h3>Across evaluations</h3>
				{#if error}
					<Notice tone="bad" message="The earlier evaluations could not be loaded. {error}">
						{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
					</Notice>
				{:else if all === null}
					<Notice tone="loading" message="Loading the earlier evaluations…" />
				{:else}
					<TrendChart {points} />
					<p class="aside">
						Evaluations made with different profiles or settings are not strictly comparable.
					</p>
				{/if}
			</section>

			<section>
				<h3>The breakdown</h3>
				<table class="rows" data-testid="evaluation-breakdown">
					<tbody>
						{#each segments as segment (segment.key)}
							<tr>
								<th scope="row">{segment.label}</th>
								<td>{segment.count}</td>
								<td class="pct">{percentOf(segment.count, latest.summary.seed.evaluated) ?? 0}%</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</section>

			{#if gates.length > 0}
				<section>
					<h3>Why a gate removed posters</h3>
					<ul class="gates" data-testid="evaluation-gates">
						{#each gates as gate (gate.label)}
							<li>
								<LabelTerm label={gate.label} term={gate.term} size="sm" />
								<span class="num">{gate.count}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}
		{:else if !current}
			<Notice message="No blind evaluation yet." />
		{/if}

		<section>
			<h3>How this is measured</h3>
			<p class="line">
				Each movie is run again without its own poster in the profile, and Marquee looks for your
				poster among what it would have picked from. It changes nothing in your library.
			</p>
		</section>

		{#if latest || earlier.length > 0}
			<section class="links">
				{#if latest}<a href="/taste/evaluations/{latest.id}">See every poster</a>{/if}
				{#if earlier.length > 0}
					<h3>Earlier evaluations</h3>
					<ul class="earlier" data-testid="evaluation-earlier">
						{#each earlier as item (item.id)}
							<li
								data-testid={item.id === evaluation.previous?.id
									? 'evaluation-previous'
									: undefined}
							>
								<a href="/taste/evaluations/{item.id}">{compareLine(item)}</a>
								{#if stateLine(item)}<span class="warn">{stateLine(item)}</span>{/if}
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/if}

		<div class="actions">
			<Button busy={run.busy} disabled={current !== null} onclick={() => (run.confirming = true)}
				>Run a blind evaluation</Button
			>
			{#if run.note}<span class="line" role="status">{run.note}</span>{/if}
		</div>
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 26px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	p {
		margin: 0;
	}
	h3 {
		margin: 0;
		font-size: 12.5px;
		font-weight: 500;
		color: var(--muted);
	}
	.headline {
		font-size: 14.5px;
		line-height: 1.5;
	}
	.line {
		color: var(--muted);
	}
	.warn {
		color: var(--warn-copy);
	}
	.aside {
		color: var(--faint);
		font-size: 12.5px;
	}
	.progress {
		color: var(--muted);
	}
	a,
	summary {
		color: var(--gold-copy);
	}
	.progress a {
		margin-left: 6px;
	}
	summary {
		cursor: pointer;
		width: max-content;
	}
	details[open] summary {
		margin-bottom: 8px;
	}
	.rows {
		border-collapse: collapse;
		width: 100%;
		font-variant-numeric: tabular-nums;
	}
	.rows th,
	.rows td {
		padding: 8px 0;
		border-bottom: 1px solid var(--line);
		text-align: left;
		font-weight: 400;
	}
	.rows td {
		text-align: right;
		width: 70px;
	}
	.rows .pct {
		color: var(--muted);
	}
	.gates,
	.earlier {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.gates li {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 14px;
	}
	.num {
		font-variant-numeric: tabular-nums;
	}
	.earlier li {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.links {
		gap: 14px;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px 14px;
		padding-top: 4px;
	}
</style>
