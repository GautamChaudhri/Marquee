<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Evaluation, TasteStatus } from '#lib/api/types.ts';
	import { formatDay } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import {
		chosenLine,
		gateRows,
		notCharted,
		scorerName,
		stateLine,
		trendPoints
	} from './evaluation';
	import type { EvaluationRun } from './evaluationRun.svelte.ts';
	import OutcomeBar from './OutcomeBar.svelte';
	import RunningLine from './RunningLine.svelte';
	import TrendChart from './TrendChart.svelte';

	/** The newest blind evaluation in full: where every library poster placed, why some
	 *  were rejected, the trend across evaluations, and the link to every result. */
	let {
		evaluation,
		run,
		onClose
	}: { evaluation: TasteStatus['evaluation']; run: EvaluationRun; onClose: () => void } = $props();

	const HOW =
		'Each movie is run again without its own poster in the profile. Placement is the rank your ' +
		'poster received. Library files are not changed.';
	const COMPARABLE = 'Evaluations are comparable only with the same profile and settings.';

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
			? `Evaluation ${latest.id} · ${formatDay(latest.finished_at ?? latest.created_at)} · Scorer: ${scorerName(latest)}`
			: undefined
	);
</script>

{#snippet heading()}
	<ModalHead label="Placement of your posters" {term} tip={HOW} {onClose} />
{/snippet}
{#snippet results()}
	{#if latest}
		<Button href="/taste/evaluations/{latest.id}">All {latest.summary.all.evaluated} results</Button
		>
	{/if}
{/snippet}

<Modal
	label="Placement of your posters"
	{onClose}
	maxWidth="760px"
	testid="evaluation-dialog"
	head={heading}
	foot={latest ? results : undefined}
>
	<div class="body" data-testid="evaluation">
		<RunningLine {run} />

		{#if latest}
			<section>
				{#if stateLine(latest)}<Note tone="warn">{stateLine(latest)}</Note>{/if}
				<OutcomeBar tally={latest.summary.seed} table />
				{#if gates.length > 0}
					<div class="gates">
						<span>Rejection reasons</span>
						<ul data-testid="evaluation-gates">
							{#each gates as gate (gate.label)}
								<li>
									<Badge token="--land-gated" title={gate.term}
										>{gate.label}<span class="n">{gate.count}</span></Badge
									>
								</li>
							{/each}
						</ul>
					</div>
				{/if}
				{#if latest.summary.feedback.evaluated > 0}
					<p data-testid="evaluation-feedback">{chosenLine(latest.summary.feedback)}</p>
				{/if}
			</section>

			<section class="trend">
				<div class="heading">
					<div class="title"><GroupHeading title="Trend" as="h3" /></div>
					<InfoTip label="About comparing evaluations" text={COMPARABLE} span />
				</div>
				{#if error}
					<Notice plain tone="bad" message="Failed to load: {error}" onRetry={load} />
				{:else if all === null}
					<Notice plain tone="loading" message="Loading…" />
				{:else}
					<TrendChart {points} />
					{#if skipped.length > 0}
						<p data-testid="not-charted">
							Not charted:
							{#each skipped as item, i (item.id)}{i > 0 ? ', ' : ''}<TextLink
									inline
									href="/taste/evaluations/{item.id}">{item.text}</TextLink
								>{/each}
						</p>
					{/if}
				{/if}
			</section>
		{:else if !run.current}
			<Notice plain message="No blind evaluations" />
		{/if}
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-24);
		font-size: var(--fs-control);
	}
	section {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
	}
	p {
		margin: 0;
		color: var(--muted);
	}
	.gates {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-8) var(--space-12);
		color: var(--muted);
	}
	ul {
		list-style: none;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
	}
	.n {
		color: var(--muted-strong);
		font-variant-numeric: tabular-nums;
	}
	/* The heading's "i" opens its bubble across the section. */
	.trend {
		position: relative;
	}
	.heading {
		display: flex;
		align-items: center;
		gap: var(--space-8);
	}
	.title {
		flex: 1;
	}
</style>
