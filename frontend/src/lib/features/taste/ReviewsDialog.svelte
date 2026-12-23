<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import { formatMonth } from '#lib/format.ts';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';
	import Table from '#lib/ui/Table.svelte';
	import { agreementRows, apartRows } from './taste';

	/** Agreement: how often the owner's answer kept the top pick, over blind runs only, as two
	 *  figures; the reviews counted apart, one row a group; by month, and by profile. */
	let { agreement, onClose }: { agreement: TasteStatus['agreement']; onClose: () => void } =
		$props();

	const ABOUT = 'Blind runs only. In a blind run, the movie has no liked poster in the profile.';

	const blind = $derived(agreement.blind);
	const apart = $derived(apartRows(agreement));
	const months = $derived(
		agreementRows(agreement.by_month)
			.reverse()
			.map((row) => ({ ...row, key: formatMonth(row.key) }))
	);
	const profiles = $derived(agreementRows(agreement.by_profile));
</script>

{#snippet table(rows: ReturnType<typeof agreementRows>, title: string, first: string, id: string)}
	<section>
		<GroupHeading {title} as="h3" />
		<Table label={title} dense testid={id}>
			{#snippet head()}
				<th scope="col">{first}</th>
				<th scope="col" class="num">Reviews</th>
				<th scope="col" class="num">Top pick kept</th>
				<th scope="col" class="num">First 3 designs</th>
			{/snippet}
			{#each rows as row (row.key)}
				<tr>
					<th scope="row">{row.key}</th>
					<td class="num">{row.reviewed}</td>
					<td class="num">{row.agreed}</td>
					<td class="num">{row.top3}</td>
				</tr>
			{/each}
		</Table>
	</section>
{/snippet}

<Modal label="Top pick agreement" {onClose} maxWidth="620px" testid="reviews-dialog">
	{#snippet head()}<ModalHead label="Top pick agreement" tip={ABOUT} {onClose} />{/snippet}
	<div class="body" data-testid="agreement">
		{#if blind.reviewed === 0}
			<Notice plain message="No blind reviews" />
		{:else}
			<div class="figures">
				<StatCard
					label="Top pick kept"
					value={String(blind.agreed)}
					unit="of {blind.reviewed}"
					line={blind.percent == null ? null : `${Math.round(blind.percent)}%`}
					tone="good"
					testid="agreement-kept"
				/>
				<StatCard
					label="First 3 designs"
					value={String(blind.top3)}
					unit="of {blind.reviewed}"
					testid="agreement-top3"
				/>
			</div>
		{/if}
		{#if apart.length > 0}
			<ul data-testid="agreement-apart">
				{#each apart as row (row)}<li>{row}</li>{/each}
			</ul>
		{/if}
		{#if months.length > 0}
			{@render table(months, 'By month', 'Month', 'agreement-by-month')}
		{/if}
		{#if profiles.length > 0}
			{@render table(profiles, 'By profile', 'Profile', 'agreement-by-profile')}
		{/if}
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-20);
		font-size: var(--fs-control);
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-12);
	}
	ul {
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
		color: var(--muted);
	}
	section {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	@media (max-width: 480px) {
		.figures {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
