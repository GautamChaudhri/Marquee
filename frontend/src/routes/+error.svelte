<script lang="ts">
	/** An address with no page, or a page that failed. An unknown address has no route, so the
	 *  layout draws it without the app's shell; the sign then stands over the card, as at
	 *  sign-in, and names the problem. */
	import { page } from '$app/state';
	import { messageFor } from '#lib/api/errors.ts';
	import MarqueeSign from '#lib/features/setup/MarqueeSign.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';

	const missing = $derived(page.status === 404);
	const bare = $derived(page.route.id === null);
	const heading = $derived(missing ? 'Page not found' : `Error ${page.status}`);
</script>

<svelte:head>
	<title>{page.status} · Marquee</title>
</svelte:head>

<svelte:element this={bare ? 'main' : 'section'} class="error" class:bare>
	<div class="stack">
		{#if bare}<MarqueeSign board={heading} size="small" />{/if}
		<Card pad="lg" as="div">
			<div class="words">
				{#if !bare}<h1>{heading}</h1>{/if}
				{#if !missing}<p>{messageFor(page.status, page.error)}</p>{/if}
				<Button variant="primary" size={bare ? 'lg' : 'md'} wide={bare} href="/"
					>Back to Library</Button
				>
			</div>
		</Card>
	</div>
</svelte:element>

<style>
	.bare {
		min-height: 100vh;
		display: grid;
		place-items: center;
		padding: var(--space-16);
	}
	.stack {
		width: 100%;
		max-width: 360px;
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.words {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 14px;
	}
	h1 {
		margin: 0;
		font-size: var(--fs-title);
		font-weight: 600;
	}
	p {
		margin: 0;
		color: var(--muted);
	}
</style>
