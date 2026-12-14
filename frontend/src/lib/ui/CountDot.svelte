<script lang="ts">
	/** A count in a dot. By default a yellow dot at the top right of a poster, whose container
	 *  must be positioned; `inline` sets it in the line instead (inside a button, say), in the
	 *  side menu's gold. `word` says what is counted, for a tooltip and for a screen reader. */
	let {
		count,
		word,
		testid,
		inline = false
	}: { count: number; word: string; testid?: string; inline?: boolean } = $props();
</script>

<span class="count" class:inline title="{count} {word}" data-testid={testid}>
	<span>{count}</span> <span class="sr-only">{word}</span>
</span>

<style>
	/* A round dot (a short pill past two digits) with a dark ring, so it reads over light and
	   dark artwork alike. */
	.count {
		position: absolute;
		top: 6px;
		right: 6px;
		min-width: 22px;
		height: 22px;
		padding: 0 5px;
		display: grid;
		place-items: center;
		border-radius: var(--radius-pill);
		background: var(--warn);
		color: var(--on-warn);
		font-size: 11px;
		font-weight: 700;
		font-variant-numeric: tabular-nums;
		line-height: 1;
		box-shadow:
			0 0 0 1.5px var(--poster-shade),
			0 1px 4px var(--shadow);
	}
	.inline {
		position: static;
		min-width: 20px;
		height: 20px;
		background: var(--gold);
		color: var(--on-gold);
		box-shadow: none;
	}
</style>
