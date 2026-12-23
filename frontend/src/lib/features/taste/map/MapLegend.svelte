<script lang="ts">
	import Button from '#lib/ui/Button.svelte';
	import type { ColourClass } from './colour';

	/** The taste map's legend: one entry per class `colourise` returned, as it returned it.
	 *  The same in 2D and in 3D, always visible. A click lights only that class (again, every
	 *  class); with Ctrl, Cmd, or Shift it adds or removes one. */
	let {
		classes,
		lit,
		caption,
		disliked,
		onToggle,
		onShowAll
	}: {
		classes: readonly ColourClass[];
		lit: ReadonlySet<number> | null;
		caption: string;
		/** Whether any poster is a disliked one (drawn as a diamond). */
		disliked: boolean;
		onToggle: (index: number, add: boolean) => void;
		onShowAll: () => void;
	} = $props();

	const hasRing = $derived(classes.some((c) => c.shape === 'ring'));
</script>

<section class="legend" aria-label="Legend" data-testid="map-legend">
	<p class="caption">{caption}</p>
	<ul>
		{#each classes as klass, index (klass.key)}
			<li>
				<button
					type="button"
					class="entry"
					class:off={lit !== null && !lit.has(index)}
					aria-pressed={lit !== null && lit.has(index)}
					data-key={klass.key}
					onclick={(e) => onToggle(index, e.ctrlKey || e.metaKey || e.shiftKey)}
				>
					<span
						class="swatch"
						class:ring={klass.shape === 'ring'}
						style:--swatch={klass.colour}
						aria-hidden="true"
					></span>
					<span data-testid="legend-label">{klass.label}: {klass.count}</span>
				</button>
			</li>
		{/each}
		{#if lit !== null}
			<li>
				<Button variant="dashed" onclick={onShowAll}>Show all</Button>
			</li>
		{/if}
	</ul>
	{#if disliked || hasRing}
		<p class="shapes">
			<span class="key"><span class="shape disc" aria-hidden="true"></span>Liked poster</span>
			{#if disliked}
				<span class="key"
					><span class="shape diamond" aria-hidden="true"></span>Disliked poster</span
				>
			{/if}
			{#if hasRing}
				<span class="key"><span class="shape hollow" aria-hidden="true"></span>No value</span>
			{/if}
		</p>
	{/if}
</section>

<style>
	.legend {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.caption {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-note);
	}
	ul {
		list-style: none;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
	}
	/* The size and shape of a filter chip, but no gold when it is on: the entry carries a colour
	   of the data's own, which a fill would fight. */
	.entry {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		min-height: var(--control-h);
		padding: 0 var(--space-12);
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: var(--panel);
		color: var(--text);
		font-size: var(--fs-control);
		white-space: nowrap;
	}
	.entry:hover {
		border-color: var(--faint);
	}
	.entry[aria-pressed='true'] {
		border-color: var(--text);
	}
	.entry.off {
		color: var(--faint);
	}
	.swatch,
	.disc,
	.hollow {
		border-radius: var(--radius-pill);
	}
	.swatch {
		flex: none;
		width: 10px;
		height: 10px;
		background: var(--swatch);
	}
	.swatch.ring {
		background: transparent;
		box-shadow: inset 0 0 0 1.6px var(--swatch);
	}
	.entry.off .swatch {
		opacity: 0.35;
	}
	.shapes {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6) var(--space-16);
		margin: 0;
		color: var(--faint);
		font-size: var(--fs-note);
	}
	/* A shape never leaves its words. */
	.key {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
		white-space: nowrap;
	}
	.shape {
		width: 9px;
		height: 9px;
		background: var(--muted);
	}
	.diamond {
		transform: rotate(45deg) scale(0.85);
	}
	.hollow {
		background: transparent;
		box-shadow: inset 0 0 0 1.5px var(--muted);
	}
</style>
