<script lang="ts">
	/** The sign over the setup pages, and in a small form over the sign-in card: the name
	 *  between two rows of bulbs, and a reader board beneath saying where the visitor is.
	 *
	 *  The bulbs chase once when the sign first shows and once each time `chase` goes up (a
	 *  step completed), along the top row and back along the bottom, then rest lit. Nothing
	 *  loops, and under reduced motion they are simply lit. Each bulb's place in the chase is
	 *  an inline `style` attribute, which the page's policy allows; the rest is tokens. */
	let {
		board,
		size = 'large',
		headed = false,
		chase = 0
	}: {
		/** The reader board's line ("Setup", "Step 2 of 5: Library", "Sign in"). */
		board: string;
		size?: 'large' | 'small';
		/** The board is the page's heading, in place of the name: an error's message. */
		headed?: boolean;
		/** Raise it to play the chase again. */
		chase?: number;
	} = $props();

	const count = $derived(size === 'large' ? 25 : 13);
	const top = $derived(Array.from({ length: count }, (_, index) => index));
	// The bottom row carries on from where the top row ended, right to left.
	const bottom = $derived(top.map((index) => count + (count - 1 - index)));
</script>

<header class="sign {size}" data-testid="marquee-sign">
	{#key chase}
		<div class="bulbs" aria-hidden="true">
			{#each top as order (order)}<span class="bulb" style:--order={order}></span>{/each}
		</div>
	{/key}
	<svelte:element this={headed ? 'p' : 'h1'} class="name">Marquee</svelte:element>
	{#key chase}
		<div class="bulbs" aria-hidden="true">
			{#each bottom as order (order)}<span class="bulb" style:--order={order}></span>{/each}
		</div>
	{/key}
	{#if headed}
		<h1 class="board" data-testid="reader-board">{board}</h1>
	{:else}
		<p class="board" aria-live="polite" data-testid="reader-board">{board}</p>
	{/if}
</header>

<style>
	/* A framed box: the panel's edge, then a gold rule inset from it, as a sign's frame. */
	.sign {
		--bulb: 9px;
		--step: 26ms;
		position: relative;
		container-type: inline-size;
		padding: 18px 22px 20px;
		background: var(--ink2);
		border: 1px solid var(--line2);
		border-radius: 16px;
		box-shadow:
			inset 0 0 0 5px var(--ink2),
			inset 0 0 0 6px var(--gold-deep);
		text-align: center;
	}
	.small {
		--bulb: 7px;
		--step: 34ms;
		padding: 13px 16px 14px;
		border-radius: 13px;
		box-shadow:
			inset 0 0 0 4px var(--ink2),
			inset 0 0 0 5px var(--gold-deep);
	}

	.bulbs {
		display: flex;
		justify-content: space-between;
		padding: 0 8px;
	}
	.bulb {
		width: var(--bulb);
		height: var(--bulb);
		border-radius: var(--radius-pill);
		background: var(--gold);
		box-shadow:
			0 0 0 2px var(--gold-soft),
			0 0 7px var(--gold-soft);
		animation: chase 360ms cubic-bezier(0.2, 0.7, 0.3, 1) both;
		animation-delay: calc(var(--order) * var(--step));
	}
	/* Unlit until the wave reaches it, a flare as it passes, then lit. */
	@keyframes chase {
		0% {
			opacity: 0.22;
			transform: scale(0.8);
			box-shadow: none;
		}
		45% {
			opacity: 1;
			transform: scale(1.45);
			box-shadow:
				0 0 0 3px var(--gold-soft),
				0 0 14px var(--gold);
		}
		100% {
			opacity: 1;
			transform: none;
			box-shadow:
				0 0 0 2px var(--gold-soft),
				0 0 7px var(--gold-soft);
		}
	}
	/* On a narrow sign every other bulb, so they keep their spacing. */
	@container (max-width: 520px) {
		.large .bulb:nth-child(even) {
			display: none;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.bulb {
			animation: none;
		}
	}

	/* The name: heavy and widely set, as sign letters are; the tracking's trailing space is
	   given back on the left so the word sits in the middle. */
	.name {
		margin: 14px 0;
		padding-left: 0.24em;
		font-size: clamp(36px, 8.5vw, 62px);
		font-weight: 800;
		font-stretch: 112%;
		letter-spacing: 0.24em;
		line-height: 1;
		text-transform: uppercase;
		color: var(--gold-copy);
		text-shadow: 0 0 22px var(--gold-soft);
	}
	.small .name {
		margin: 9px 0;
		font-size: 26px;
	}

	/* The reader board: a lit strip with the letters on rails, dark on light in the dark
	   theme and light on dark in the light one. */
	.board {
		margin: 18px 0 0;
		padding: 10px 14px;
		border-radius: var(--radius-xs);
		background:
			linear-gradient(var(--line2), var(--line2)) top 4px left 8px / calc(100% - 16px) 1px no-repeat,
			linear-gradient(var(--line2), var(--line2)) bottom 4px left 8px / calc(100% - 16px) 1px
				no-repeat,
			var(--text);
		color: var(--ink);
		font-size: 17px;
		font-weight: 750;
		letter-spacing: 0.07em;
		line-height: 1.3;
		overflow-wrap: anywhere;
	}
	.small .board {
		margin-top: 12px;
		padding: 8px 12px;
		font-size: 14px;
	}
</style>
