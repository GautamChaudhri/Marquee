<script lang="ts">
	/** The taste map's place on the page, before the map exists: a quiet card marked "Coming"
	 *  with a placeholder drawing. Not a link and not a button. The map's own work turns this
	 *  into a link to /taste/map and swaps the drawing. */
	const DOTS: [number, number][] = [
		[40, 30],
		[52, 40],
		[33, 46],
		[61, 27],
		[120, 56],
		[133, 63],
		[111, 66],
		[126, 45],
		[176, 24],
		[188, 33],
		[171, 38],
		[92, 20],
		[86, 58]
	];
</script>

<section class="card" data-testid="taste-map-card">
	<div class="head">
		<h2>Taste map</h2>
		<span class="badge">Coming</span>
	</div>
	<svg class="drawing" viewBox="0 0 220 84" aria-hidden="true" preserveAspectRatio="xMidYMid meet">
		{#each DOTS as [x, y], i (i)}
			<circle cx={x} cy={y} r="3.2" />
		{/each}
	</svg>
	<p>Your posters laid out by likeness, in 2D or 3D.</p>
</section>

<style>
	.card {
		display: flex;
		flex-direction: column;
		gap: 14px;
		min-width: 0;
		padding: 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.head {
		display: flex;
		align-items: center;
		gap: 10px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 600;
	}
	.badge {
		margin-left: auto;
		padding: 2px 9px;
		border-radius: var(--radius-pill);
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-size: 11.5px;
		font-weight: 600;
	}
	.drawing {
		flex: 1;
		width: 100%;
		min-height: 96px;
		border-radius: var(--radius-sm);
		background: var(--panel2);
		opacity: 0.6;
	}
	circle {
		fill: var(--faint);
	}
	p {
		margin: 0;
		color: var(--muted);
		font-size: 13px;
	}
</style>
