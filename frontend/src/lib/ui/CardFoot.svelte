<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A card's last line: a note at the left (`children`, such as "No changes"), and at the
	 *  right end Cancel or Revert before Save (`actions`). A removal stands apart from those, at
	 *  the left end (`removal`), in the danger style. */
	let { removal, actions, children }: { removal?: Snippet; actions?: Snippet; children?: Snippet } =
		$props();
</script>

<div class="foot">
	{#if removal}<div class="removal">{@render removal()}</div>{/if}
	{#if children}<div class="note">{@render children()}</div>{/if}
	{#if actions}<div class="actions">{@render actions()}</div>{/if}
</div>

<style>
	.foot {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-12);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
	}
	.note {
		min-width: 0;
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-8);
		margin-left: auto;
	}
</style>
