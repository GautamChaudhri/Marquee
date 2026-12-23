<script lang="ts">
	import TextLink from '#lib/ui/TextLink.svelte';
	import { breakdown, FAMILIES, SHORT_LIST, shownRows, signed, type ScorePart } from './score';

	/** One poster's score part by part, the largest first: what each part added (the number)
	 *  and a bar as long as that against the largest part. The largest eight show until
	 *  "Show all" opens the rest. */
	let { parts }: { parts: readonly ScorePart[] | null | undefined } = $props();
	const uid = $props.id();

	const rows = $derived(breakdown(parts));
	const families = $derived(FAMILIES.filter((f) => rows.some((row) => row.family === f.key)));
	/** Closed again whenever the parts change: another poster previewed, another variant shown. */
	let open = $derived.by(() => {
		void parts;
		return false;
	});
	const shown = $derived(shownRows(rows, open));
</script>

{#if rows.length === 0}
	<p class="none" data-testid="score-breakdown-none">No score breakdown</p>
{:else}
	<ul class="legend" aria-label="Score categories">
		{#each families as family (family.key)}
			<li title={family.about}><span class="swatch {family.key}"></span>{family.label}</li>
		{/each}
	</ul>
	<table class="rows" id="{uid}-rows" data-testid="score-breakdown">
		<thead class="sr-only">
			<tr><th>Part</th><th>Relative share</th><th>Contribution</th></tr>
		</thead>
		<tbody>
			{#each shown as row (row.feature)}
				<tr>
					<th scope="row">{row.label}</th>
					<td class="track">
						<span class="meter" aria-hidden="true" data-testid="score-track">
							{#if row.width > 0}
								<span
									class="fill {row.family}"
									style:width="{(row.width * 100).toFixed(1)}%"
									data-testid="score-fill"
								></span>
							{/if}
						</span>
					</td>
					<td class="amount" class:minus={row.contribution < 0}>{signed(row.contribution)}</td>
				</tr>
			{/each}
		</tbody>
	</table>
	{#if rows.length > SHORT_LIST}
		<p class="more">
			<TextLink
				aria-expanded={open}
				aria-controls="{uid}-rows"
				data-testid="score-breakdown-more"
				onclick={() => (open = !open)}>{open ? 'Show fewer' : `Show all ${rows.length}`}</TextLink
			>
		</p>
	{/if}
{/if}

<style>
	.none {
		margin: 0;
		font-size: var(--fs-control);
		color: var(--muted);
	}
	.legend {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4) var(--space-12);
		font-size: var(--fs-label);
		color: var(--muted);
	}
	.legend li {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
	}
	.swatch {
		width: 9px;
		height: 9px;
		border-radius: calc(var(--radius-xs) / 2);
	}
	.rows {
		width: 100%;
		border-collapse: collapse;
		font-size: var(--fs-control);
	}
	th,
	td {
		padding: 3px 0;
		text-align: left;
		font-weight: 400;
	}
	th {
		color: var(--muted);
		white-space: nowrap;
		padding-right: 10px;
		width: 1%;
	}
	.track {
		width: 100%;
	}
	.meter {
		display: block;
		height: 6px;
		border-radius: var(--radius-pill);
		background: var(--panel2);
		overflow: hidden;
	}
	.fill {
		display: block;
		height: 100%;
		border-radius: var(--radius-pill);
	}
	.amount {
		padding-left: 10px;
		text-align: right;
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.amount.minus {
		color: var(--bad);
	}
	.more {
		margin: 0;
		font-size: var(--fs-control);
	}
	.taste {
		background: var(--gold);
	}
	.look {
		background: var(--info);
	}
	.content {
		background: var(--teal);
	}
	.source {
		background: var(--purple);
	}
	.residual {
		background: var(--magenta);
	}
	.other {
		background: var(--faint);
	}
</style>
