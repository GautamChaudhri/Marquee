<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { TasteMap } from '#lib/api/types.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';

	/** The taste map's place on the Taste page: a link to /taste/map in every state, with a
	 *  small still picture of the real 2D layout once the map exists, and a placeholder
	 *  drawing before. `version` changes when the profile may have (a build, a rebuild). */
	let { version }: { version: number } = $props();

	const PLACEHOLDER: [number, number][] = [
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
	const W = 220;
	const H = 84;
	const MOST = 800;

	let map = $state<TasteMap | null>(null);

	async function load(asked: number) {
		const result = await call(api.GET('/api/taste/map'));
		if (asked === version && result.ok) map = result.data;
	}

	$effect(() => {
		void load(version);
	});

	const ready = $derived(map?.state === 'ready' && map.points.length > 0);
	/** The 2D positions fitted into the drawing, at most `MOST` of them. */
	const dots = $derived.by((): [number, number][] => {
		if (!map || !ready) return PLACEHOLDER;
		const step = Math.max(1, Math.ceil(map.points.length / MOST));
		const shown = map.points.filter((_, i) => i % step === 0);
		const xs = shown.map((p) => p.pos2[0]);
		const ys = shown.map((p) => p.pos2[1]);
		const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
		const [y0, y1] = [Math.min(...ys), Math.max(...ys)];
		const span = Math.max(x1 - x0, ((y1 - y0) * W) / H, 1e-6);
		const pad = 8;
		const k = (W - pad * 2) / span;
		const ox = (W - (x1 - x0) * k) / 2;
		const oy = (H - (y1 - y0) * k) / 2;
		return shown.map((p) => [ox + (p.pos2[0] - x0) * k, H - (oy + (p.pos2[1] - y0) * k)]);
	});
	/** Only when the map cannot be drawn: the picture says the rest, and the page counts the
	 *  posters once, in its posters section. */
	const line = $derived(
		!map || ready
			? null
			: map.state === 'none'
				? 'Map: Not built'
				: map.state === 'too_few'
					? 'Minimum training posters: 5'
					: map.state === 'no_profile'
						? 'Taste profile: Not built'
						: null
	);
</script>

<a class="link" href="/taste/map" data-testid="taste-map-card">
	<Card as="div" pad="even">
		<div class="stack">
			<CardHead title="Taste map">
				{#snippet actions()}<span class="go" aria-hidden="true">Open</span>{/snippet}
			</CardHead>
			<svg
				class="drawing"
				class:real={ready}
				viewBox="0 0 {W} {H}"
				aria-hidden="true"
				preserveAspectRatio="xMidYMid meet"
				data-testid="taste-map-picture"
				data-dots={ready ? dots.length : 0}
			>
				{#each dots as [x, y], i (i)}
					<circle cx={x} cy={y} r={ready ? 1.6 : 3.2} />
				{/each}
			</svg>
			{#if line}<Note testid="taste-map-line">{line}</Note>{/if}
		</div>
	</Card>
</a>

<style>
	/* The whole card is the link, as tall as the card beside it. */
	.link {
		display: grid;
		min-width: 0;
		border-radius: var(--radius);
		color: inherit;
	}
	.link:hover > :global(.card) {
		border-color: var(--faint);
	}
	.link:hover .go {
		text-decoration: underline;
	}
	.go {
		color: var(--gold-copy);
		font-size: var(--fs-control);
		font-weight: 500;
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		height: 100%;
	}
	/* It fills what the card leaves it, and never asks for more than its least height: the
	   card beside it sets the row's. */
	.drawing {
		flex: 1 1 0;
		width: 100%;
		min-height: 160px;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	circle {
		fill: var(--faint);
	}
	.real circle {
		fill: var(--muted);
	}
</style>
