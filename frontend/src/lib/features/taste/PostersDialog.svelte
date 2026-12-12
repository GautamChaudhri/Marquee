<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar, FeedbackResult, TasteStatus } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PosterTile from './PosterTile.svelte';
	import StopLearning from './StopLearning.svelte';
	import Badge from '#lib/ui/Badge.svelte';
	import {
		filterCount,
		filterFor,
		filterQuery,
		POSTER_FILTERS,
		type PosterFilter
	} from './posters';
	import { exemplarFacts } from './taste';

	/** Every poster the profile learns from, searched by title and filtered by one chip, in a
	 *  grid that loads more as it scrolls. A poster selected shows a panel beside the grid. It
	 *  opens on "In use", or on a poster (`selected`) and that poster's own chip when it is no
	 *  longer in use; `filter` chooses another chip to open on. */
	let {
		counts,
		filter: startFilter = null,
		selected: startSelected = null,
		onChanged = () => {},
		onClose
	}: {
		counts: TasteStatus['exemplars'];
		filter?: PosterFilter | null;
		selected?: Exemplar | null;
		/** A poster was removed: the page reads its counts and poster row again. */
		onChanged?: () => void;
		onClose: () => void;
	} = $props();

	const PAGE_SIZE = 48;
	const WAIT_MS = 250;

	// svelte-ignore state_referenced_locally
	let filter = $state<PosterFilter>(
		startFilter ?? (startSelected ? filterFor(startSelected.state) : 'active')
	);
	// svelte-ignore state_referenced_locally
	let picked = $state<Exemplar | null>(startSelected);
	let typed = $state('');
	let q = $state('');
	let items = $state<Exemplar[] | null>(null);
	let total = $state(0);
	let pages = $state(0);
	let loading = $state(false);
	let error = $state<string | null>(null);
	let fromAnswers = $state<number | null>(null);
	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	const more = $derived(items !== null && items.length < total);

	function onInput() {
		clearTimeout(timer);
		timer = setTimeout(() => (q = typed.trim()), WAIT_MS);
	}

	async function load(first: boolean) {
		if (!first && loading) return;
		const mine = first ? ++generation : generation;
		const page = first ? 1 : pages + 1;
		loading = true;
		error = null;
		const result = await call(
			api.GET('/api/taste/exemplars', {
				params: {
					query: {
						...filterQuery(filter),
						...(q ? { q } : {}),
						page,
						page_size: PAGE_SIZE
					}
				}
			})
		);
		// An answer for an older search or chip is dropped.
		if (mine !== generation) return;
		loading = false;
		if (!result.ok) {
			error = result.message;
			return;
		}
		pages = page;
		total = result.data.total;
		items = first ? result.data.items : [...(items ?? []), ...result.data.items];
	}

	$effect(() => {
		void filter;
		void q;
		items = null;
		void load(true);
	});

	// The one chip count the status does not have.
	onMount(async () => {
		const result = await call(
			api.GET('/api/taste/exemplars', { params: { query: { source: 'feedback', page_size: 1 } } })
		);
		if (result.ok) fromAnswers = result.data.total;
	});

	function chipCount(key: PosterFilter): number | null {
		return key === 'feedback' ? fromAnswers : filterCount(key, counts);
	}

	/** A chip that counts nothing is hidden, unless it is the one selected. */
	const chips = $derived(
		POSTER_FILTERS.map((chip) => ({ ...chip, n: chipCount(chip.key) })).filter(
			(chip) => chip.n !== 0 || chip.key === filter
		)
	);
	const facts = $derived(picked ? exemplarFacts(picked) : null);

	// The answer a poster came from, found through its movie's answers.
	let answerRun = $state<{ exemplar: number; run: number | null } | null>(null);
	$effect(() => {
		const exemplar = picked;
		if (!exemplar || exemplar.source !== 'feedback' || exemplar.event_id == null) return;
		void (async () => {
			const result = await call(
				api.GET('/api/feedback', {
					params: { query: { movie_id: exemplar.movie_id, page_size: 200 } }
				})
			);
			if (!result.ok || picked?.id !== exemplar.id) return;
			const event = result.data.items.find((item) => item.id === exemplar.event_id);
			answerRun = { exemplar: exemplar.id, run: event?.run_id ?? null };
		})();
	});
	const seeAnswer = $derived(
		picked && answerRun?.exemplar === picked.id && answerRun.run !== null
			? `/review/${answerRun.run}`
			: null
	);

	/** A removal was recorded: the panel says so, and the grid and the page read again. */
	function removed(result: FeedbackResult) {
		const ended = result.exemplars.ended.find((row) => row.id === picked?.id);
		if (!ended) return;
		picked = ended;
		items = (items ?? []).map((row) => (row.id === ended.id ? ended : row));
		onChanged();
	}

	onDestroy(() => clearTimeout(timer));
</script>

<Modal label="Posters it learns from" {onClose} maxWidth="1120px" testid="posters-dialog">
	<ModalHead label="Posters it learns from" term="exemplars" {onClose} />
	<div class="tools">
		<label class="search">
			<span class="sr-only">Search by title</span>
			<input
				class="control"
				type="search"
				placeholder="Search by title"
				maxlength="100"
				bind:value={typed}
				oninput={onInput}
				data-testid="poster-search"
			/>
		</label>
		<div class="chips" role="group" aria-label="Filter">
			{#each chips as chip (chip.key)}
				<button
					type="button"
					class="chip"
					class:on={filter === chip.key}
					aria-pressed={filter === chip.key}
					onclick={() => (filter = chip.key)}
					data-testid="chip-{chip.key}"
				>
					{chip.label}{#if chip.n !== null}<span class="n">{chip.n}</span>{/if}
				</button>
			{/each}
		</div>
	</div>

	<div class="body" class:picked={picked !== null}>
		<div class="scroll">
			{#if error && items === null}
				<Notice tone="bad" message="The posters could not be loaded. {error}">
					{#snippet action()}<Button onclick={() => load(true)}>Try again</Button>{/snippet}
				</Notice>
			{:else if items === null}
				<Notice tone="loading" message="Loading the posters…" />
			{:else if items.length === 0}
				<Notice message={q || filter !== 'active' ? 'No poster matches' : 'No posters'} />
			{:else}
				<ul class="grid" data-testid="exemplars" aria-busy={loading}>
					{#each items as exemplar (exemplar.id)}
						<li>
							<PosterTile
								{exemplar}
								selected={picked?.id === exemplar.id}
								onclick={() => (picked = picked?.id === exemplar.id ? null : exemplar)}
							/>
						</li>
					{/each}
				</ul>
				{#if error}
					<Notice tone="bad" message="More posters could not be loaded. {error}" />
				{/if}
				{#if more}
					<LoadMore busy={loading} paused={error !== null} onMore={() => load(false)} />
				{/if}
			{/if}
		</div>

		{#if picked}
			<aside class="side" aria-label="Selected poster" data-testid="poster-detail">
				<img
					src="{picked.image_url}?width=320"
					alt="Poster of {picked.title}"
					width="320"
					height="480"
				/>
				<div class="name">
					{picked.title}
					{#if picked.year}<span class="year">{picked.year}</span>{/if}
				</div>
				{#if picked.polarity === 'negative'}<span class="marker"
						><Badge tone="bad">Disliked</Badge></span
					>{/if}
				{#if facts}
					<dl class="facts" data-testid="poster-facts">
						<dt>Source</dt>
						<dd data-testid="poster-source">{facts.source}</dd>
						<dt>Status</dt>
						<dd data-testid="poster-status">{facts.status}</dd>
					</dl>
				{/if}
				<StopLearning
					exemplar={{
						id: picked.id,
						title: picked.title,
						state: picked.state,
						liked: picked.polarity === 'positive'
					}}
					onRemoved={removed}
				/>
				<div class="links">
					<a class="link" href="/movies/{picked.movie_id}">Open the movie</a>
					{#if seeAnswer}<a class="link" href={seeAnswer}>See the answer</a>{/if}
				</div>
				<details>
					<summary>Details</summary>
					<dl>
						<dt>Weight</dt>
						<dd>{picked.weight.toFixed(2)}</dd>
						<dt>Hash</dt>
						<dd><code title={picked.sha256}>{picked.sha256.slice(0, 12)}</code></dd>
					</dl>
				</details>
			</aside>
		{/if}
	</div>
</Modal>

<style>
	.tools {
		flex: none;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px 16px;
		padding: 16px 22px;
		border-bottom: 1px solid var(--line);
	}
	.search input {
		width: 220px;
		min-height: 34px;
		border-radius: var(--radius-pill);
		padding: 0 14px;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: 32px;
		padding: 0 13px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font-size: 13px;
	}
	.chip:hover {
		color: var(--text);
	}
	.chip.on {
		background: var(--panel2);
		border-color: var(--faint);
		color: var(--text);
		font-weight: 600;
	}
	.n {
		color: var(--faint);
		font-weight: 400;
		font-variant-numeric: tabular-nums;
	}
	.chip.on .n {
		color: var(--muted);
	}
	/* One height whatever the search finds, so the popup does not jump as the owner types. */
	.body {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		min-height: 0;
		height: min(680px, calc(100dvh - 190px));
		flex: 1 1 auto;
	}
	.body.picked {
		grid-template-columns: minmax(0, 1fr) 240px;
	}
	.scroll {
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
		padding: 20px 22px 22px;
	}
	.grid {
		list-style: none;
		margin: 0;
		padding: 2px;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(112px, 1fr));
		gap: 20px 16px;
	}
	li {
		min-width: 0;
	}
	.side {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-height: 0;
		overflow-y: auto;
		padding: 20px 22px;
		border-left: 1px solid var(--line);
		font-size: 13.5px;
	}
	.side img {
		width: 140px;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.name {
		font-weight: 600;
		font-size: 14.5px;
	}
	.year {
		color: var(--muted);
		font-weight: 400;
		margin-left: 4px;
	}
	.marker {
		align-self: flex-start;
	}
	.side .facts {
		margin: 0;
		font-size: 13px;
	}
	.links {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.link,
	summary {
		color: var(--gold-copy);
	}
	summary {
		cursor: pointer;
		width: max-content;
	}
	dl {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 6px 14px;
		margin: 10px 0 0;
		color: var(--muted);
		font-size: 12.5px;
	}
	dd {
		margin: 0;
		color: var(--text);
	}
	code {
		font-family: var(--font-mono);
		font-size: 12px;
	}
	@media (max-width: 720px) {
		.body.picked {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: minmax(0, 1fr) auto;
		}
		.side {
			border-left: 0;
			border-top: 1px solid var(--line);
			max-height: 45dvh;
		}
		.search input {
			width: 100%;
		}
		.search {
			flex: 1 1 100%;
		}
	}
</style>
