<script lang="ts">
	import Button from './Button.svelte';

	/** Something that was added to a list and can be taken out again: its words, and a button
	 *  named "Remove …" after them. */
	let { label, onRemove }: { label: string; onRemove: () => void } = $props();
</script>

<span class="tag">
	<span class="words">{label}</span>
	<Button icon="x" look="bare" size="sm" aria-label="Remove {label}" onclick={onRemove} />
</span>

<style>
	/* As tall as a control, its button included; long words wrap. */
	.tag {
		display: inline-flex;
		align-items: center;
		gap: var(--space-4);
		min-width: 0;
		max-width: 100%;
		min-height: var(--control-h);
		padding: 1px 1px 1px var(--space-12);
		border: 1px solid var(--line2);
		border-radius: calc(var(--control-h) / 2);
		background: var(--panel2);
		font-size: var(--fs-control);
	}
	.words {
		min-width: 0;
		overflow-wrap: anywhere;
	}
</style>
