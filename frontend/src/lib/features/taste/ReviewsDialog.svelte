<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import { agreementRows, apartRows } from './taste';

	/** Agreement: how often the owner's answer kept the top pick, over blind runs only, as two
	 *  figures; the reviews counted apart, one row a group; by month, and by profile behind
	 *  Details. */
	let { agreement, onClose }: { agreement: TasteStatus['agreement']; onClose: () => void } =
		$props();

	const ABOUT =
		'Counted over blind runs only: runs made while the movie had no liked poster in the profile.';

	const blind = $derived(agreement.blind);
	const apart = $derived(apartRows(agreement));
	const months = $derived(agreementRows(agreement.by_month).reverse());
	const profiles = $derived(agreementRows(agreement.by_profile));
</script>

{#snippet table(rows: ReturnType<typeof agreementRows>, first: string, testid: string)}
	<table data-testid={testid}>
		<thead>
			<tr
				><th scope="col">{first}</th><th scope="col">Reviews</th><th scope="col">Top pick kept</th
				><th scope="col">Choice in top three</th></tr
			>
		</thead>
		<tbody>
			{#each rows as row (row.key)}
				<tr
					><th scope="row">{row.key}</th><td>{row.reviewed}</td><td>{row.agreed}</td><td
						>{row.top3}</td
					></tr
				>
			{/each}
		</tbody>
	</table>
{/snippet}

<Modal label="Your reviews" {onClose} maxWidth="620px" testid="reviews-dialog">
	<ModalHead label="Your reviews" term="agreement" tip={ABOUT} {onClose} />
	<div class="body" data-testid="agreement">
		{#if blind.reviewed === 0}
			<p class="none">No blind reviews</p>
		{:else}
			<div class="figures">
				<div class="figure" data-testid="agreement-kept">
					<span class="label">Top pick kept</span>
					<span class="value"
						>{blind.agreed}
						<span class="of">of {blind.reviewed}</span
						>{#if blind.percent !== null && blind.percent !== undefined}<span class="pct"
								>{Math.round(blind.percent)}%</span
							>{/if}</span
					>
				</div>
				<div class="figure" data-testid="agreement-top3">
					<span class="label">Choice in top three</span>
					<span class="value">{blind.top3} <span class="of">of {blind.reviewed}</span></span>
				</div>
			</div>
		{/if}
		{#if apart.length > 0}
			<ul class="apart" data-testid="agreement-apart">
				{#each apart as row (row)}<li>{row}</li>{/each}
			</ul>
		{/if}
		{#if months.length > 0}
			<section>
				<h3>By month</h3>
				{@render table(months, 'Month', 'agreement-by-month')}
			</section>
		{/if}
		{#if profiles.length > 0}
			<details>
				<summary>Details</summary>
				<h3>By profile</h3>
				{@render table(profiles, 'Profile', 'agreement-by-profile')}
			</details>
		{/if}
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 22px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	p {
		margin: 0;
	}
	.none {
		color: var(--muted);
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 16px;
	}
	.figure {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px 16px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
	}
	.label {
		color: var(--muted);
		font-size: 13px;
	}
	.value {
		font-size: 26px;
		font-weight: 600;
		line-height: 1;
		font-variant-numeric: tabular-nums;
	}
	.of {
		color: var(--muted);
		font-size: 13px;
		font-weight: 400;
	}
	.pct {
		margin-left: 10px;
		color: var(--good);
		font-size: 15px;
	}
	.apart {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
		color: var(--muted);
	}
	summary {
		cursor: pointer;
		width: max-content;
		color: var(--gold-copy);
	}
	details[open] summary {
		margin-bottom: 14px;
	}
	h3 {
		margin: 0 0 10px;
		font-size: 12.5px;
		font-weight: 500;
		color: var(--muted);
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-variant-numeric: tabular-nums;
	}
	th,
	td {
		padding: 8px 10px 8px 0;
		text-align: left;
		border-bottom: 1px solid var(--line);
	}
	thead th {
		color: var(--faint);
		font-weight: 500;
		font-size: 12px;
	}
	tbody th {
		font-weight: 500;
	}
	@media (max-width: 420px) {
		.figures {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
