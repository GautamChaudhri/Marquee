<script lang="ts">
	import { providerLabel, sourceText } from './source.ts';

	/** Spaced in the text itself, so it reads as two facts aloud and when copied. */
	const SEPARATOR = ' · ';

	/** Where a poster came from: "Source: Mediux · Creator: name". It stands beside the
	 *  poster being looked at (the preview, a design's popup, the movie's own poster), not
	 *  under each card of a grid. A Mediux creator is named in full there: a narrow place
	 *  wraps the line. */
	let {
		provider,
		creator = null,
		wrap = false,
		testid = 'poster-source'
	}: {
		provider: string | null | undefined;
		creator?: string | null;
		/** Let a narrow place wrap the line, so the creator is never cut off. */
		wrap?: boolean;
		testid?: string;
	} = $props();
</script>

<p
	class="source"
	class:wrap
	title={sourceText(provider, creator)}
	data-testid={testid}
	data-provider={provider ?? 'tmdb'}
>
	<span class="fact">Source: {providerLabel(provider)}</span>{#if creator}<span class="sep"
			>{SEPARATOR}</span
		><span class="fact">Creator: <span class="creator">{creator}</span></span>{/if}
</p>

<style>
	.source {
		min-width: 0;
		margin: 0;
		overflow: hidden;
		color: var(--muted);
		font-size: var(--fs-note);
		line-height: 1.4;
		white-space: nowrap;
		text-overflow: ellipsis;
	}
	.source.wrap {
		white-space: normal;
		overflow-wrap: anywhere;
	}
	.sep {
		color: var(--faint);
	}
	.creator {
		color: var(--text);
	}
</style>
