<script lang="ts" module>
	import type { Snippet } from 'svelte';

	export interface Fact {
		label: string;
		value: string | number | Snippet;
		mono?: boolean;
		testid?: string;
	}
</script>

<script lang="ts">
	/** Labels and their values, in two columns. A value is words, or a snippet that draws it.
	 *  `ruled` sets a hairline between the lines; `mono` is for a path or an id. */
	let {
		facts,
		ruled = false,
		testid
	}: { facts: readonly Fact[]; ruled?: boolean; testid?: string } = $props();
</script>

<dl class:ruled data-testid={testid}>
	{#each facts as fact (fact.label)}
		<dt>{fact.label}</dt>
		<dd class:mono={fact.mono} data-testid={fact.testid}>
			{#if typeof fact.value === 'function'}{@render fact.value()}{:else}{fact.value}{/if}
		</dd>
	{/each}
</dl>

<style>
	dl {
		display: grid;
		grid-template-columns: fit-content(170px) minmax(0, 1fr);
		gap: var(--space-6) var(--space-16);
		align-items: baseline;
		margin: 0;
		font-size: var(--fs-control);
	}
	dt {
		color: var(--muted);
	}
	dd {
		margin: 0;
		min-width: 0;
		overflow-wrap: anywhere;
		font-variant-numeric: tabular-nums;
	}
	.mono {
		font-family: var(--font-mono);
		font-size: var(--fs-note);
	}
	/* The rule runs under both columns, so the space between them is the label's own. */
	.ruled {
		gap: 0;
		align-items: stretch;
	}
	.ruled dt,
	.ruled dd {
		padding: var(--space-8) 0;
	}
	.ruled dt {
		padding-right: var(--space-16);
	}
	.ruled dt:not(:first-of-type),
	.ruled dd:not(:first-of-type) {
		border-top: 1px solid var(--line);
	}
</style>
