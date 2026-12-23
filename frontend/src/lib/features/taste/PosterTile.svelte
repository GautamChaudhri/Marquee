<script lang="ts">
	import type { Exemplar } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import { exemplarMarker } from './taste';

	/** One poster the profile learns from: its picture and title, and a marker only where it
	 *  is not the common case (from an answer, or disliked). One no longer used is dimmed. The
	 *  whole tile is a button. */
	let {
		exemplar,
		selected = false,
		onclick
	}: { exemplar: Exemplar; selected?: boolean; onclick: () => void } = $props();

	const marker = $derived(exemplarMarker(exemplar));
	const ended = $derived(exemplar.state !== 'active');
	const ENDINGS: Record<string, string> = {
		superseded: ', replaced',
		revoked: ', undone',
		removed: ', removed'
	};
	const ending = $derived(ENDINGS[exemplar.state] ?? '');
</script>

<button
	class="tile"
	class:ended
	class:selected
	type="button"
	{onclick}
	aria-pressed={selected}
	aria-label="{exemplar.title}{marker ? `, ${marker.toLowerCase()}` : ''}{ending}"
	data-testid="exemplar"
	data-exemplar={exemplar.id}
>
	<span class="frame">
		<img
			src="{exemplar.image_url}?width=160"
			srcset="{exemplar.image_url}?width=160 1x, {exemplar.image_url}?width=320 2x"
			alt=""
			width="160"
			height="240"
			loading="lazy"
		/>
		{#if marker}<span class="marker"
				><Badge filled tone={marker === 'Disliked' ? 'bad' : 'neutral'}>{marker}</Badge></span
			>{/if}
	</span>
	<span class="title">{exemplar.title}</span>
</button>

<style>
	.tile {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		width: 100%;
		min-width: 0;
		padding: 0;
		border: 0;
		background: none;
		color: var(--text);
		text-align: left;
		font: inherit;
	}
	.frame {
		position: relative;
		display: block;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		outline: 2px solid transparent;
		outline-offset: 2px;
	}
	.tile:hover .frame {
		outline-color: var(--faint);
	}
	.tile.selected .frame {
		outline-color: var(--gold);
	}
	img {
		display: block;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
	}
	.ended img {
		opacity: 0.45;
	}
	.marker {
		position: absolute;
		left: var(--space-6);
		bottom: var(--space-6);
		display: grid;
	}
	.title {
		font-size: var(--fs-note);
		color: var(--muted);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.ended .title {
		color: var(--faint);
	}
</style>
