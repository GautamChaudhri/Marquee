<script lang="ts">
	/** What stands where a poster would, in a poster's shape, when there is none. `fill` takes
	 *  the size of a positioned frame around it, which has the border, instead of making its
	 *  own. `small` is for a thumbnail. */
	let {
		label = 'No poster',
		fill = false,
		small = false,
		testid
	}: { label?: string; fill?: boolean; small?: boolean; testid?: string } = $props();
</script>

<span class="none" class:fill class:small data-testid={testid}>{label}</span>

<style>
	.none {
		display: grid;
		place-items: center;
		width: 100%;
		aspect-ratio: 2 / 3;
		padding: var(--space-6);
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
		color: var(--faint);
		font-size: var(--fs-note);
		line-height: 1.25;
		text-align: center;
	}
	/* A thumbnail is narrower than the longest word in some fonts. */
	.small {
		padding: var(--space-2);
		border-radius: var(--radius-xs);
		font-size: var(--fs-label);
		line-height: 1.2;
		hyphens: auto;
		overflow-wrap: anywhere;
	}
	.fill {
		position: absolute;
		inset: 0;
		aspect-ratio: auto;
		border: 0;
		border-radius: inherit;
	}
</style>
