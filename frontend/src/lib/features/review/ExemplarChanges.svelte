<script lang="ts">
	import type { Exemplar, ExemplarChanges } from '#lib/api/types.ts';

	/** What an answer or an undo did to the exemplars: made, ended, and brought back. */
	let { changes }: { changes: ExemplarChanges } = $props();

	const groups = $derived(
		[
			{ label: 'Added', items: changes.created },
			{ label: 'Removed', items: changes.ended },
			{ label: 'Restored', items: changes.reactivated }
		].filter((group) => group.items.length > 0)
	);

	function describe(exemplar: Exemplar): string {
		const what = exemplar.polarity === 'positive' ? 'Liked' : 'Disliked';
		const source =
			exemplar.source === 'seed' || !exemplar.source_file ? 'Library poster' : 'Chosen poster';
		return `${source} · ${what} · Weight: ${exemplar.weight.toFixed(2)}`;
	}
</script>

{#if groups.length === 0}
	<p class="none">No profile changes</p>
{:else}
	<dl class="changes" data-testid="exemplar-changes">
		{#each groups as group (group.label)}
			<dt>{group.label}</dt>
			<dd>
				<ul>
					{#each group.items as exemplar (exemplar.id)}
						<li>
							<img src={exemplar.image_url} alt="" width="500" height="750" loading="lazy" />
							<span title={exemplar.source_file ?? undefined}>{describe(exemplar)}</span>
						</li>
					{/each}
				</ul>
			</dd>
		{/each}
	</dl>
{/if}

<style>
	.none {
		margin: 0;
		font-size: var(--fs-note);
		color: var(--muted-strong);
	}
	.changes {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: var(--space-6) var(--space-12);
		margin: 0;
		font-size: var(--fs-note);
	}
	dt {
		color: var(--muted-strong);
	}
	dd {
		margin: 0;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}
	li {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		min-width: 0;
	}
	li span {
		overflow-wrap: anywhere;
	}
	img {
		width: 28px;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-xs);
		flex: none;
		background: var(--panel2);
	}
</style>
