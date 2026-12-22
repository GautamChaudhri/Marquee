<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import LabelTerm from './LabelTerm.svelte';

	/** A headline figure: a plain label with its term beneath, one large number, and one short
	 *  line. With `onclick` the whole card is one button that opens whatever says more; without
	 *  it the card only shows. `children` goes under the number, before the line (a progress
	 *  bar, say). */
	let {
		label,
		term,
		value,
		unit = null,
		line = null,
		tone = 'muted',
		testid,
		onclick,
		children
	}: {
		label: string;
		term?: string | null;
		value: string;
		unit?: string | null;
		line?: string | null;
		tone?: 'muted' | 'good';
		testid?: string;
		onclick?: () => void;
		children?: Snippet;
	} = $props();
</script>

{#snippet body()}
	{#if onclick}<span class="chevron" aria-hidden="true"><Icon name="chevron" size={16} /></span
		>{/if}
	<span class="labels"><LabelTerm {label} {term} size="sm" /></span>
	<span class="figure">
		<span class="value">{value}</span>
		{#if unit}<span class="unit">{unit}</span>{/if}
	</span>
	{#if children}{@render children()}{/if}
	{#if line}<span class="line {tone}">{line}</span>{/if}
{/snippet}

{#if onclick}
	<button class="card" type="button" {onclick} data-testid={testid}>{@render body()}</button>
{:else}
	<div class="card still" data-testid={testid}>{@render body()}</div>
{/if}

<style>
	.card {
		position: relative;
		display: flex;
		flex-direction: column;
		align-items: stretch;
		gap: var(--space-12);
		min-width: 0;
		padding: 18px var(--space-20) var(--space-20);
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		color: var(--text);
		text-align: left;
		font: inherit;
	}
	.card:not(.still):hover {
		border-color: var(--faint);
		background: color-mix(in srgb, var(--panel2) 55%, var(--panel));
	}
	.chevron {
		position: absolute;
		top: 16px;
		right: 14px;
		display: grid;
		color: var(--faint);
	}
	.card:hover .chevron {
		color: var(--muted);
	}
	/* Clear of the chevron in the corner. */
	.labels {
		padding-right: 18px;
	}
	.figure {
		display: flex;
		align-items: baseline;
		gap: var(--space-8);
		margin-top: var(--space-2);
	}
	.value {
		font-size: var(--fs-figure);
		font-weight: 600;
		line-height: 1;
		font-variant-numeric: tabular-nums;
	}
	.unit {
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.line {
		font-size: var(--fs-control);
		line-height: 1.35;
	}
	.line.muted {
		color: var(--muted);
	}
	.line.good {
		color: var(--good);
	}
</style>
