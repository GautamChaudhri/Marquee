<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAnchorAttributes, HTMLButtonAttributes } from 'svelte/elements';

	/** A link in a line of text: gold, the size of the words around it, underlined under the
	 *  pointer. With `href` it goes somewhere; without, it is a button that does something. */
	let {
		href,
		disabled = false,
		children,
		...rest
	}: Omit<HTMLButtonAttributes, 'class' | 'children' | 'type'> &
		Pick<HTMLAnchorAttributes, 'target' | 'rel'> & {
			href?: string;
			children: Snippet;
		} = $props();
</script>

{#if href !== undefined}
	<a class="link" {...rest as HTMLAnchorAttributes} {href}>{@render children()}</a>
{:else}
	<button class="link" {...rest} type="button" {disabled}>{@render children()}</button>
{/if}

<style>
	.link {
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font: inherit;
		text-align: inherit;
		cursor: pointer;
	}
	.link:hover:not(:disabled) {
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.link:disabled {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
</style>
