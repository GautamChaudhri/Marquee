<script lang="ts">
	import { theme, toggleTheme } from '#lib/stores/theme.ts';
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';

	let { title, actions }: { title: string; actions?: Snippet } = $props();

	const themeLabel = $derived($theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');

	// One save at a time: a press while one is sent is left out.
	let saving = false;
	async function switchTheme() {
		if (saving) return;
		saving = true;
		await toggleTheme($theme);
		saving = false;
	}
</script>

<header>
	<span class="title">{title}</span>
	<div class="actions">
		{#if actions}{@render actions()}{/if}
		<Button
			icon={$theme === 'dark' ? 'sun' : 'moon'}
			onclick={() => void switchTheme()}
			title={themeLabel}
			aria-label={themeLabel}
			data-testid="theme-toggle"
		/>
		<form method="POST" action="/signout">
			<Button type="submit">Sign out</Button>
		</form>
	</div>
</header>

<style>
	header {
		height: var(--header-h);
		flex: none;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-12);
		/* As far in as the page beneath it. */
		padding: 0 var(--space-24);
		border-bottom: 1px solid var(--line);
		background: color-mix(in srgb, var(--ink) 80%, transparent);
		backdrop-filter: blur(8px);
		position: sticky;
		top: 0;
		z-index: var(--z-bar);
	}
	.title {
		min-width: 0;
		font-weight: 600;
		font-size: var(--fs-card);
		line-height: 1.2;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.actions {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		/* The title gives way, never what stands here. */
		flex: none;
	}
	form {
		margin: 0;
	}
	@media (max-width: 720px) {
		header {
			padding: 0 var(--space-12);
		}
	}
</style>
