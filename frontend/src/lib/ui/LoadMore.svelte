<script lang="ts">
	import Button from './Button.svelte';

	/** The end of a list that loads more as it scrolls: while this comes into view, `onMore`
	 *  is called, once at a time. It is also a real button, so the keyboard and a browser
	 *  without the observer still get the next page. `paused` (after a failed load) waits for
	 *  a press instead of trying again by itself. `rootMargin` starts the next page while this
	 *  is still that far out of view (as in `IntersectionObserver`: "600px 0px"). */
	let {
		onMore,
		busy = false,
		paused = false,
		label = 'Load more',
		rootMargin = undefined
	}: {
		onMore: () => void;
		busy?: boolean;
		paused?: boolean;
		label?: string;
		rootMargin?: string;
	} = $props();

	let element = $state<HTMLDivElement>();

	// Observed anew after each page: the first word is then where this stands under the new
	// page, so it asks again only while it is still in view (a short page, a tall screen).
	$effect(() => {
		if (!element || busy || paused || typeof IntersectionObserver === 'undefined') return;
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) onMore();
			},
			{ rootMargin }
		);
		observer.observe(element);
		return () => observer.disconnect();
	});
</script>

<div class="more" bind:this={element} data-testid="load-more">
	<Button {busy} onclick={onMore}>{label}</Button>
</div>

<style>
	.more {
		display: flex;
		justify-content: center;
		padding: 18px 0 var(--space-6);
	}
</style>
