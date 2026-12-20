<script lang="ts">
	import { providerLabel } from './source.ts';

	/** Spaced in the text itself, so it reads as two facts aloud and when copied. */
	const SEPARATOR = ' · ';

	/** Where a poster came from, on one line: "Source: Mediux · Creator: name". The creator
	 *  is named wherever a Mediux poster is shown (Mediux's rule for integrations). */
	let {
		provider,
		creator = null,
		testid = 'poster-source'
	}: { provider: string | null | undefined; creator?: string | null; testid?: string } = $props();
</script>

<p class="source" data-testid={testid} data-provider={provider ?? 'tmdb'}>
	Source: {providerLabel(provider)}{#if creator}<span class="sep">{SEPARATOR}</span>Creator:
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
	.sep {
		color: var(--faint);
	}
	.creator {
		color: var(--text);
	}
</style>
