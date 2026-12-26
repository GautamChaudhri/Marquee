<script lang="ts">
	/** Jump start's facts in a line: "Chosen: 30 of 30 · Taste profile: Building". */
	import type { Fact } from './jumpStart.ts';

	let { facts }: { facts: Fact[] } = $props();
</script>

{#each facts as fact, n (n)}{n > 0 ? ' · ' : ''}{fact.label ? `${fact.label}: ` : ''}<b
		>{fact.value}</b
	>{/each}

<style>
	b {
		color: var(--text);
		font-weight: inherit;
		font-variant-numeric: tabular-nums;
	}
</style>
