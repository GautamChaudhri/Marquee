<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A small line of its own: what applies, what a test found, why something is refused.
	 *  Grey unless the line itself is good, a warning, or bad news. Under a control in a Field
	 *  or a Row, use their `note` and `error`, which the control is described by. `live` reads
	 *  a changing line aloud. */
	let {
		tone = 'muted',
		id,
		live = false,
		testid,
		children
	}: {
		tone?: 'muted' | 'good' | 'warn' | 'bad';
		id?: string;
		live?: boolean;
		testid?: string;
		children: Snippet;
	} = $props();
</script>

<span
	class="line {tone}"
	{id}
	role={live ? 'status' : undefined}
	aria-live={live ? 'polite' : undefined}
	data-testid={testid}>{@render children()}</span
>

<style>
	.line {
		display: block;
		min-width: 0;
		color: var(--faint);
		font-size: var(--fs-note);
		overflow-wrap: anywhere;
	}
	.good {
		color: var(--good);
	}
	.warn {
		color: var(--warn-copy);
	}
	.bad {
		color: var(--bad);
	}
</style>
