<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A small pill that carries one fact: a state ("Up to date"), an outcome ("Top pick"),
	 *  or what something changed ("Added"). `tone` colours it from the app's tokens; `token`
	 *  names any other colour token instead (the taste outcomes' `--land-*`). */
	let {
		tone = 'neutral',
		token = null,
		title = null,
		testid,
		children
	}: {
		tone?: 'neutral' | 'good' | 'warn' | 'low' | 'bad' | 'info';
		token?: string | null;
		title?: string | null;
		testid?: string;
		children: Snippet;
	} = $props();
</script>

<span
	class="badge {tone}"
	class:token={token !== null}
	style:--badge={token ? `var(${token})` : undefined}
	title={title ?? undefined}
	data-testid={testid}>{@render children()}</span
>

<style>
	.badge {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 1px 9px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		color: var(--muted);
		font-size: 11.5px;
		font-weight: 500;
		line-height: 1.6;
		white-space: nowrap;
	}
	.good {
		color: var(--good);
		border-color: color-mix(in srgb, var(--good) 45%, transparent);
	}
	.warn {
		color: var(--warn-copy);
		border-color: color-mix(in srgb, var(--warn) 55%, transparent);
	}
	.low {
		color: var(--low);
		border-color: color-mix(in srgb, var(--low) 50%, transparent);
	}
	.bad {
		color: var(--bad);
		border-color: color-mix(in srgb, var(--bad) 50%, transparent);
	}
	.info {
		color: var(--info);
		border-color: color-mix(in srgb, var(--info) 50%, transparent);
	}
	/* A colour token of its own: a border, a faint wash, and a dot in that colour, the words
	   in the text colour, so any shade reads in either theme. */
	.token {
		color: var(--text);
		border-color: color-mix(in srgb, var(--badge) 75%, transparent);
		background: color-mix(in srgb, var(--badge) 16%, transparent);
	}
	.token::before {
		content: '';
		width: 8px;
		height: 8px;
		border-radius: 2px;
		background: var(--badge);
	}
</style>
