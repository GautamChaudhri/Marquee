<script lang="ts">
	/** What stands where a movie's tile will be: as tall as the tile, caption and all, so the
	 *  grid does not move when the movies come in. */
</script>

<div class="tile" aria-hidden="true" data-testid="loading-tile">
	<div class="frame"></div>
	<div class="caption"><span class="title"></span><span class="year"></span></div>
</div>

<style>
	.tile {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		animation: mq-pulse 1.4s ease-in-out infinite;
	}
	.frame {
		aspect-ratio: 2 / 3;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	/* The two lines of a tile's caption (MovieTile), each a bar in the middle of its line. */
	.caption {
		display: flex;
		flex-direction: column;
	}
	span {
		border-radius: var(--radius-xs);
		background: var(--panel2);
		background-clip: content-box;
	}
	.title {
		width: 80%;
		height: calc(var(--fs-control) * 1.35);
		padding: var(--space-4) 0;
	}
	.year {
		width: 30%;
		height: calc(var(--fs-note) * 1.35);
		padding: var(--space-4) 0;
	}
</style>
