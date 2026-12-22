<script lang="ts">
	import type { Movie } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import { thumbnailUrl } from './poster';

	/** One movie of the Library: its poster over its title and year. It opens the movie's page;
	 *  while movies are being selected (`selectable`) it is a button that selects this one. */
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
			<PosterPlaceholder fill label={movie.poster ? 'Poster not loaded' : 'No poster'} />
		{/if}
		{#if movie.poster_origin === 'marquee'}
			<span class="mark origin"
				><Badge tone="gold" filled title="Origin: Marquee">Marquee</Badge></span
			>
		{/if}
		{#if !movie.has_file}
			<span class="mark file"><Badge filled title="Movie file: None">Unavailable</Badge></span>
		{/if}
		{#if movie.awaiting_review}
			<StatusDot label="Awaiting review" testid="review-dot" />
		{/if}
		{#if selectable && movie.has_file}
			<span class="check" class:checked={selected} aria-hidden="true"
				>{#if selected}<Icon name="check" size={14} stroke={3} />{/if}</span
			>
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
		title={movie.has_file ? undefined : 'Movie file: None'}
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
		gap: var(--space-6);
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
		opacity: var(--disabled-opacity);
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
	.tile:hover:not(:disabled) .frame {
		border-color: var(--faint);
	}
	/* Outside the frame, so the picture keeps its size. */
	.tile.selected .frame {
		outline: 2px solid var(--gold);
	}
	img {
		width: 100%;
		height: 100%;
		object-fit: cover;
		display: block;
	}
	.mark {
		position: absolute;
		left: var(--space-6);
		display: flex;
	}
	.origin {
		top: var(--space-6);
	}
	.file {
		bottom: var(--space-6);
	}
	.check {
		position: absolute;
		right: var(--space-6);
		bottom: var(--space-6);
		display: grid;
		place-items: center;
		width: 22px;
		height: 22px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: color-mix(in srgb, var(--panel) 88%, transparent);
		color: var(--selected-text);
	}
	.check.checked {
		border-color: var(--selected-border);
		background: var(--selected-bg);
	}
	.caption {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.title {
		font-size: var(--fs-control);
		font-weight: 600;
		line-height: 1.35;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* A fixed height, so a tile with no year is as tall as one with a year. */
	.year {
		height: 1.35em;
		font-size: var(--fs-note);
		line-height: 1.35;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
</style>
