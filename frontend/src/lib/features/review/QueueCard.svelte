<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Candidate, PendingReview } from '#lib/api/types.ts';
	import { thumbnailUrl } from '#lib/features/library/poster.ts';
	import { posterCount, topDesigns } from '#lib/features/review/queue.ts';
	import UnrankedBadge from '#lib/features/runs/UnrankedBadge.svelte';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';

	let { item }: { item: PendingReview } = $props();

	const href = $derived(`/review/${item.run_id}`);

	// The queue item carries up to 6 top design thumbnails directly. Only fall back to
	// fetching the full run when the server omitted design_image_urls.
	let fetchedDesigns = $state<Candidate[] | null>(null);

	const unranked = $derived(item.run_type === 'unranked');
	const posters = $derived(posterCount(item));
	const nothing = $derived(posters === 0);
	const serverUrls = $derived(item.design_image_urls ?? []);

	onMount(() => {
		if (nothing || serverUrls.length > 0 || item.designs === 0) return;
		void (async () => {
			const result = await call(
				api.GET('/api/runs/{run_id}', { params: { path: { run_id: item.run_id } } })
			);
			if (result.ok) fetchedDesigns = topDesigns(result.data.candidates);
		})();
	});

	/** Between the facts; the spaces are where a narrow card may break the line. */
	const SEP = ' · ';

	/** A design's place under its poster; an unranked run's designs have none. */
	function place(i: number): string | null {
		if (unranked) return null;
		return i === 0 ? 'Top pick' : `#${i + 1}`;
	}

	type Shown = { key: string; url: string | null; label: string | null; extra: boolean };
	const shown = $derived<Shown[]>(
		nothing
			? []
			: serverUrls.length > 0
				? serverUrls.map((url, i) => ({
						key: `d${i}`,
						url: url ?? null,
						label: place(i),
						// The sixth design shows only on a card wide enough for seven posters.
						extra: i >= 5
					}))
				: fetchedDesigns?.length
					? fetchedDesigns.map((design, i) => ({
							key: `c${design.id}`,
							url: design.image_url ?? null,
							label: place(i),
							extra: i >= 5
						}))
					: [{ key: 'pick', url: item.pick_image_url ?? null, label: place(0), extra: false }]
	);
</script>

<!-- One run in the list: its facts and the Review button on top, then a row of small posters:
     the one in the folder now (Current), and the run's best designs in rank order, from the
     left. An unranked run's first designs stand there without a word under them. -->
<li class="card" data-testid="review-row">
	<div class="head">
		<div class="facts">
			<h2 class="title">
				<a {href}>{item.title} <span class="year">{item.year ?? ''}</span></a>
			</h2>
			<!-- Each Label: value stays on one line when the facts wrap on a narrow card. -->
			{#if !nothing}
				<p class="meta" data-testid="queue-meta">
					<span class="pair">Designs: {item.designs}</span>{SEP}<span class="pair"
						>Posters: {posters}</span
					>
				</p>
			{/if}
			{#if unranked || item.blind || item.policy_deployed}
				<p class="marks">
					{#if unranked}<UnrankedBadge />{/if}
					{#if item.blind}<Badge tone="good">Blind</Badge>{/if}
					{#if item.policy_deployed}<Badge tone="warn">Deployed by: Deploy policy</Badge>{/if}
				</p>
			{/if}
		</div>
		<Button {href}>Review</Button>
	</div>
	<!-- The posters open the review too. Keyboard and screen-reader users reach it through the
	     title and the button, so the pictures are neither a third stop nor a third link read
	     out; their link takes no box, so the posters lay out in the row itself. -->
	<div class="pictures">
		<a class="open" {href} tabindex="-1" aria-hidden="true">
			<figure class="now" data-testid="queue-current">
				{#if item.poster}
					<img
						src={thumbnailUrl(item.poster, 160)}
						srcset="{thumbnailUrl(item.poster, 160)} 160w, {thumbnailUrl(item.poster, 320)} 320w"
						sizes="96px"
						alt=""
						width="160"
						height="240"
						loading="lazy"
						decoding="async"
					/>
				{:else}
					<PosterPlaceholder small label="None" />
				{/if}
				<figcaption>Current</figcaption>
			</figure>
			<span class="rule" aria-hidden="true"></span>
			{#each shown as design (design.key)}
				<figure class:extra={design.extra} data-testid="queue-design">
					{#if design.url}
						<img src={design.url} alt="" width="500" height="750" loading="lazy" decoding="async" />
					{:else}
						<PosterPlaceholder small label="File not downloaded" />
					{/if}
					{#if design.label}
						<figcaption class:pick={design.label === 'Top pick'}>{design.label}</figcaption>
					{/if}
				</figure>
			{/each}
		</a>
		{#if nothing}<p class="nothing" data-testid="queue-nothing">
				{unranked ? 'No posters' : 'No ranked posters'}
			</p>{/if}
	</div>
</li>

<style>
	/* The card spans two rows of the list's grid (see the review page), so the headings of
	   one row share a height and the poster rows beside them line up. */
	.card {
		display: grid;
		grid-row: span 2;
		grid-template-rows: subgrid;
		row-gap: var(--space-12);
		min-width: 0;
		padding: 14px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: var(--space-12);
		min-width: 0;
	}
	.facts {
		min-width: 0;
	}
	.title {
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
		line-height: 1.35;
		overflow-wrap: anywhere;
	}
	.title a:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.year {
		color: var(--muted);
		font-weight: 400;
	}
	.meta,
	.marks {
		margin: var(--space-4) 0 0;
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.pair {
		white-space: nowrap;
	}
	.marks {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
		margin-top: var(--space-6);
	}

	/* Slots of one width (the current poster and the designs), so a run with fewer designs
	   shows fewer posters of the same size, from the left. A thin rule sets the current poster
	   apart from the run's designs. Six slots, or seven on a card wide enough to keep them
	   near full size; the width is capped so a very wide card stays compact. */
	.pictures {
		--gap: var(--space-8);
		--rule: 1px;
		container-type: inline-size;
		display: flex;
		align-items: flex-start;
		align-self: start;
		gap: var(--gap);
	}
	.open {
		display: contents;
	}
	.nothing {
		margin: 0;
		align-self: center;
		color: var(--muted);
		font-size: var(--fs-note);
	}
	figure {
		--slots: 6;
		flex: 0 0 min(96px, calc((100% - var(--slots) * var(--gap) - var(--rule)) / var(--slots)));
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		min-width: 0;
		margin: 0;
	}
	figure.extra {
		display: none;
	}
	@container (min-width: 580px) {
		figure {
			--slots: 7;
		}
		figure.extra {
			display: flex;
		}
	}
	.rule {
		flex: 0 0 var(--rule);
		align-self: stretch;
		background: var(--line2);
	}
	img {
		display: block;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border: 1px solid var(--line);
		border-radius: var(--radius-xs);
		background: var(--panel2);
	}
	.open:hover img,
	.open:hover :global(.none) {
		border-color: var(--faint);
	}
	figcaption {
		color: var(--muted);
		font-size: var(--fs-label);
		text-align: center;
	}
	figcaption.pick {
		color: var(--gold-copy);
	}
	@media (max-width: 720px) {
		.card {
			padding: var(--space-12);
		}
		.pictures {
			--gap: var(--space-6);
		}
	}
</style>
