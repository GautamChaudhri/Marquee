<script lang="ts">
	import type { TrendPoint } from './evaluation';

	/** Every evaluation that succeeded, oldest to newest: "top pick match" as a line and "in
	 *  first three" as a fainter one. Each point carries its figures as a tooltip; with eight
	 *  points or fewer they are printed beside it, otherwise only the newest point's. The
	 *  evaluation numbers along the bottom open that evaluation's results. */
	let { points }: { points: TrendPoint[] } = $props();

	const LABEL_ALL = 8;

	// The drawing is as wide in its own units as on the screen, so its labels keep their size
	// at any width.
	let width = $state(700);
	const W = $derived(Math.max(280, Math.round(width)));
	const H = 180;
	const LEFT = 34;
	const RIGHT = 40;
	const TOP = 18;
	const BOTTOM = 30;
	/** The least room, vertically, between a point's two printed figures. */
	const APART = 13;

	const x = (i: number) =>
		points.length <= 1
			? LEFT + (W - LEFT - RIGHT) / 2
			: LEFT + (i * (W - LEFT - RIGHT)) / (points.length - 1);
	const y = (percent: number) => TOP + ((100 - percent) * (H - TOP - BOTTOM)) / 100;
	const line = (key: 'top' | 'top3') => points.map((p, i) => `${x(i)},${y(p[key])}`).join(' ');
	const labelled = (i: number) => points.length <= LABEL_ALL || i === points.length - 1;
	/** Where a point's two figures are printed: beside the dot, to its right (to its left for
	 *  the newest, at the right edge), just above its own dot unless the two would touch,
	 *  then pushed apart around their middle. */
	function labels(p: TrendPoint, i: number) {
		const last = points.length > 1 && i === points.length - 1;
		const dx = last ? -9 : 9;
		let top3 = y(p.top3) - 6;
		let top = y(p.top) - 6;
		if (Math.abs(top3 - top) < APART) {
			const mid = (top3 + top) / 2;
			// "In first three" is never lower than "top pick match", so it goes above.
			top3 = mid - APART / 2;
			top = mid + APART / 2;
		}
		return { x: x(i) + dx, anchor: last ? 'end' : 'start', top3, top };
	}

	function tip(p: TrendPoint): string {
		return `Evaluation ${p.id}: top pick match ${p.top}%, first 3 designs ${p.top3}%`;
	}

	const label = $derived(points.map(tip).join('; '));
</script>

<figure class="trend" bind:clientWidth={width}>
	<svg viewBox="0 0 {W} {H}" role="group" aria-label={label} data-testid="trend">
		{#each [0, 50, 100] as level (level)}
			<line class="grid" x1={LEFT} x2={W - RIGHT} y1={y(level)} y2={y(level)} />
			<text class="axis" x={LEFT - 8} y={y(level) + 4} text-anchor="end">{level}%</text>
		{/each}
		{#if points.length > 1}
			<polyline class="top3" points={line('top3')} />
			<polyline class="top" points={line('top')} />
		{/if}
		{#each points as point, i (point.id)}
			<g class="point" data-testid="trend-point">
				<title>{tip(point)}</title>
				<circle class="top3" cx={x(i)} cy={y(point.top3)} r="3.5" />
				<circle class="top" cx={x(i)} cy={y(point.top)} r="4.5" />
				{#if labelled(i)}
					{@const at = labels(point, i)}
					<text class="value top3" x={at.x} y={at.top3} text-anchor={at.anchor}>{point.top3}%</text>
					<text class="value top" x={at.x} y={at.top} text-anchor={at.anchor}>{point.top}%</text>
				{/if}
			</g>
			<a href="/taste/evaluations/{point.id}" aria-label="Evaluation {point.id}">
				<text class="id" x={x(i)} y={H - 4} text-anchor="middle">{point.id}</text>
			</a>
		{/each}
	</svg>
	<figcaption>
		<span><span class="key top" aria-hidden="true"></span>Top pick match</span>
		<span><span class="key top3" aria-hidden="true"></span>First 3 designs</span>
	</figcaption>
</figure>

<style>
	.trend {
		margin: 0;
	}
	svg {
		display: block;
		width: 100%;
		height: auto;
		overflow: visible;
	}
	.grid {
		stroke: var(--line);
		stroke-width: 1;
	}
	.axis,
	.id,
	.value {
		font-size: 11px;
		font-family: var(--font-sans);
		font-variant-numeric: tabular-nums;
	}
	.axis {
		fill: var(--faint);
	}
	.id {
		fill: var(--gold-copy);
	}
	a:hover .id,
	a:focus-visible .id {
		text-decoration: underline;
	}
	a:focus-visible {
		outline: 2px solid var(--text);
	}
	/* A halo in the panel's colour, so a figure stays readable where a line runs under it. */
	.value {
		paint-order: stroke;
		stroke: var(--panel);
		stroke-width: 4px;
		stroke-linejoin: round;
	}
	.value.top {
		fill: var(--text);
		font-weight: 600;
	}
	.value.top3 {
		fill: var(--muted);
	}
	polyline {
		fill: none;
		stroke-width: 2;
		stroke-linejoin: round;
	}
	polyline.top {
		stroke: var(--good);
	}
	polyline.top3 {
		stroke: color-mix(in srgb, var(--good) 40%, var(--panel));
	}
	circle.top {
		fill: var(--good);
	}
	circle.top3 {
		fill: color-mix(in srgb, var(--good) 40%, var(--panel));
	}
	figcaption {
		display: flex;
		flex-wrap: wrap;
		gap: 6px 18px;
		margin-top: 10px;
		font-size: 12.5px;
		color: var(--muted);
	}
	figcaption > span {
		display: inline-flex;
		align-items: center;
		gap: 7px;
	}
	.key {
		width: 14px;
		height: 3px;
		border-radius: 2px;
	}
	.key.top {
		background: var(--good);
	}
	.key.top3 {
		background: color-mix(in srgb, var(--good) 40%, var(--panel));
	}
</style>
