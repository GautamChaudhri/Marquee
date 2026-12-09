<script lang="ts">
	import type { FeedbackResult, MapGroup, MapPoint } from '#lib/api/types.ts';
	import StopLearning from '#lib/features/taste/StopLearning.svelte';
	import { exemplarSentence } from '#lib/features/taste/taste.ts';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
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
		term: string;
		digits: number;
	}[] = [
		{ key: 'darkness', label: 'Darkness', term: 'darkness', digits: 2 },
		{ key: 'global_colorfulness', label: 'Colourfulness', term: 'global colorfulness', digits: 0 },
		{ key: 'aesthetic', label: 'Aesthetic', term: 'aesthetic', digits: 2 },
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
</script>

<aside class="detail" data-testid="map-detail" aria-live="polite">
	{#if !point}
		<p class="empty">Select a poster to see what it is and which posters sit nearest to it.</p>
	{:else}
		<div class="top">
			<img
				class="poster"
				src="{point.image_url}?width=320"
				alt="Poster of {point.title}"
				width="120"
				height="180"
			/>
			<div class="facts">
				<h2 data-testid="detail-title">{point.title}</h2>
				<p class="muted">
					{point.year ?? 'Year unknown'}{point.genres.length ? ` · ${point.genres.join(', ')}` : ''}
				</p>
				<p class="sentence">
					{exemplarSentence({ ...point, polarity: point.liked ? 'positive' : 'negative' })}
				</p>
			</div>
		</div>
		<StopLearning
			exemplar={{
				id: point.exemplar_id,
				title: point.title,
				state: point.state,
				liked: point.liked
			}}
			{onRemoved}
		/>
		<dl>
			<div>
				<dt><LabelTerm label="Where it landed" term="blind evaluation" size="sm" /></dt>
				<dd data-testid="detail-landing">{landingText(point.landing)}</dd>
			</div>
			<div>
				<dt><LabelTerm label="Group" term="cluster" size="sm" /></dt>
				<dd>{group?.name ?? 'No group'}</dd>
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
		<section class="near">
			<LabelTerm label="Nearest posters" term="cosine similarity" as="h3" size="sm" />
			<ul>
				{#each nearest as n (n.exemplar_id)}
					<li>
						<button
							type="button"
							data-testid="nearest"
							data-id={n.exemplar_id}
							onclick={() => onPick(n.exemplar_id)}
						>
							<img src="{n.point.image_url}?width=160" alt="" width="28" height="42" />
							<span class="name">{n.point.title}</span>
							<span class="sim">{n.similarity.toFixed(2)}</span>
						</button>
					</li>
				{/each}
			</ul>
		</section>
		<a class="open" href="/movies/{point.movie_id}">Open the movie</a>
	{/if}
</aside>

<style>
	.detail {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		min-width: 0;
	}
	.empty {
		margin: 0;
		color: var(--muted);
		font-size: 13.5px;
	}
	.top {
		display: flex;
		gap: 14px;
		align-items: flex-start;
	}
	.poster {
		width: 96px;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-sm);
		background: var(--panel2);
		flex: none;
	}
	.facts {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	h2 {
		margin: 0;
		font-size: 16px;
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.muted,
	.sentence {
		margin: 0;
		color: var(--muted);
		font-size: 13px;
	}
	dl {
		margin: 0;
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 12px 16px;
	}
	dl div {
		min-width: 0;
	}
	dt {
		color: var(--muted);
		font-size: 12px;
	}
	dd {
		margin: 4px 0 0;
		font-size: 13.5px;
	}
	.near {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	ul button {
		display: grid;
		grid-template-columns: 28px minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px;
		width: 100%;
		padding: 4px 6px;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		text-align: left;
		font-size: 13px;
	}
	ul button:hover {
		background: var(--panel2);
	}
	ul img {
		width: 28px;
		height: 42px;
		object-fit: cover;
		border-radius: 3px;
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
	.open {
		color: var(--gold-copy);
		font-size: 13.5px;
	}
	.open:hover {
		text-decoration: underline;
	}
</style>
