<script lang="ts">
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
	<p class="none" data-testid="score-breakdown-none">
		This run kept no score breakdown, so only the score itself is known.
	</p>
{:else}
	<ul class="legend" aria-label="What the colours mean">
		{#each families as family (family.key)}
			<li title={family.about}><span class="swatch {family.key}"></span>{family.label}</li>
		{/each}
	</ul>
	<table class="rows" id="{uid}-rows" data-testid="score-breakdown">
		<thead class="sr-only">
			<tr><th>Part</th><th>Against the largest part</th><th>Added to the score</th></tr>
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
		<button
			type="button"
			class="more"
			aria-expanded={open}
			aria-controls="{uid}-rows"
			data-testid="score-breakdown-more"
			onclick={() => (open = !open)}
		>
			{open ? 'Show fewer' : `Show all ${rows.length}`}
		</button>
	{/if}
{/if}

<style>
	.none {
		margin: 0;
		font-size: 12.5px;
		color: var(--muted);
	}
	.legend {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 4px 12px;
		font-size: 11.5px;
		color: var(--muted);
	}
	.legend li {
		display: inline-flex;
		align-items: center;
		gap: 5px;
	}
	.swatch {
		width: 9px;
		height: 9px;
		border-radius: 2px;
	}
	.rows {
		width: 100%;
		border-collapse: collapse;
		font-size: 12.5px;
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
		border-radius: 3px;
		background: var(--panel2);
		overflow: hidden;
	}
	.fill {
		display: block;
		height: 100%;
		border-radius: 3px;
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
	/* A small text button under the list, not a second action beside the page's own. */
	.more {
		align-self: flex-start;
		margin: 2px 0 0;
		padding: 2px 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font-size: 12px;
	}
	.more:hover {
		text-decoration: underline;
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
