<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Evaluation, TasteStatus } from '#lib/api/types.ts';
	import { formatDay } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { chosenLine, gateRows, notCharted, stateLine, trendPoints } from './evaluation';
	import type { EvaluationRun } from './evaluationRun.svelte.ts';
	import OutcomeBar from './OutcomeBar.svelte';
	import RunningLine from './RunningLine.svelte';
	import TrendChart from './TrendChart.svelte';

	/** The newest blind evaluation in full: where every hand pick landed, why gates removed
	 *  some, the trend across evaluations, and the link to every result. */
	let {
		evaluation,
		run,
		onClose
	}: { evaluation: TasteStatus['evaluation']; run: EvaluationRun; onClose: () => void } = $props();

	const HOW =
		'Each movie is run again without its own poster in the profile. The result is where your ' +
		'poster ranked. Nothing in the library changes.';
	const COMPARABLE =
		'Evaluations made with different profiles or settings are not strictly comparable.';

	const latest = $derived(evaluation.latest);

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
	const skipped = $derived(notCharted(all ?? []));
	const gates = $derived(latest ? gateRows(latest.summary.seed.gated_by ?? {}) : []);
	const term = $derived(
		latest
			? `blind evaluation ${latest.id} · ${formatDay(latest.finished_at ?? latest.created_at)} · ${latest.scorer} scorer`
			: 'blind evaluation'
	);
</script>

<Modal label="Where your posters landed" {onClose} maxWidth="760px" testid="evaluation-dialog">
	<ModalHead label="Where your posters landed" {term} tip={HOW} {onClose} />
	<div class="body" data-testid="evaluation">
		<RunningLine {run} />

		{#if latest}
			<section>
				{#if stateLine(latest)}<p class="warn">{stateLine(latest)}</p>{/if}
				<OutcomeBar tally={latest.summary.seed} table />
				{#if gates.length > 0}
					<div class="gates">
						<span class="faint">Gate reasons</span>
						<ul data-testid="evaluation-gates">
							{#each gates as gate (gate.label)}
								<li class="chip" title={gate.term}>
									{gate.label}<span class="n">{gate.count}</span>
								</li>
							{/each}
						</ul>
					</div>
				{/if}
				{#if latest.summary.feedback.evaluated > 0}
					<p class="muted" data-testid="evaluation-feedback">
						Chosen in a review: {chosenLine(latest.summary.feedback)}
					</p>
				{/if}
			</section>

			<section class="across">
				<div class="heading">
					<h3>Across evaluations</h3>
					<InfoTip label="About comparing evaluations" text={COMPARABLE} span />
				</div>
				{#if error}
					<Notice tone="bad" message="The earlier evaluations could not be loaded. {error}">
						{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
					</Notice>
				{:else if all === null}
					<Notice tone="loading" message="Loading the earlier evaluations…" />
				{:else}
					<TrendChart {points} />
					{#if skipped.length > 0}
						<p class="faint" data-testid="not-charted">
							Not charted:
							{#each skipped as item, i (item.id)}{i > 0 ? ', ' : ''}<a
									href="/taste/evaluations/{item.id}">{item.text}</a
								>{/each}
						</p>
					{/if}
				{/if}
			</section>

			<a class="all" href="/taste/evaluations/{latest.id}"
				>All {latest.summary.all.evaluated} results</a
			>
		{:else if !run.current}
			<Notice message="No blind evaluation yet" />
		{/if}
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 28px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: 12px;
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
	.muted {
		color: var(--muted);
	}
	.faint {
		color: var(--faint);
		font-size: 12.5px;
	}
	.warn {
		color: var(--warn-copy);
	}
	a {
		color: var(--gold-copy);
	}
	.gates {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
		margin-top: 4px;
	}
	.gates ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: 28px;
		padding: 0 12px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		color: var(--text);
		font-size: 12.5px;
		cursor: default;
	}
	/* A gate reason is an outcome too: it carries the gate's colour. */
	.chip::before {
		content: '';
		width: 8px;
		height: 8px;
		border-radius: 2px;
		background: var(--land-gated);
	}
	.n {
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.across {
		position: relative;
	}
	.heading {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.all {
		align-self: flex-start;
	}
</style>
