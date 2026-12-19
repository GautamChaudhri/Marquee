<script lang="ts">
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
				<button type="button" class="all" onclick={onShowAll}>Show all</button>
			</li>
		{/if}
	</ul>
	{#if disliked || hasRing}
		<p class="shapes">
			<span class="shape disc" aria-hidden="true"></span> Liked poster
			{#if disliked}
				<span class="shape diamond" aria-hidden="true"></span> Disliked poster
			{/if}
			{#if hasRing}
				<span class="ring-note"
					><span class="shape hollow" aria-hidden="true"></span> Hollow: no value</span
				>
			{/if}
		</p>
	{/if}
</section>

<style>
	.legend {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.caption {
		margin: 0;
		color: var(--muted);
		font-size: 12.5px;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}
	.entry,
	.all {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: 30px;
		padding: 3px 11px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: var(--panel);
		color: var(--text);
		font-size: 12.5px;
		white-space: nowrap;
	}
	.entry:hover,
	.all:hover {
		border-color: var(--faint);
	}
	.entry[aria-pressed='true'] {
		border-color: var(--text);
		font-weight: 600;
	}
	.entry.off {
		color: var(--faint);
	}
	.all {
		color: var(--gold-copy);
		border-style: dashed;
	}
	.swatch {
		width: 10px;
		height: 10px;
		border-radius: 50%;
		background: var(--swatch);
		flex: none;
	}
	.swatch.ring {
		background: transparent;
		box-shadow: inset 0 0 0 1.6px var(--swatch);
	}
	.entry.off .swatch {
		opacity: 0.35;
	}
	.shapes {
		margin: 0;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 8px;
		color: var(--faint);
		font-size: 12px;
	}
	.ring-note {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.shape {
		display: inline-block;
		width: 9px;
		height: 9px;
		margin-left: 6px;
		background: var(--muted);
	}
	.shape.disc {
		border-radius: 50%;
		margin-left: 0;
	}
	.shape.diamond {
		transform: rotate(45deg) scale(0.85);
	}
	.shape.hollow {
		border-radius: 50%;
		background: transparent;
		box-shadow: inset 0 0 0 1.5px var(--muted);
	}
</style>
