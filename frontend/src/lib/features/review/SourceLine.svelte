<script lang="ts">
	import { providerLabel, sourceText } from './source.ts';

	/** Spaced in the text itself, so it reads as two facts aloud and when copied. */
	const SEPARATOR = ' · ';

	/** Where a poster came from: "Source: Mediux · Creator: name". The creator is named in
	 *  full wherever a Mediux poster is shown (Mediux's rule for integrations): a narrow tile
	 *  wraps the line, and a review card stacks the two facts. */
	let {
		provider,
		creator = null,
		label = 'Source',
		wrap = false,
		stacked = false,
		testid = 'poster-source'
	}: {
		provider: string | null | undefined;
		creator?: string | null;
		/** "Poster source" where the page already says "Source" for something else. */
		label?: string;
		/** Let a narrow tile wrap the line, so the creator is never cut off. */
		wrap?: boolean;
		/** The source on one line and the creator on the next (wrapping when long); the
		 *  second line is kept on every card, so cards stay one height. */
		stacked?: boolean;
		testid?: string;
	} = $props();
</script>

<p
	class="source"
	class:wrap
	class:stacked
	title={sourceText(provider, creator).replace(/^Source/, label)}
	data-testid={testid}
	data-provider={provider ?? 'tmdb'}
>
	<span class="fact">{label}: {providerLabel(provider)}</span>{#if creator}<span class="sep"
			>{SEPARATOR}</span
		><span class="fact">Creator: <span class="creator">{creator}</span></span>{/if}
</p>

<style>
	.source {
		min-width: 0;
		margin: 0;
		overflow: hidden;
		color: var(--muted);
		font-size: 12px;
		line-height: 1.4;
		white-space: nowrap;
		text-overflow: ellipsis;
	}
	.source.wrap {
		white-space: normal;
		overflow-wrap: anywhere;
	}
	.source.stacked {
		display: flex;
		flex-direction: column;
		min-height: 2.8em;
		white-space: normal;
		overflow-wrap: anywhere;
	}
	/* Stacked, the separator is not seen but is still read and copied. */
	.stacked .sep {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
	}
	.sep {
		color: var(--faint);
	}
	.creator {
		color: var(--text);
	}
</style>
