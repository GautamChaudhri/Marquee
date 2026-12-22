<script lang="ts">
	/** The title of a group of cards: quiet words, and a hairline to the right edge. */
	let { title, id, as = 'h2' }: { title: string; id?: string; as?: 'h2' | 'h3' | 'h4' } = $props();
</script>

<div class="group">
	<svelte:element this={as} class="title" {id}>{title}</svelte:element>
</div>

<style>
	.group {
		display: flex;
		align-items: center;
		gap: var(--space-12);
	}
	.group::after {
		content: '';
		flex: 1;
		height: 1px;
		background: var(--line);
	}
	.title {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
		font-weight: 600;
	}
</style>
