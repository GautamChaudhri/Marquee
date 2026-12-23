<script lang="ts">
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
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
			<h2>
				{section.label}
				<span class="count" data-testid="section-count">{section.candidates.length}</span>
			</h2>
			<ul class="grid">
				{#each section.candidates as candidate, i (candidate.id)}
					{@const on = candidate.id === selected}
					<li>
						<div class="frame" class:on>
							<button
								type="button"
								class="poster"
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
									<PosterPlaceholder fill small label="File not downloaded" />
								{/if}
							</button>
						</div>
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
		gap: var(--space-24);
	}
	.section {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	h2 {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		min-height: var(--control-h);
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
	}
	/* A tab's count, on a heading. */
	.count {
		min-width: 20px;
		padding: 1px var(--space-6);
		border-radius: var(--radius-pill);
		background: color-mix(in srgb, currentColor var(--count-fill), transparent);
		box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor var(--count-ring), transparent);
		color: var(--muted);
		font-size: var(--fs-label);
		font-variant-numeric: tabular-nums;
		text-align: center;
	}
	.grid {
		list-style: none;
		/* Room for the ring of the first and the last poster, which stand under the heading's
		   first letter all the same. */
		margin: 0 calc(-1 * var(--space-4));
		padding: var(--space-4);
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
		gap: var(--space-12);
	}
	li {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		min-width: 0;
	}
	.frame {
		position: relative;
		aspect-ratio: 2 / 3;
		overflow: hidden;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.frame:hover {
		border-color: var(--faint);
	}
	/* Shown in the preview. */
	.frame.on {
		outline: 2px solid var(--info);
		outline-offset: 2px;
	}
	.poster {
		display: block;
		width: 100%;
		height: 100%;
		padding: 0;
		border: 0;
		background: none;
	}
	/* Inside the frame, which cuts off what is outside it. */
	.poster:focus-visible {
		outline-offset: -2px;
	}
	img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.reason {
		color: var(--muted);
		font-size: var(--fs-label);
		overflow-wrap: anywhere;
	}
	@media (max-width: 720px) {
		.grid {
			grid-template-columns: repeat(auto-fill, minmax(78px, 1fr));
		}
	}
</style>
