<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAttributes } from 'svelte/elements';

	/** A card: a CardHead, then rows (Row.svelte) or anything else, then an optional CardFoot.
	 *  `pad`: `md` for a card of rows, which bring their own space above and below; `even` for
	 *  free content; `lg` for a card alone on a page; `none` for a canvas that reaches the
	 *  edges. `labelledby` is the id of the title, and makes it a named region. */
	let {
		as = 'section',
		pad = 'md',
		labelledby,
		testid,
		children,
		...rest
	}: Omit<HTMLAttributes<HTMLElement>, 'class' | 'aria-labelledby'> & {
		as?: 'section' | 'div' | 'li' | 'article';
		pad?: 'md' | 'even' | 'lg' | 'none';
		labelledby?: string;
		testid?: string;
		children: Snippet;
	} = $props();
</script>

<svelte:element
	this={as}
	{...rest}
	class="card {pad}"
	aria-labelledby={labelledby}
	data-testid={testid}>{@render children()}</svelte:element
>

<style>
	.card {
		min-width: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.md {
		padding: 14px var(--space-20) var(--space-6);
	}
	.even {
		padding: var(--space-16) var(--space-20);
	}
	.lg {
		padding: var(--space-24);
	}
	.none {
		overflow: hidden;
	}
	@media (max-width: 480px) {
		.md {
			padding-inline: var(--space-16);
		}
		.even,
		.lg {
			padding: var(--space-16);
		}
	}
</style>
