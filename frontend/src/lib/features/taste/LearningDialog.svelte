<script lang="ts">
	import type { Residual } from '#lib/api/types.ts';
	import { featureLabel } from '#lib/features/review/score.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import { residualLines } from './evaluation';

	/** The residual: in use or not and why, how far along its evidence is, its last training,
	 *  and, behind Details, what it leans on. No button turns it on or off: SCORER=weighted
	 *  does, and the state line says so. */
	let { residual, onClose }: { residual: Residual; onClose: () => void } = $props();

	const lines = $derived(residualLines(residual));
	const last = $derived(residual.last_training);
</script>

<Modal label="Learning from your answers" {onClose} maxWidth="620px" testid="learning-dialog">
	<ModalHead label="Learning from your answers" term="residual" {onClose} />
	<div class="body" data-testid="residual">
		<p class="state" data-testid="residual-state">{lines.state}</p>

		<div class="bars">
			<div class="bar">
				<div class="barline">
					<span>Movies with answers</span>
					<span class="num">{residual.subjects} of {residual.min_subjects}</span>
				</div>
				<ProgressBar
					value={residual.min_subjects > 0 ? residual.subjects / residual.min_subjects : 1}
					label="Movies with answers"
				/>
			</div>
			<div class="bar">
				<div class="barline">
					<span>Pairs of posters compared</span>
					<span class="num">{residual.pairs} of {residual.min_pairs}</span>
				</div>
				<ProgressBar
					value={residual.min_pairs > 0 ? residual.pairs / residual.min_pairs : 1}
					label="Pairs of posters compared"
				/>
			</div>
		</div>

		{#each lines.details as line (line)}
			<p class="line">{line}</p>
			{#if last && /^(Last training|Trained in training) /.test(line)}
				<p class="when" data-testid="last-training">
					Trained <time datetime={last.at} title={formatWhen(last.at)}>{formatDay(last.at)}</time>
				</p>
			{/if}
		{/each}

		{#if lines.features.length > 0}
			<details>
				<summary>Details</summary>
				<p class="line">What it leans on</p>
				<ul class="features" data-testid="residual-features">
					{#each lines.features as feature (feature.name)}
						<li>
							<span class="pair">
								<span class="name">{featureLabel(feature.name)}</span>
								<code>{feature.name}</code>
							</span>
							<span class:up={feature.weight > 0} class:down={feature.weight < 0}>
								{feature.weight > 0 ? 'more is better' : 'less is better'}
							</span>
							<span class="weight">{feature.weight.toFixed(2)}</span>
						</li>
					{/each}
				</ul>
			</details>
		{/if}

		<p class="about">
			A small correction learned from your answers, added on top of the normal score, and switched
			on only once it proves better on movies it has not seen.
		</p>
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 16px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	p {
		margin: 0;
	}
	.state {
		color: var(--text);
		font-size: 14px;
	}
	.line {
		color: var(--muted);
	}
	.when {
		margin-top: -10px;
		color: var(--faint);
		font-size: 12.5px;
	}
	.bars {
		display: flex;
		flex-direction: column;
		gap: 16px;
		padding: 4px 0;
	}
	.bar {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.barline {
		display: flex;
		justify-content: space-between;
		gap: 12px;
		color: var(--muted);
	}
	.num {
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
	summary {
		cursor: pointer;
		color: var(--gold-copy);
		width: max-content;
	}
	details[open] summary {
		margin-bottom: 12px;
	}
	.features {
		list-style: none;
		margin: 10px 0 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.features li {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto 48px;
		align-items: baseline;
		gap: 14px;
	}
	.pair {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	code {
		font-family: var(--font-mono);
		font-size: 11.5px;
		color: var(--faint);
	}
	.weight {
		text-align: right;
		font-variant-numeric: tabular-nums;
		color: var(--muted);
	}
	.up {
		color: var(--good);
	}
	.down {
		color: var(--low);
	}
	.about {
		color: var(--faint);
		font-size: 12.5px;
		padding-top: 6px;
		border-top: 1px solid var(--line);
	}
</style>
