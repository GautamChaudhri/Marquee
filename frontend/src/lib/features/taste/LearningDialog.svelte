<script lang="ts">
	import type { Residual } from '#lib/api/types.ts';
	import { featureLabel } from '#lib/features/review/score.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import FactList from '#lib/ui/FactList.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { residualAccuracy, residualBadge, residualFeatures, residualWhy } from './evaluation';

	/** The residual: one badge for its state with the API's reason beneath, how far along its
	 *  evidence is, how much better it agrees with the owner on held-out movies, and what it
	 *  leans on. No button turns it on or off: SCORER=weighted does. */
	let { residual, onClose }: { residual: Residual; onClose: () => void } = $props();

	const ABOUT =
		'Score correction learned from your answers. In use only when it improves accuracy on ' +
		'held-out movies.';

	const badge = $derived(residualBadge(residual));
	const why = $derived(residualWhy(residual));
	const accuracy = $derived(residualAccuracy(residual));
	const features = $derived(residualFeatures(residual));
	const largest = $derived(Math.max(...features.map((f) => Math.abs(f.weight)), 1e-9));
	const last = $derived(residual.last_training);

	/** A weight with its sign, a real minus among them: "+0.12", "−0.04". */
	function signed(weight: number): string {
		return `${weight > 0 ? '+' : weight < 0 ? '−' : ''}${Math.abs(weight).toFixed(2)}`;
	}
</script>

{#snippet progress(label: string, have: number, need: number)}
	<div class="progress">
		<span>{label}: <span class="num">{have} of {need}</span></span>
		<ProgressBar value={need > 0 ? have / need : 1} {label} />
	</div>
{/snippet}

<Modal label="Learned correction" {onClose} maxWidth="620px" testid="learning-dialog">
	{#snippet head()}
		<ModalHead label="Learned correction" term="residual" tip={ABOUT} {onClose} />
	{/snippet}
	<div class="body" data-testid="residual">
		<div class="state">
			<div class="badge">
				<Badge tone={badge.tone} testid="residual-state">{badge.label}</Badge>
				{#if last}
					<span data-testid="last-training">
						Last training: {last.id} ·
						<time datetime={last.at} title={formatWhen(last.at)}>{formatDay(last.at)}</time>
					</span>
				{/if}
			</div>
			{#if why}<p data-testid="residual-why">{why}</p>{/if}
			{#if badge.label === 'Off'}
				<p><TextLink href="/settings?tab=engine">View in Settings</TextLink></p>
			{/if}
		</div>

		{#if residual.in_use}
			<!-- In use, the minimums were met long ago: the counts alone say how much it learned from. -->
			<FactList
				testid="residual-counts"
				facts={[
					{ label: 'Movies with answers', value: residual.subjects },
					{ label: 'Poster pairs compared', value: residual.pairs }
				]}
			/>
		{:else}
			<div class="bars">
				{@render progress('Movies with answers', residual.subjects, residual.min_subjects)}
				{@render progress('Poster pairs compared', residual.pairs, residual.min_pairs)}
			</div>
		{/if}

		{#if accuracy}
			<section data-testid="residual-accuracy">
				<GroupHeading as="h3" title="Accuracy · Held-out movies: {accuracy.heldOut}" />
				<div class="compare">
					{#each [{ label: 'Without correction', value: accuracy.without, tone: 'neutral' }, { label: 'With correction', value: accuracy.with, tone: 'good' }] as row (row.label)}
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
				<GroupHeading as="h3" title="Top weights" />
				<ul data-testid="residual-features">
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
							<span class="num">{signed(feature.weight)}</span>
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
		gap: var(--space-20);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
	}
	.state {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.badge {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-12);
	}
	.bars {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-16) var(--space-24);
	}
	.progress {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.num {
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
	}
	.compare,
	ul {
		display: grid;
		grid-template-columns: fit-content(40%) minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-8) var(--space-12);
	}
	.compare .num,
	li .num {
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
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		grid-column: 1 / -1;
		display: grid;
		grid-template-columns: subgrid;
		align-items: center;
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
		border-radius: calc(var(--radius-xs) / 2);
	}
	.lean.up {
		background: var(--good);
	}
	.lean.down {
		background: var(--low);
	}
	@media (max-width: 480px) {
		.bars {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
