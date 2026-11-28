<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import { agreementLines, agreementRows } from './taste';

	/** Agreement: how often the owner's answer kept the top pick, over blind runs only, with
	 *  the others counted apart; by month, and by profile behind Details. */
	let {
		agreement,
		pending,
		onClose
	}: { agreement: TasteStatus['agreement']; pending: number; onClose: () => void } = $props();

	const lines = $derived(agreementLines(agreement));
	const months = $derived(agreementRows(agreement.by_month).reverse());
	const profiles = $derived(agreementRows(agreement.by_profile));
</script>

{#snippet table(rows: ReturnType<typeof agreementRows>, first: string, testid: string)}
	<table data-testid={testid}>
		<thead>
			<tr
				><th scope="col">{first}</th><th scope="col">Reviews</th><th scope="col">Top pick kept</th
				><th scope="col">In the top three</th></tr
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
	<ModalHead label="Your reviews" term="agreement" {onClose} />
	<div class="body" data-testid="agreement">
		<p class="hint">
			How often your answer kept the AI’s top pick, counted only over blind runs: runs made while
			the movie had no liked poster in the profile.
		</p>
		<div class="lines">
			{#each lines.blind as line (line)}<p class="strong">{line}</p>{/each}
			{#each lines.apart as line (line)}<p class="line">{line}</p>{/each}
		</div>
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
		<p class="line">
			{pending}
			{pending === 1 ? 'run waits' : 'runs wait'} for a review.
			<a href="/review">Review</a>
		</p>
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 20px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	p {
		margin: 0;
	}
	.hint,
	.line {
		color: var(--muted);
	}
	.lines {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.strong {
		color: var(--text);
	}
	a,
	summary {
		color: var(--gold-copy);
	}
	summary {
		cursor: pointer;
		width: max-content;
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
</style>
