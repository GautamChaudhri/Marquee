<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAttributes } from 'svelte/elements';

	/** A card: a CardHead, then rows (Row.svelte) or anything else, then an optional CardFoot.
	 *  `pad`: `md` for a card of rows, which bring their own space above and below; `even` for
	 *  free content; `lg` for a card alone on a page; `none` for a canvas that reaches the
	 *  edges. What is inside may read the padding at its sides as `--card-inset`.
	 *  `labelledby` is the id of the title, and makes it a named region. */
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
		--card-inset: var(--space-20);
		padding: 14px var(--card-inset) var(--space-6);
	}
	.even {
		--card-inset: var(--space-20);
		padding: var(--space-16) var(--card-inset);
	}
	.lg {
		--card-inset: var(--space-24);
		padding: var(--space-24) var(--card-inset);
	}
	.none {
		overflow: hidden;
	}
	@media (max-width: 480px) {
		.md,
		.even,
		.lg {
			--card-inset: var(--space-16);
		}
		.lg {
			padding-block: var(--space-16);
		}
	}
</style>
