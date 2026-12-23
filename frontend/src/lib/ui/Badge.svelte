<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A small pill that carries one fact: a state ("Up to date"), an outcome ("Top pick"),
	 *  or what something changed ("Added"). `tone` colours it from the app's tokens; `token`
	 *  names any other colour token instead (the taste outcomes' `--land-*`). `filled` is the
	 *  solid form, for a mark that sits on a poster or must be seen first. `wrap` lets its words
	 *  take a second line, for a place narrower than they are. */
	let {
		tone = 'neutral',
		token = null,
		filled = false,
		wrap = false,
		title = null,
		testid,
		children
	}: {
		tone?: 'neutral' | 'gold' | 'good' | 'warn' | 'low' | 'bad' | 'info' | 'queue' | 'purple';
		token?: string | null;
		filled?: boolean;
		wrap?: boolean;
		title?: string | null;
		testid?: string;
		children: Snippet;
	} = $props();
</script>

<span
	class="badge {tone}"
	class:token={token !== null}
	class:filled
	class:wrap
	style:--badge={token ? `var(${token})` : undefined}
	title={title ?? undefined}
	data-testid={testid}>{@render children()}</span
>

<style>
	/* A tone gives its colour, the colour of words in it, and of words on it. */
	.badge {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
		padding: 1px 9px;
		border-radius: var(--radius-pill);
		border: 1px solid;
		border-color: color-mix(in srgb, var(--tone) var(--tone-border), transparent);
		background: color-mix(in srgb, var(--tone) var(--tone-fill), var(--panel));
		color: var(--words);
		font-size: var(--fs-label);
		font-weight: 500;
		line-height: 1.6;
		white-space: nowrap;
	}
	.neutral {
		border-color: var(--line2);
		background: none;
		color: var(--muted);
	}
	.gold {
		--tone: var(--gold);
		--words: var(--gold-copy);
		--on-tone: var(--on-gold);
	}
	.good {
		--tone: var(--good);
		--words: var(--good);
		--on-tone: var(--on-good);
	}
	.warn {
		--tone: var(--warn);
		--words: var(--warn-copy);
		--on-tone: var(--on-warn);
	}
	.low {
		--tone: var(--low);
		--words: var(--low);
		--on-tone: var(--on-low);
	}
	.bad {
		--tone: var(--bad);
		--words: var(--bad);
		--on-tone: var(--on-bad);
	}
	.info {
		--tone: var(--info);
		--words: var(--info);
		--on-tone: var(--on-info);
	}
	/* The dim blue of what waits its turn; as words it needs a lighter one to be read. */
	.queue {
		--tone: var(--queue);
		--words: color-mix(in srgb, var(--queue) 65%, var(--text));
		--on-tone: var(--on-queue);
	}
	.purple {
		--tone: var(--purple);
		--words: var(--purple);
		--on-tone: var(--on-purple);
	}
	/* A card's corner: a pill's would cut into a second line. */
	.wrap {
		border-radius: var(--radius);
		line-height: 1.35;
		padding-block: 3px;
		white-space: normal;
	}
	/* A colour token of its own: toned like the rest, with a square in that colour and the
	   words in the text colour, so any shade reads in either theme. Filled, the words are
	   black or white, whichever has the higher contrast with the token (they swap at a
	   lightness of 49.4, where both have 4.58:1). */
	.token {
		--tone: var(--badge);
		--words: var(--text);
		--on-tone: lab(from var(--badge) calc((49.4 - l) * 1000) 0 0);
		border-color: color-mix(in srgb, var(--tone) var(--tone-border), transparent);
		background: color-mix(in srgb, var(--tone) var(--tone-fill), var(--panel));
		color: var(--words);
	}
	.token::before {
		content: '';
		width: 8px;
		height: 8px;
		border-radius: calc(var(--radius-xs) / 2);
		background: var(--badge);
	}
	.filled.token::before {
		display: none;
	}
	.filled {
		border-color: transparent;
		background: var(--tone);
		color: var(--on-tone);
		font-weight: 600;
	}
	.filled.neutral:not(.token) {
		border-color: var(--line2);
		background: var(--panel2);
		color: var(--text);
	}
</style>
