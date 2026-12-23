<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';

	/** The head of a page: a way back, the title, a line of facts (`children`), and the page's
	 *  actions at the right end. `title` is null while the page has none yet, or found nothing:
	 *  then it is the way back alone. `href` makes the title a link, to the page of what it
	 *  names. */
	let {
		title,
		href,
		back = null,
		actions,
		children
	}: {
		title: string | null;
		href?: string;
		back?: { href: string; label: string } | null;
		actions?: Snippet;
		children?: Snippet;
	} = $props();
</script>

<header class="page-head">
	{#if back}
		<a class="back" href={back.href}><Icon name="chevron-left" size={14} />{back.label}</a>
	{/if}
	{#if title !== null}
		<div class="line">
			<div class="words">
				<h1>
					{#if href}<a {href}>{title}</a>{:else}{title}{/if}
				</h1>
				{#if children}<div class="facts">{@render children()}</div>{/if}
			</div>
			{#if actions}<div class="actions">{@render actions()}</div>{/if}
		</div>
	{/if}
</header>

<style>
	.page-head {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-8);
		margin-bottom: var(--space-16);
	}
	.back {
		display: inline-flex;
		align-items: center;
		gap: var(--space-4);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.back:hover {
		color: var(--text);
	}
	.line {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		justify-content: space-between;
		gap: var(--space-12) var(--space-20);
		width: 100%;
	}
	/* The words wrap before the actions leave their line. */
	.words {
		flex: 1 1 0;
		min-width: min(100%, 12rem);
		overflow-wrap: anywhere;
	}
	h1 {
		margin: 0;
		font-size: var(--fs-title);
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: -0.01em;
	}
	h1 a:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.facts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-12);
		margin-top: var(--space-4);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8);
	}
</style>
