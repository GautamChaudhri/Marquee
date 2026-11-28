<script lang="ts">
	import type { TrendPoint } from './evaluation';

	/** Every evaluation that succeeded, oldest to newest: "top pick is your design" as a line,
	 *  and "in the first three" as a fainter one, each point labelled with its evaluation's
	 *  number. One evaluation is one point and no line. */
	let { points }: { points: TrendPoint[] } = $props();

	// The drawing is as wide in its own units as on the screen, so its labels keep their size
	// at any width.
	let width = $state(700);
	const W = $derived(Math.max(280, Math.round(width)));
	const H = 170;
	const LEFT = 34;
	const RIGHT = 16;
	const TOP = 16;
	const BOTTOM = 26;

	const x = (i: number) =>
		points.length <= 1
			? LEFT + (W - LEFT - RIGHT) / 2
			: LEFT + (i * (W - LEFT - RIGHT)) / (points.length - 1);
	const y = (percent: number) => TOP + ((100 - percent) * (H - TOP - BOTTOM)) / 100;
	const line = (key: 'top' | 'top3') => points.map((p, i) => `${x(i)},${y(p[key])}`).join(' ');

	const label = $derived(
		points.map((p) => `Evaluation ${p.id}: top pick ${p.top}%, first three ${p.top3}%`).join('; ')
	);
</script>

<figure class="trend" bind:clientWidth={width}>
	<svg viewBox="0 0 {W} {H}" role="img" aria-label={label} data-testid="trend">
		{#each [0, 50, 100] as level (level)}
			<line class="grid" x1={LEFT} x2={W - RIGHT} y1={y(level)} y2={y(level)} />
			<text class="axis" x={LEFT - 8} y={y(level) + 4} text-anchor="end">{level}%</text>
		{/each}
		{#if points.length > 1}
			<polyline class="top3" points={line('top3')} />
			<polyline class="top" points={line('top')} />
		{/if}
		{#each points as point, i (point.id)}
			<circle class="top3" cx={x(i)} cy={y(point.top3)} r="3" />
			<circle class="top" cx={x(i)} cy={y(point.top)} r="4" />
			<text class="id" x={x(i)} y={H - 8} text-anchor="middle">{point.id}</text>
		{/each}
	</svg>
	<figcaption>
		<span><span class="key top" aria-hidden="true"></span>Top pick is your design</span>
		<span><span class="key top3" aria-hidden="true"></span>In the first three</span>
		<span class="axisname">Evaluation number along the bottom</span>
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
	.id {
		fill: var(--faint);
		font-size: 11px;
		font-family: var(--font-sans);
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
	.axisname {
		color: var(--faint);
	}
</style>
