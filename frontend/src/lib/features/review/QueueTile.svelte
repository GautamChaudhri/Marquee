<script lang="ts">
	import type { PendingReview } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';

	let { item }: { item: PendingReview } = $props();

	/** The run ranked nothing: no top pick to show, and the box says so instead of counts. */
	const nothing = $derived((item.ranked ?? 0) === 0);
</script>

<!-- One run in the gallery: only its pick, the top-ranked poster. Under it a quiet line gives
     how many designs the run's ranked posters make and how many posters there are, then the
     title and year. The title comes first in the markup, so the tile is read out by its title;
     `order` draws the poster and the counts above it. -->
<li data-testid="review-tile">
	<a class="tile" href="/review/{item.run_id}">
		<span class="caption">
			<span class="name">{item.title}</span>
			<span class="year">{item.year ?? ''}</span>
		</span>
		{#if !nothing}
			<span class="counts" data-testid="tile-counts">
				<span class="designs">Designs: {item.designs}</span>
				<span class="sep" aria-hidden="true">·</span>
				<span class="posters">Posters: {item.ranked}</span>
			</span>
		{/if}
		<span class="frame">
			{#if nothing}
				<PosterPlaceholder fill label="No ranked posters" />
			{:else if item.pick_image_url}
				<img
					src={item.pick_image_url}
					alt=""
					width="500"
					height="750"
					loading="lazy"
					decoding="async"
				/>
			{:else}
				<PosterPlaceholder fill label="File not downloaded" />
			{/if}
			{#if item.blind || item.policy_deployed}
				<span class="marks">
					{#if item.blind}<Badge tone="good" filled>Blind</Badge>{/if}
					{#if item.policy_deployed}
						<Badge tone="warn" filled wrap>Deployed by: Deploy policy</Badge>
					{/if}
				</span>
			{/if}
		</span>
	</a>
</li>

<style>
	.tile {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	.frame {
		order: 0;
		position: relative;
		display: block;
		aspect-ratio: 2 / 3;
		overflow: hidden;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.tile:hover .frame {
		border-color: var(--faint);
	}
	img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.marks {
		position: absolute;
		inset: auto var(--space-6) var(--space-6);
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4);
	}
	/* Two quiet tints, so the two numbers read apart without pulling the eye off the poster. */
	.counts {
		order: 1;
		display: flex;
		flex-wrap: wrap;
		gap: 0 var(--space-6);
		font-size: var(--fs-label);
		line-height: 1.3;
		font-variant-numeric: tabular-nums;
	}
	.designs {
		color: color-mix(in srgb, var(--gold-copy) 62%, var(--muted));
	}
	.posters {
		color: color-mix(in srgb, var(--info) 62%, var(--muted));
	}
	.sep {
		color: var(--faint);
	}
	.caption {
		order: 2;
		display: flex;
		flex-direction: column;
		min-width: 0;
		font-size: var(--fs-control);
		line-height: 1.3;
	}
	.name {
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.year {
		color: var(--muted);
		font-size: var(--fs-note);
	}
</style>
