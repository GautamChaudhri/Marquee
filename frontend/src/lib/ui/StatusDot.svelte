<script lang="ts">
	/** A small filled dot at the top right of a poster, saying the poster is in some state.
	 *  Its container must be positioned. `label` is its tooltip and its screen-reader text. */
	let { label, testid }: { label: string; testid?: string } = $props();
</script>

<span class="dot" title={label} data-testid={testid}>
	<span class="sr-only">{label}</span>
</span>

<style>
	/* The side menu's count colour, with CountDot's dark ring so it reads on any artwork. */
	.dot {
		position: absolute;
		top: 7px;
		right: 7px;
		width: 12px;
		height: 12px;
		border-radius: var(--radius-pill);
		background: var(--gold);
		box-shadow:
			0 0 0 2px var(--poster-shade),
			0 1px 4px var(--shadow);
	}
</style>
