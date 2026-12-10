<script lang="ts" module>
	let next = 0;
</script>

<script lang="ts">
	/** A small "i" that explains, in a bubble shown while it is hovered or has the focus. The
	 *  text is the button's description, so a screen reader reads it too. */
	let { label, text, testid }: { label: string; text: string; testid?: string } = $props();
	const id = `mq-tip-${(next += 1)}`;
</script>

<span class="tip" data-testid={testid}>
	<button type="button" class="i" aria-label={label} aria-describedby={id}>i</button>
	<span class="bubble" role="tooltip" {id}>{text}</span>
</span>

<style>
	.tip {
		position: relative;
		display: inline-flex;
	}
	.i {
		display: grid;
		place-items: center;
		width: 18px;
		height: 18px;
		padding: 0;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel2);
		color: var(--muted);
		font-size: 11px;
		font-style: italic;
		font-weight: 700;
		cursor: help;
	}
	.i:focus-visible {
		outline: 2px solid var(--text);
		outline-offset: 2px;
	}
	.bubble {
		position: absolute;
		/* It opens to the left of the "i", which sits at the end of a line: a bubble to its
		   right would run off a phone's screen. */
		top: calc(100% + 6px);
		right: -6px;
		z-index: 20;
		width: max-content;
		max-width: min(320px, 80vw);
		padding: 8px 10px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--panel2);
		box-shadow: 0 8px 24px var(--shadow);
		color: var(--text);
		font-size: 12px;
		font-weight: 400;
		line-height: 1.45;
		white-space: normal;
		visibility: hidden;
		opacity: 0;
		transition: opacity 0.12s ease;
	}
	.tip:hover .bubble,
	.i:focus-visible + .bubble,
	.i:focus + .bubble {
		visibility: visible;
		opacity: 1;
	}
</style>
