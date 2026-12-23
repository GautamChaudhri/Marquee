<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	/** One row of a list a popup or a page chooses from: its words, cut short when they are too
	 *  long (`wrap` lets them take more lines), and badges at its end (`end`). The chosen row has the soft gold of the navigation's
	 *  current one. Say which it is to a screen reader as the list needs: `aria-pressed` for a
	 *  choice, `aria-current` for what is shown beside the list. */
	let {
		on = false,
		wrap = false,
		end,
		children,
		...rest
	}: Omit<HTMLButtonAttributes, 'class' | 'children' | 'type'> & {
		on?: boolean;
		/** For words that must be read whole, such as a folder's name. */
		wrap?: boolean;
		end?: Snippet;
		children: Snippet;
	} = $props();
</script>

<button {...rest} type="button" class="item" class:on class:wrap>
	<span class="words">{@render children()}</span>
	{#if end}<span class="end">{@render end()}</span>{/if}
</button>

<style>
	.item {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-8);
		width: 100%;
		min-height: var(--control-h);
		padding: 0 var(--space-12);
		border: 0;
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font: inherit;
		font-size: var(--fs-control);
		text-align: left;
		cursor: pointer;
	}
	.item:hover:not(:disabled) {
		background: var(--panel2);
		color: var(--text);
	}
	.item.on,
	.item.on:hover:not(:disabled) {
		background: var(--switched-bg);
		color: var(--switched-text);
	}
	.item:disabled {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
	.words {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	/* Two lines in a pill would be cut by its ends. */
	.wrap {
		padding-block: var(--space-6);
		border-radius: var(--radius-sm);
	}
	.wrap .words {
		overflow-wrap: anywhere;
		white-space: normal;
	}
	.end {
		flex: none;
		display: inline-flex;
		gap: var(--space-4);
	}
</style>
