<script lang="ts">
	import type { Residual } from '#lib/api/types.ts';
	import { featureLabel } from '#lib/features/review/score.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import { residualAccuracy, residualBadge, residualFeatures, residualWhy } from './evaluation';

	/** The residual: one badge for its state with the API's reason beneath, how far along its
	 *  evidence is, how much better it agrees with the owner on held-out movies, and what it
	 *  leans on. No button turns it on or off: SCORER=weighted does. */
	let { residual, onClose }: { residual: Residual; onClose: () => void } = $props();

	const ABOUT =
		'Score adjustment learned from your answers. Activated only when it improves accuracy on ' +
		'held-out movies.';

	const badge = $derived(residualBadge(residual));
	const why = $derived(residualWhy(residual));
	const accuracy = $derived(residualAccuracy(residual));
	const features = $derived(residualFeatures(residual));
	const largest = $derived(Math.max(...features.map((f) => Math.abs(f.weight)), 1e-9));
	const last = $derived(residual.last_training);
</script>

{#snippet progress(label: string, have: number, need: number)}
	<div class="progress">
		<div class="barline">
			<span>{label}: <span class="num">{have} of {need}</span></span>
		</div>
		<ProgressBar value={need > 0 ? have / need : 1} {label} />
	</div>
{/snippet}

<Modal label="Learned correction" {onClose} maxWidth="640px" testid="learning-dialog">
	<ModalHead label="Learned correction" term="residual" tip={ABOUT} {onClose} />
	<div class="body" data-testid="residual">
		<div class="state">
			<div class="badge">
				<Badge tone={badge.tone} testid="residual-state">{badge.label}</Badge>
				{#if last}
					<span class="training" data-testid="last-training">
						Training {last.id} ·
						<time datetime={last.at} title={formatWhen(last.at)}>{formatDay(last.at)}</time>
					</span>
				{/if}
			</div>
			{#if why}<p class="why" data-testid="residual-why">{why}</p>{/if}
			{#if badge.label === 'Off'}
				<p class="why">
					<a class="settings-link" href="/settings?tab=engine">Change in Settings → Engine</a>
				</p>
			{/if}
		</div>

		{#if residual.in_use}
			<!-- In use, the minimums were met long ago: the counts alone say how much it learned from. -->
			<dl class="counts" data-testid="residual-counts">
				<div>
					<dt>Movies with answers:</dt>
					<dd class="num">{residual.subjects}</dd>
				</div>
				<div>
					<dt>Poster pairs compared:</dt>
					<dd class="num">{residual.pairs}</dd>
				</div>
			</dl>
		{:else}
			<div class="bars">
				{@render progress('Movies with answers', residual.subjects, residual.min_subjects)}
				{@render progress('Poster pairs compared', residual.pairs, residual.min_pairs)}
			</div>
		{/if}

		{#if accuracy}
			<section data-testid="residual-accuracy">
				<h3>
					Agreement with your order, {accuracy.heldOut}
					{accuracy.heldOut === 1 ? 'held-out movie' : 'held-out movies'}
				</h3>
				<div class="compare">
					{#each [{ label: 'Without', value: accuracy.without, tone: 'neutral' }, { label: 'With', value: accuracy.with, tone: 'good' }] as row (row.label)}
						<span class="name">{row.label}</span>
						<span class="track"
							><span class="fill {row.tone}" style:width="{Math.max(0, Math.min(100, row.value))}%"
							></span></span
						>
						<span class="num">{row.value}%</span>
					{/each}
				</div>
			</section>
		{/if}

		{#if features.length > 0}
			<section>
				<h3>Top weights</h3>
				<ul class="features" data-testid="residual-features">
					{#each features as feature (feature.name)}
						{@const size = (Math.abs(feature.weight) / largest) * 50}
						<li title={feature.name}>
							<span class="name">{featureLabel(feature.name)}</span>
							<span class="axis" aria-hidden="true">
								<span
									class="lean"
									class:up={feature.weight > 0}
									class:down={feature.weight < 0}
									style:width="{size}%"
									style:left={feature.weight > 0 ? '50%' : `${50 - size}%`}
								></span>
							</span>
							<span class="num">{feature.weight > 0 ? '+' : ''}{feature.weight.toFixed(2)}</span>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 24px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	p {
		margin: 0;
	}
	.state {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.badge {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
	}
	.training {
		color: var(--muted);
		font-size: 13px;
	}
	.why {
		color: var(--muted);
		line-height: 1.5;
	}
	.settings-link {
		color: var(--gold-copy);
	}
	.bars {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 16px 28px;
	}
	.counts {
		display: flex;
		flex-wrap: wrap;
		gap: 8px 28px;
		margin: 0;
		color: var(--muted);
	}
	.counts div {
		display: flex;
		gap: 6px;
	}
	.counts dd {
		margin: 0;
	}
	.progress {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.barline {
		color: var(--muted);
	}
	.num {
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	h3 {
		margin: 0;
		font-size: 12.5px;
		font-weight: 500;
		color: var(--muted);
	}
	.compare {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr) 44px;
		align-items: center;
		gap: 10px 14px;
	}
	.compare .num,
	.features .num {
		text-align: right;
	}
	.track {
		height: 8px;
		border-radius: var(--radius-pill);
		background: var(--panel2);
		overflow: hidden;
	}
	.fill {
		display: block;
		height: 100%;
		border-radius: inherit;
	}
	.fill.neutral {
		background: var(--faint);
	}
	.fill.good {
		background: var(--good);
	}
	.features {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.features li {
		display: grid;
		grid-template-columns: minmax(0, 11rem) minmax(0, 1fr) 52px;
		align-items: center;
		gap: 14px;
	}
	.name {
		color: var(--text);
		overflow-wrap: anywhere;
	}
	/* A bar from a centre line: right for more is better, left for less is better. */
	.axis {
		position: relative;
		height: 10px;
		background: linear-gradient(var(--line2), var(--line2)) center / 1px 100% no-repeat;
	}
	.lean {
		position: absolute;
		top: 1px;
		bottom: 1px;
		border-radius: 2px;
	}
	.lean.up {
		background: var(--good);
	}
	.lean.down {
		background: var(--low);
	}
	@media (max-width: 560px) {
		.bars {
			grid-template-columns: minmax(0, 1fr);
		}
		.features li {
			grid-template-columns: minmax(0, 8rem) minmax(0, 1fr) 48px;
		}
	}
</style>
