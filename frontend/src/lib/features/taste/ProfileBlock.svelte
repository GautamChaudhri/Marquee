<script lang="ts">
	/** The Taste page's block while there is no taste profile: what one is built from, where that
	 *  stands (`children`), one action beside it, and more beneath. */
	import type { Snippet } from 'svelte';
	import Card from '#lib/ui/Card.svelte';

	let {
		from,
		testid,
		children,
		action,
		below
	}: {
		from: string;
		testid: string;
		children?: Snippet;
		action?: Snippet;
		below?: Snippet;
	} = $props();
</script>

<Card pad="even" aria-label="Taste profile" {testid}>
	<div class="line">
		<div class="words">
			<p>Required before any ranked run · Built from: {from}</p>
			{@render children?.()}
		</div>
		{@render action?.()}
	</div>
	{@render below?.()}
</Card>

<style>
	.line {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-12) var(--space-20);
	}
	.words {
		display: flex;
		flex-direction: column;
		flex: 1 1 0;
		gap: var(--space-4);
		min-width: min(100%, 15rem);
	}
	.words :global(p) {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.words :global(.count) {
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
</style>
