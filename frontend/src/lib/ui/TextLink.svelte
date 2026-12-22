<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAnchorAttributes, HTMLButtonAttributes } from 'svelte/elements';

	/** A link the size of the words around it, in gold. `inline` is for one inside a line of
	 *  text: it is underlined at rest, since its colour alone does not mark it there; one that
	 *  stands alone is underlined under the pointer. With `href` it goes somewhere; without, it
	 *  is a button that does something. */
	let {
		href,
		inline = false,
		disabled = false,
		children,
		...rest
	}: Omit<HTMLButtonAttributes, 'class' | 'children' | 'type'> &
		Pick<HTMLAnchorAttributes, 'target' | 'rel'> & {
			href?: string;
			/** In a line of text, between or after other words. */
			inline?: boolean;
			children: Snippet;
		} = $props();
</script>

{#if href !== undefined}
	<!-- As in Button: a disabled link has no address, does nothing, and says so. -->
	<a
		{...rest as HTMLAnchorAttributes}
		class="link"
		class:inline
		href={disabled ? undefined : href}
		onclick={disabled ? undefined : (rest.onclick as unknown as HTMLAnchorAttributes['onclick'])}
		role={disabled ? 'link' : undefined}
		aria-disabled={disabled || undefined}>{@render children()}</a
	>
{:else}
	<button {...rest} class="link" class:inline type="button" {disabled}>{@render children()}</button>
{/if}

<style>
	.link {
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font: inherit;
		text-align: inherit;
		text-underline-offset: 2px;
		cursor: pointer;
	}
	.inline,
	.link:hover:not(:disabled, [aria-disabled='true']) {
		text-decoration: underline;
	}
	.link:disabled,
	.link[aria-disabled='true'] {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
</style>
