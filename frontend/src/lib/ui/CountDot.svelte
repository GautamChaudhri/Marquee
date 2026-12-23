<script lang="ts">
	/** A count in a gold dot. By default at the top right of a poster, whose container must be
	 *  positioned; `inline` sets it in the line instead (inside a button or a menu row).
	 *  `label` says what is counted, for a tooltip and for a screen reader ("Variants: 3");
	 *  `tooltip` false keeps it to the screen reader. */
	let {
		count,
		label,
		testid,
		inline = false,
		tooltip = true
	}: {
		count: number;
		label: string;
		testid?: string;
		inline?: boolean;
		tooltip?: boolean;
	} = $props();
</script>

<span
	class="count"
	class:inline
	title={tooltip ? `${label}: ${count}` : undefined}
	data-testid={testid}
>
	<span class="sr-only">{label}:</span> <span>{count}</span>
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
		background: var(--gold);
		color: var(--on-gold);
		font-size: var(--fs-count);
		font-weight: 700;
		font-variant-numeric: tabular-nums;
		line-height: 1;
		box-shadow:
			0 0 0 1.5px var(--poster-shade),
			var(--shadow-dot);
	}
	.inline {
		position: static;
		display: inline-grid;
		min-width: 20px;
		height: 20px;
		box-shadow: none;
	}
</style>
