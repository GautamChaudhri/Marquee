<script lang="ts">
	/** A small filled dot saying something is in some state. By default a gold dot at the top
	 *  right of a poster, whose container must be positioned; `inline` sets it in the line
	 *  instead (beside a status word, or a menu entry). `tone` picks its colour. `label` is
	 *  its tooltip and its screen-reader text; `quiet` leaves the text out for a reader when
	 *  the word beside the dot already says it. */
	let {
		label,
		testid,
		tone = 'gold',
		inline = false,
		quiet = false
	}: {
		label: string;
		testid?: string;
		tone?: 'gold' | 'good' | 'bad' | 'muted' | 'info' | 'warn';
		inline?: boolean;
		quiet?: boolean;
	} = $props();
</script>

<span
	class="dot {tone}"
	class:inline
	title={label}
	data-testid={testid}
	aria-hidden={quiet || undefined}
>
	{#if !quiet}<span class="sr-only">{label}</span>{/if}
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
	.good {
		background: var(--good);
	}
	.bad {
		background: var(--bad);
	}
	.muted {
		background: var(--faint);
	}
	.info {
		background: var(--info);
	}
	.warn {
		background: var(--warn);
	}
	/* In the line: smaller, no ring, centred on the text beside it. */
	.inline {
		position: static;
		display: inline-block;
		flex: none;
		width: 8px;
		height: 8px;
		box-shadow: none;
		vertical-align: middle;
	}
</style>
