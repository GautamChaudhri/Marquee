<script lang="ts">
	import { providerLabel, sourceText } from './source.ts';

	/** Spaced in the text itself, so it reads as two facts aloud and when copied. */
	const SEPARATOR = ' · ';

	/** Where a poster came from, on one line: "Source: Mediux · Creator: name". The creator
	 *  is named wherever a Mediux poster is shown (Mediux's rule for integrations). */
	let {
		provider,
		creator = null,
		label = 'Source',
		wrap = false,
		testid = 'poster-source'
	}: {
		provider: string | null | undefined;
		creator?: string | null;
		/** "Poster source" where the page already says "Source" for something else. */
		label?: string;
		/** Let a narrow tile wrap the line, so the creator is never cut off. */
		wrap?: boolean;
		testid?: string;
	} = $props();
</script>

<p
	class="source"
	class:wrap
	title={sourceText(provider, creator).replace(/^Source/, label)}
	data-testid={testid}
	data-provider={provider ?? 'tmdb'}
>
	{label}: {providerLabel(provider)}{#if creator}<span class="sep">{SEPARATOR}</span>Creator:
		<span class="creator">{creator}</span>{/if}
</p>

<style>
	.source {
		min-width: 0;
		margin: 0;
		overflow: hidden;
		color: var(--muted);
		font-size: 12px;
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
