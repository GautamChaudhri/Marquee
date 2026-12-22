<script lang="ts">
	/** A small "i" that explains, in a bubble shown while it is hovered or has the focus. The
	 *  text is the button's description, so a screen reader reads it too. `span` opens the
	 *  bubble across the nearest positioned box around it (a popup's head, say) instead of
	 *  beside the "i", so it never runs off a phone's screen. */
	let {
		label,
		text,
		span = false,
		testid
	}: { label: string; text: string; span?: boolean; testid?: string } = $props();
	const uid = $props.id();
	const id = `mq-tip-${uid}`;
</script>

<span class="tip" class:span data-testid={testid}>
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
		font-size: var(--fs-count);
		font-style: italic;
		font-weight: 700;
		cursor: help;
	}
	.i:hover {
		border-color: var(--faint);
		color: var(--text);
	}
	.bubble {
		position: absolute;
		/* It opens to the left of the "i", which sits at the end of a line: a bubble to its
		   right would run off a phone's screen. */
		top: calc(100% + 6px);
		right: -6px;
		z-index: var(--z-tip);
		width: max-content;
		max-width: min(320px, 80vw);
		padding: var(--space-8) 10px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--panel2);
		box-shadow: var(--shadow-pop);
		color: var(--text);
		font-size: var(--fs-note);
		font-weight: 400;
		line-height: 1.45;
		white-space: normal;
		visibility: hidden;
		opacity: 0;
		transition: opacity 0.12s ease;
	}
	.tip.span {
		position: static;
	}
	.span .bubble {
		top: calc(100% - 4px);
		left: 16px;
		right: 16px;
		width: auto;
		max-width: none;
	}
	.tip:hover .bubble,
	.i:focus-visible + .bubble,
	.i:focus + .bubble {
		visibility: visible;
		opacity: 1;
	}
</style>
