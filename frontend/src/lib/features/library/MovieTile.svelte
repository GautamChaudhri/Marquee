<script lang="ts">
	import type { Movie } from '#lib/api/types.ts';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import { thumbnailUrl } from './poster';

	let {
		movie,
		selectable = false,
		selected = false,
		onToggle
	}: {
		movie: Movie;
		selectable?: boolean;
		selected?: boolean;
		onToggle?: (movieId: number) => void;
	} = $props();
	let broken = $state(false);
</script>

{#snippet tileBody()}
	<div class="frame">
		{#if movie.poster && !broken}
			<img
				src={thumbnailUrl(movie.poster, 320)}
				alt=""
				loading="lazy"
				decoding="async"
				width="320"
				height="480"
				onerror={() => (broken = true)}
			/>
		{:else}
			<div class="none">
				<span>{movie.poster ? 'Poster unavailable' : 'No poster'}</span>
			</div>
		{/if}
		{#if movie.poster_origin === 'marquee'}
			<span class="mark" title="Poster source: Marquee">Marquee</span>
		{/if}
		{#if !movie.has_file}
			<span class="mark unavailable" title="No movie file on disk">Unavailable</span>
		{/if}
		{#if movie.awaiting_review}
			<StatusDot label="Awaiting review" testid="review-dot" />
		{/if}
		{#if selectable && movie.has_file}
			<span class="check" class:checked={selected} aria-hidden="true">{selected ? '✓' : ''}</span>
		{/if}
	</div>
	<div class="caption">
		<span class="title">{movie.title}</span>
		<span class="year">{movie.year ?? ''}</span>
	</div>
{/snippet}

{#if selectable}
	<button
		type="button"
		class="tile selectable"
		class:selected
		disabled={!movie.has_file}
		aria-pressed={selected}
		title={movie.has_file ? undefined : 'No file on disk'}
		onclick={() => onToggle?.(movie.id)}
		data-testid="movie-tile"
	>
		{@render tileBody()}
	</button>
{:else}
	<a class="tile" href="/movies/{movie.id}" data-testid="movie-tile">
		{@render tileBody()}
	</a>
{/if}

<style>
	.tile {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
		text-align: left;
	}
	button.tile {
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		cursor: pointer;
	}
	button.tile:disabled {
		opacity: 0.55;
		cursor: not-allowed;
	}
	.frame {
		position: relative;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--panel2);
		border: 1px solid var(--line);
	}
	.tile:hover .frame {
		border-color: var(--faint);
	}
	.tile.selected .frame {
		border: 2px solid var(--gold);
	}
	img {
		width: 100%;
		height: 100%;
		object-fit: cover;
		display: block;
	}
	.none {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		padding: 8px;
		text-align: center;
		color: var(--faint);
		font-size: 12px;
		border: 1px dashed var(--line2);
		border-radius: var(--radius-sm);
	}
	.mark {
		position: absolute;
		top: 6px;
		left: 6px;
		padding: 2px 7px;
		border-radius: var(--radius-pill);
		background: var(--gold);
		color: var(--on-gold);
		font-size: 10.5px;
		font-weight: 700;
		letter-spacing: 0.02em;
	}
	.mark.unavailable {
		top: auto;
		bottom: 6px;
		background: var(--panel);
		color: var(--muted);
		border: 1px solid var(--line2);
		font-weight: 600;
	}
	.check {
		position: absolute;
		bottom: 6px;
		right: 6px;
		width: 22px;
		height: 22px;
		border-radius: var(--radius-pill);
		border: 1.5px solid var(--line2);
		background: color-mix(in srgb, var(--ink) 80%, transparent);
		color: var(--on-gold);
		display: grid;
		place-items: center;
		font-size: 12px;
		font-weight: 700;
	}
	.check.checked {
		background: var(--gold);
		border-color: var(--gold);
	}
	.caption {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.title {
		font-size: 12.5px;
		font-weight: 550;
		line-height: 1.35;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* A fixed line height, so a tile with no year is as tall as one with a year. */
	.year {
		height: 1.35em;
		font-size: 11.5px;
		line-height: 1.35;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
</style>
