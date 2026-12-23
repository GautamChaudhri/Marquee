<script lang="ts">
	import { tick } from 'svelte';
	import type { FeedbackResult, MapGroup, MapPoint } from '#lib/api/types.ts';
	import StopLearning from '#lib/features/taste/StopLearning.svelte';
	import { exemplarSentence } from '#lib/features/taste/taste.ts';
	import Card from '#lib/ui/Card.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { landingText } from './landing';

	/** What the selected poster is, and the posters nearest it. */
	let {
		point,
		byId,
		groups,
		onPick,
		onRemoved = () => {}
	}: {
		point: MapPoint | null;
		byId: ReadonlyMap<number, MapPoint>;
		groups: readonly MapGroup[];
		onPick: (exemplarId: number) => void;
		/** A removal was recorded; the point stays until the map is rebuilt. */
		onRemoved?: (result: FeedbackResult) => void;
	} = $props();

	const MEASURES: {
		key: keyof MapPoint['measures'];
		label: string;
		term: string | null;
		digits: number;
	}[] = [
		{ key: 'darkness', label: 'Darkness', term: null, digits: 2 },
		{ key: 'global_colorfulness', label: 'Colorfulness', term: null, digits: 0 },
		{ key: 'aesthetic', label: 'Aesthetic', term: null, digits: 2 },
		{ key: 'face_count', label: 'Faces', term: 'face count', digits: 0 }
	];

	const group = $derived(
		point && point.group !== null ? groups.find((g) => g.id === point.group) : undefined
	);
	const nearest = $derived(
		point
			? point.nearest
					.map((n) => ({ ...n, point: byId.get(n.exemplar_id) }))
					.filter((n): n is typeof n & { point: MapPoint } => n.point !== undefined)
			: []
	);

	let title = $state<HTMLElement>();

	async function pick(exemplarId: number) {
		onPick(exemplarId);
		await tick();
		// The row that was pressed may be gone, and the focus with it: it goes to the poster.
		if (document.activeElement === document.body) title?.focus();
	}
</script>

<aside class="side" aria-label="Selected poster">
	<Card as="div" pad="even" testid="map-detail" aria-live="polite">
		{#if !point}
			<p class="empty">No poster selected</p>
		{:else}
			<div class="detail">
				<div class="top">
					<img
						class="poster"
						src="{point.image_url}?width=320"
						alt="Poster of {point.title}"
						width="120"
						height="180"
					/>
					<div class="facts">
						<h2 tabindex="-1" bind:this={title} data-testid="detail-title">{point.title}</h2>
						<p>
							{point.year ?? 'Year: Unknown'}{point.genres.length
								? ` · ${point.genres.join(', ')}`
								: ''}
						</p>
						<p data-testid="detail-sentence">
							{exemplarSentence({ ...point, polarity: point.liked ? 'positive' : 'negative' })}
						</p>
					</div>
				</div>
				<dl>
					<div>
						<dt><LabelTerm label="Placement" term="blind evaluation" size="sm" /></dt>
						<dd data-testid="detail-landing">{landingText(point.landing)}</dd>
					</div>
					<div>
						<dt><LabelTerm label="Group" term="cluster" size="sm" /></dt>
						<dd data-testid="detail-group">{group?.name ?? 'None'}</dd>
					</div>
					{#each MEASURES as m (m.key)}
						{@const value = point.measures[m.key]}
						<div>
							<dt><LabelTerm label={m.label} term={m.term} size="sm" /></dt>
							<dd>
								{value === null || value === undefined ? 'Not measured' : value.toFixed(m.digits)}
							</dd>
						</div>
					{/each}
				</dl>
				<section>
					<LabelTerm label="Nearest posters" term="cosine similarity" as="h3" size="sm" />
					<ul>
						{#each nearest as n (n.exemplar_id)}
							<li>
								<button
									type="button"
									data-testid="nearest"
									data-id={n.exemplar_id}
									onclick={() => pick(n.exemplar_id)}
								>
									<img src="{n.point.image_url}?width=160" alt="" width="28" height="42" />
									<span class="name">{n.point.title}</span>
									<span class="sim">{n.similarity.toFixed(2)}</span>
								</button>
							</li>
						{/each}
					</ul>
				</section>
				<div><TextLink href="/movies/{point.movie_id}">Open movie</TextLink></div>
				<div class="removal">
					{#key point.exemplar_id}
						<StopLearning
							exemplar={{ id: point.exemplar_id, title: point.title, state: point.state }}
							{onRemoved}
						/>
					{/key}
				</div>
			</div>
		{/if}
	</Card>
</aside>

<style>
	/* As tall as the map and its legend beside it, whatever is in it: more than fits scrolls
	   inside. Under the map, on a narrow window, it is as tall as it needs. */
	.side {
		position: relative;
		min-width: 0;
		font-size: var(--fs-control);
	}
	.side > :global(.card) {
		position: absolute;
		inset: 0;
		overflow-y: auto;
	}
	.empty {
		display: grid;
		place-items: center;
		height: 100%;
		margin: 0;
		color: var(--muted);
	}
	.detail {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	.top {
		display: flex;
		align-items: flex-start;
		gap: var(--space-12);
	}
	.poster {
		flex: none;
		width: 96px;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.facts {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	h2 {
		margin: 0;
		border-radius: var(--radius-xs);
		font-size: var(--fs-card);
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.facts p {
		margin: 0;
		color: var(--muted);
	}
	dl {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: var(--space-12) var(--space-16);
		margin: 0;
	}
	dl div {
		min-width: 0;
	}
	dd {
		margin: var(--space-4) 0 0;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	ul {
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
	}
	ul button {
		display: grid;
		grid-template-columns: 28px minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-8);
		width: 100%;
		padding: var(--space-4) var(--space-6);
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		font-size: inherit;
		text-align: left;
	}
	ul button:hover {
		background: var(--panel2);
	}
	ul img {
		width: 28px;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-xs);
		background: var(--panel2);
	}
	.name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.sim {
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	/* What removes stands apart from what opens. */
	.removal {
		padding-top: var(--space-12);
		border-top: 1px solid var(--line);
	}
	@media (max-width: 1000px) {
		.side > :global(.card) {
			position: static;
		}
	}
</style>
