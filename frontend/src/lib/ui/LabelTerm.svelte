<script lang="ts">
	/** A plain label with the engine's term for it directly beneath, smaller and fainter, so
	 *  a reader sees words first and can still match them to the engine. One component, so
	 *  the pair looks the same wherever it appears. `as` makes it a heading when it is one.
	 *  Terms are written in lower case by the caller (a date inside one keeps its capital). */
	let {
		label,
		term,
		as = 'span',
		size = 'md'
	}: {
		label: string;
		term?: string | null;
		as?: 'span' | 'h1' | 'h2' | 'h3';
		size?: 'sm' | 'md' | 'lg';
	} = $props();
</script>

<svelte:element this={as} class="pair {size}">
	<span class="label">{label}</span>
	{#if term}<span class="term">{term}</span>{/if}
</svelte:element>

<style>
	.pair {
		display: flex;
		flex-direction: column;
		gap: 3px;
		margin: 0;
		min-width: 0;
		font-weight: 400;
	}
	.label {
		color: var(--text);
		font-weight: 600;
		line-height: 1.3;
	}
	.sm .label {
		color: var(--muted);
		font-size: 13px;
		font-weight: 500;
	}
	.md .label {
		font-size: 15px;
	}
	.lg .label {
		font-size: 17px;
	}
	.term {
		color: var(--faint);
		font-size: 11.5px;
		line-height: 1.2;
	}
</style>
