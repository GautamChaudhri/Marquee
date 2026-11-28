<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import LabelTerm from './LabelTerm.svelte';

	/** A headline figure as one button: a plain label with its term beneath, one large number,
	 *  and one short line. The whole card opens whatever says more. `children` goes under the
	 *  number, before the line (a progress bar, say). */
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
		onclick: () => void;
		children?: Snippet;
	} = $props();
</script>

<button class="card" type="button" {onclick} data-testid={testid}>
	<span class="chevron" aria-hidden="true"><Icon name="chevron" size={16} /></span>
	<span class="labels"><LabelTerm {label} {term} size="sm" /></span>
	<span class="figure">
		<span class="value">{value}</span>
		{#if unit}<span class="unit">{unit}</span>{/if}
	</span>
	{#if children}{@render children()}{/if}
	{#if line}<span class="line {tone}">{line}</span>{/if}
</button>

<style>
	.card {
		position: relative;
		display: flex;
		flex-direction: column;
		align-items: stretch;
		gap: 12px;
		min-width: 0;
		padding: 18px 20px 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		color: var(--text);
		text-align: left;
		font: inherit;
	}
	.card:hover {
		border-color: var(--line2);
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
		gap: 8px;
		margin-top: 2px;
	}
	.value {
		font-size: 28px;
		font-weight: 600;
		line-height: 1;
		font-variant-numeric: tabular-nums;
	}
	.unit {
		color: var(--muted);
		font-size: 13px;
	}
	.line {
		font-size: 13px;
		line-height: 1.35;
	}
	.line.muted {
		color: var(--muted);
	}
	.line.good {
		color: var(--good);
	}
</style>
