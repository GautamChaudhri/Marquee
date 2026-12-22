<script lang="ts">
	import Button from './Button.svelte';

	/** The end of a list that loads more as it scrolls: while this comes into view, `onMore`
	 *  is called, once at a time. It is also a real button, so the keyboard and a browser
	 *  without the observer still get the next page. `paused` (after a failed load) waits for
	 *  a press instead of trying again by itself. */
	let {
		onMore,
		busy = false,
		paused = false,
		label = 'Load more'
	}: { onMore: () => void; busy?: boolean; paused?: boolean; label?: string } = $props();

	let element = $state<HTMLDivElement>();
	let visible = $state(false);

	$effect(() => {
		if (!element || typeof IntersectionObserver === 'undefined') return;
		const observer = new IntersectionObserver((entries) => {
			visible = entries.some((entry) => entry.isIntersecting);
		});
		observer.observe(element);
		return () => observer.disconnect();
	});

	// Ask again when a page came in and this is still in view (a short page, a tall screen).
	$effect(() => {
		if (visible && !busy && !paused) onMore();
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
