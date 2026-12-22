<script lang="ts" module>
	// The modals open now, the newest last: Escape closes only that one.
	const stack: symbol[] = [];
</script>

<script lang="ts">
	import { onMount, type Snippet } from 'svelte';

	/** A popup over the page: a dimmed backdrop and one panel. Escape, or a click on the
	 *  backdrop, closes it; focus moves into it and goes back where it was when it closes.
	 *  While any popup is open the page behind does not scroll (`mq-modal-open` in app.css).
	 *  With a `head` (a ModalHead) or a `foot`, the children go into a padded body that scrolls
	 *  between them; without either they fill the panel and lay themselves out. The foot's
	 *  actions sit at its right end, Cancel before the main one; `footStart` holds what is set
	 *  apart at the left (a removal, or a note). `flush` takes the body's padding and its scrolling
	 *  away, for content with panes of its own. `above` is for a confirmation, which opens over
	 *  any other popup. `bare` drops the panel's own surface, for a picture shown on the
	 *  backdrop itself. */
	let {
		label,
		onClose,
		maxWidth = '920px',
		bare = false,
		above = false,
		flush = false,
		testid,
		head,
		foot,
		footStart,
		children
	}: {
		label: string;
		onClose: () => void;
		maxWidth?: string;
		bare?: boolean;
		above?: boolean;
		flush?: boolean;
		testid?: string;
		head?: Snippet;
		foot?: Snippet;
		footStart?: Snippet;
		children: Snippet;
	} = $props();

	const me = Symbol('modal');
	let panel = $state<HTMLDivElement>();

	onMount(() => {
		const before = document.activeElement;
		stack.push(me);
		document.documentElement.classList.add('mq-modal-open');
		panel?.focus();
		return () => {
			stack.splice(stack.indexOf(me), 1);
			if (stack.length === 0) document.documentElement.classList.remove('mq-modal-open');
			if (before instanceof HTMLElement && before.isConnected) before.focus();
		};
	});

	function onKey(e: KeyboardEvent) {
		if (e.key === 'Escape' && !e.defaultPrevented && stack[stack.length - 1] === me) {
			e.preventDefault();
			onClose();
		}
	}
</script>

<svelte:window onkeydown={onKey} />

<!-- For the pointer only: Escape and the popup's own buttons close it by keyboard. It is no
     button, since nothing inside a button can be reached by a screen reader. -->
<div
	class="backdrop"
	class:bare
	class:above
	role="presentation"
	onclick={(e) => e.target === e.currentTarget && onClose()}
>
	<div
		bind:this={panel}
		class="panel mq-rise"
		class:bare
		style:--max-w={maxWidth}
		role="dialog"
		tabindex="-1"
		aria-modal="true"
		aria-label={label}
		data-testid={testid}
	>
		{#if head || foot || footStart}
			{@render head?.()}
			<div class="body" class:flush>{@render children()}</div>
			{#if foot || footStart}
				<footer class="foot">
					{#if footStart}<div class="start">{@render footStart()}</div>{/if}
					{#if foot}<div class="end">{@render foot()}</div>{/if}
				</footer>
			{/if}
		{:else}
			{@render children()}
		{/if}
	</div>
</div>

<style>
	.backdrop {
		position: fixed;
		inset: 0;
		z-index: var(--z-modal);
		display: flex;
		align-items: center;
		justify-content: center;
		padding: var(--space-16);
		background: color-mix(in srgb, var(--ink) 62%, transparent);
		backdrop-filter: blur(4px);
		cursor: default;
		overscroll-behavior: contain;
	}
	.backdrop.bare {
		z-index: var(--z-closeup);
		padding: 0;
		background: color-mix(in srgb, var(--ink) 90%, transparent);
	}
	.backdrop.above {
		z-index: var(--z-confirm);
	}
	.panel {
		width: 100%;
		max-width: var(--max-w);
		max-height: calc(100dvh - 32px);
		display: flex;
		flex-direction: column;
		background: var(--panel);
		border: 1px solid var(--line2);
		border-radius: var(--radius);
		box-shadow: var(--shadow-modal);
		outline: none;
	}
	.panel.bare {
		max-width: none;
		height: 100dvh;
		max-height: none;
		background: none;
		border: 0;
		border-radius: 0;
		box-shadow: none;
	}
	.body {
		flex: 1 1 auto;
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
		padding: var(--space-16) var(--modal-pad) var(--space-20);
	}
	.body.flush {
		display: flex;
		flex-direction: column;
		overflow: hidden;
		padding: 0;
	}
	.foot {
		flex: none;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-16);
		padding: var(--space-12) var(--modal-pad);
		border-top: 1px solid var(--line);
	}
	.start,
	.end {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8);
	}
	.start {
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.end {
		justify-content: flex-end;
		margin-left: auto;
	}
</style>
