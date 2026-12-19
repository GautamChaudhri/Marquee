<script lang="ts">
	import {
		moveSelection,
		posterName,
		rejectedInOrder,
		showsReasons,
		type Section
	} from './rejected';

	/** A run's removed posters, one section per reason: a heading with its count, one line
	 *  saying what it means, and a grid of small posters. A poster is a button that previews
	 *  it; the arrow keys move through every poster in reading order. */
	let {
		sections,
		selected,
		onSelect
	}: {
		sections: Section[];
		selected: number | null;
		/** `clicked`: by the pointer (the page may bring the preview into view), not a key. */
		onSelect: (candidateId: number, clicked: boolean) => void;
	} = $props();

	const order = $derived(rejectedInOrder(sections).map((c) => c.id));
	const firstId = $derived(order[0] ?? null);
	const hasSelected = $derived(selected !== null && order.includes(selected));
	let root = $state<HTMLDivElement | null>(null);

	function keydown(event: KeyboardEvent, candidateId: number) {
		const next = moveSelection(order.indexOf(candidateId), event.key, order.length);
		if (next === null) return;
		event.preventDefault();
		const id = order[next]!;
		onSelect(id, false);
		root?.querySelector<HTMLButtonElement>(`[data-candidate="${id}"]`)?.focus();
	}
</script>

<div class="sections" bind:this={root} data-testid="rejected-sections">
	{#each sections as section (section.key)}
		<section class="section" data-testid="rejected-section" data-key={section.key}>
			<h3>
				{section.label}
				<span class="count" data-testid="section-count">{section.candidates.length}</span>
			</h3>
			<ul class="grid">
				{#each section.candidates as candidate, i (candidate.id)}
					{@const on = candidate.id === selected}
					<li>
						<button
							type="button"
							class="poster"
							class:on
							aria-pressed={on}
							aria-label={posterName(section, i, candidate.reason)}
							data-candidate={candidate.id}
							tabindex={on || (!hasSelected && candidate.id === firstId) ? 0 : -1}
							onclick={() => onSelect(candidate.id, true)}
							onkeydown={(e) => keydown(e, candidate.id)}
						>
							{#if candidate.image_url}
								<img src={candidate.image_url} alt="" loading="lazy" width="500" height="750" />
							{:else}
								<span class="none">No file</span>
							{/if}
						</button>
						{#if candidate.reason && showsReasons(section)}
							<span class="reason">{candidate.reason}</span>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/each}
</div>

<style>
	.sections {
		display: flex;
		flex-direction: column;
		gap: 26px;
	}
	.section {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	h3 {
		margin: 0;
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 14px;
	}
	.count {
		min-width: 22px;
		padding: 1px 7px;
		border-radius: var(--radius-pill);
		background: var(--panel2);
		border: 1px solid var(--line);
		color: var(--muted);
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
		text-align: center;
	}
	.grid {
		list-style: none;
		margin: 0;
		padding: 3px;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
		gap: 12px 10px;
	}
	li {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.poster {
		display: block;
		width: 100%;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
		overflow: hidden;
		cursor: pointer;
		outline: 2px solid transparent;
		outline-offset: 2px;
	}
	.poster:hover {
		border-color: var(--line2);
	}
	.poster.on {
		outline-color: var(--gold);
	}
	.poster:focus-visible {
		outline-color: var(--text);
	}
	img,
	.none {
		display: block;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
	}
	.none {
		display: grid;
		place-items: center;
		color: var(--faint);
		font-size: 11.5px;
	}
	.reason {
		color: var(--muted);
		font-size: 11.5px;
		overflow-wrap: anywhere;
	}
	@media (max-width: 720px) {
		.grid {
			grid-template-columns: repeat(auto-fill, minmax(78px, 1fr));
			gap: 10px 8px;
		}
	}
</style>
