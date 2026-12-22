<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onDestroy } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Job, Movie } from '#lib/api/types.ts';
	import { followJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import {
		DEFAULT_FILTERS,
		effectiveOrder,
		filtersFromParams,
		isFiltered,
		movieQuery,
		paramsFromFilters,
		type LibraryFilters
	} from '#lib/features/library/filters.ts';
	import MovieTile from '#lib/features/library/MovieTile.svelte';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import {
		RUN_MISSING_SCOPE,
		RUN_MISSING_TIP,
		runsNote,
		runsQueuedMessage,
		syncLine
	} from '#lib/features/library/runMissing.ts';
	import { rerunEstimate } from '#lib/features/review/review.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import CountDot from '#lib/ui/CountDot.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	const filters = $derived(filtersFromParams(page.url.searchParams));
	const currentOrder = $derived(effectiveOrder(filters));

	let movies = $state<Movie[]>([]);
	let total = $state<number | null>(null);
	let pageLoaded = $state(0);
	let loading = $state(false);
	let failure = $state<string | null>(null);
	let search = $state(page.url.searchParams.get('q') ?? '');
	let generation = 0;

	// Multi-select mode for queuing runs on a specific subset of movies.
	let selecting = $state(false);
	let selectedIds = $state<number[]>([]);
	let confirmSelected = $state(false);

	const hasMore = $derived(total !== null && movies.length < total);
	const selectedSet = $derived(new Set(selectedIds));

	async function load(next: number, current: LibraryFilters, token: number) {
		loading = true;
		failure = null;
		const result = await call(
			api.GET('/api/movies', { params: { query: movieQuery(current, next) } })
		);
		if (token !== generation) return; // the filters changed meanwhile
		loading = false;
		if (!result.ok) {
			failure = result.message;
			return;
		}
		movies = next === 1 ? result.data.items : [...movies, ...result.data.items];
		total = result.data.total;
		pageLoaded = next;
	}

	$effect(() => {
		const current = filters;
		generation += 1;
		movies = [];
		total = null;
		pageLoaded = 0;
		void load(1, current, generation);
	});

	/** The first page again, with the filters as they are (after jobs changed the movies). */
	function reload() {
		generation += 1;
		void load(1, filters, generation);
	}

	function loadMore() {
		if (!loading && hasMore) void load(pageLoaded + 1, filters, generation);
	}

	function apply(changes: Partial<LibraryFilters>) {
		const params = paramsFromFilters({ ...filters, ...changes });
		const query = params.size ? `?${params}` : '/';
		void goto(query, { replace: true, reset: false });
	}

	function toggleOrder() {
		apply({ order: currentOrder === 'asc' ? 'desc' : 'asc' });
	}

	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	function onSearch(value: string) {
		search = value;
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => apply({ q: value }), 250);
	}

	function clearFilters() {
		search = '';
		apply({ ...DEFAULT_FILTERS, sort: filters.sort, order: filters.order });
	}

	function toggleSelecting() {
		selecting = !selecting;
		if (!selecting) selectedIds = [];
	}

	function toggleMovie(id: number) {
		selectedIds = selectedSet.has(id)
			? selectedIds.filter((item) => item !== id)
			: [...selectedIds, id];
	}

	// Loading more as the owner scrolls: a marker under the grid that starts the next page
	// when it comes into view.
	function moreWhenVisible(node: HTMLElement) {
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) loadMore();
			},
			{ rootMargin: '600px 0px' }
		);
		observer.observe(node);
		return { destroy: () => observer.disconnect() };
	}

	// "Sync now": shared with the Settings page's Radarr card.
	const sync = new SyncNow();

	function syncNow() {
		void sync.start((job) => {
			if (job.state === 'succeeded') {
				reload();
				void readMissing();
			}
		});
	}

	// "Run missing": runs for every movie with no poster and nothing to review.
	let missing = $state<number | null>(null);
	let confirmMissing = $state(false);
	let runsJob = $state<Job | null>(null);
	let runsMessage = $state<string | null>(null);
	let runsBusy = $state(false);
	let stopFollowingRuns: () => void = () => {};

	async function readMissing() {
		const result = await call(
			api.GET('/api/runs/batch/preview', { params: { query: { scope: RUN_MISSING_SCOPE } } })
		);
		if (result.ok) missing = result.data.movies;
	}

	async function startBatch(body: { scope: typeof RUN_MISSING_SCOPE } | { movie_ids: number[] }) {
		runsBusy = true;
		runsMessage = null;
		const result = await call(api.POST('/api/runs/batch', { body }));
		runsBusy = false;
		if (!result.ok) {
			runsMessage = result.message;
			toast(result.message, 'bad');
			return false;
		}
		const { batch, movies: covered, queued } = result.data;
		const message = runsQueuedMessage(queued, covered);
		toast(message, queued === 0 ? 'info' : 'good');
		void readMissing();
		if (queued === 0) {
			// Nothing to follow; a batch followed already stays on the page.
			if (!runsJob || isFinal(runsJob.state)) {
				runsJob = null;
				runsMessage = message;
			}
			return true;
		}
		runsJob = batch;
		stopFollowingRuns();
		stopFollowingRuns = followJob(batch.id, (job) => {
			runsJob = job;
			if (isFinal(job.state)) {
				void readMissing();
				reload();
				void refreshPendingReviews();
			}
		});
		return true;
	}

	/** Ask before queuing, once a run may start at all. */
	async function ask(open: () => void) {
		runsBusy = true;
		const allowed = await mayRun();
		runsBusy = false;
		if (allowed) open();
	}

	async function runMissing() {
		confirmMissing = false;
		await startBatch({ scope: RUN_MISSING_SCOPE });
	}

	async function runSelected() {
		confirmSelected = false;
		const ids = [...selectedIds];
		if (!ids.length) return;
		const ok = await startBatch({ movie_ids: ids });
		if (ok) {
			selecting = false;
			selectedIds = [];
		}
	}

	void readMissing();

	onDestroy(() => {
		stopFollowingRuns();
		sync.stop();
		clearTimeout(searchTimer);
	});
</script>

<svelte:head>
	<title>Library · Marquee</title>
</svelte:head>

<h1 class="sr-only">Library</h1>

<div class="toolbar">
	<input
		class="control search"
		type="search"
		placeholder="Search titles"
		aria-label="Search titles"
		value={search}
		oninput={(e) => onSearch(e.currentTarget.value)}
	/>
	<div class="filters">
		<label class="field">
			Poster
			<select
				class="control"
				value={filters.poster}
				onchange={(e) => apply({ poster: e.currentTarget.value as LibraryFilters['poster'] })}
			>
				<option value="any">Any</option>
				<option value="yes">Present</option>
				<option value="no">Missing</option>
			</select>
		</label>
		<label class="field">
			Source
			<select
				class="control"
				value={filters.origin}
				onchange={(e) => apply({ origin: e.currentTarget.value as LibraryFilters['origin'] })}
			>
				<option value="any">Any</option>
				<option value="library">Yours</option>
				<option value="marquee">Marquee</option>
			</select>
		</label>
		<label class="field">
			Runs
			<select
				class="control"
				value={filters.run}
				onchange={(e) => apply({ run: e.currentTarget.value as LibraryFilters['run'] })}
			>
				<option value="any">Any</option>
				<option value="yes">Has run</option>
				<option value="no">Never run</option>
			</select>
		</label>
		<label class="field">
			Review
			<select
				class="control"
				value={filters.review}
				onchange={(e) => apply({ review: e.currentTarget.value as LibraryFilters['review'] })}
			>
				<option value="any">Any</option>
				<option value="yes">Awaiting</option>
				<option value="no">Not awaiting</option>
			</select>
		</label>
		<label class="field">
			Text settings
			<select
				class="control"
				value={filters.text}
				onchange={(e) => apply({ text: e.currentTarget.value as LibraryFilters['text'] })}
				data-testid="filter-text"
			>
				<option value="any">Any</option>
				<option value="custom">Custom</option>
			</select>
		</label>
		<div class="sort-group">
			<label class="field">
				Sort
				<select
					class="control"
					value={filters.sort}
					onchange={(e) =>
						apply({ sort: e.currentTarget.value as LibraryFilters['sort'], order: null })}
				>
					<option value="title">Title</option>
					<option value="year">Year</option>
					<option value="added">Added</option>
				</select>
			</label>
			<button
				type="button"
				class="control order-btn"
				onclick={toggleOrder}
				aria-label="Sort direction: {currentOrder === 'asc' ? 'ascending' : 'descending'}"
				title={currentOrder === 'asc'
					? 'Ascending (click to reverse)'
					: 'Descending (click to reverse)'}
				data-testid="sort-order"
			>
				{currentOrder === 'asc' ? '↑' : '↓'}
			</button>
		</div>
		<label class="check-field">
			<input
				type="checkbox"
				checked={filters.unavailable}
				onchange={(e) => apply({ unavailable: e.currentTarget.checked })}
				data-testid="show-unavailable"
			/>
			Unavailable
		</label>
	</div>
	<div class="actions">
		<Button onclick={toggleSelecting} aria-pressed={selecting} data-testid="toggle-select">
			Select
		</Button>
		<Button
			busy={runsBusy}
			disabled={!missing}
			title={RUN_MISSING_TIP}
			onclick={() => void ask(() => (confirmMissing = true))}
			data-testid="run-missing"
		>
			Run missing
			{#if missing}<CountDot inline count={missing} word="movies" />{/if}
		</Button>
		<Button variant="primary" busy={sync.syncing} onclick={syncNow} data-testid="sync-now"
			>Sync now</Button
		>
	</div>
</div>

{#if selecting}
	<div class="select-bar" role="region" aria-label="Selection actions" data-testid="select-bar">
		<span class="select-count">Selected: {selectedIds.length}</span>
		<div class="select-actions">
			<Button
				variant="primary"
				busy={runsBusy}
				disabled={selectedIds.length === 0}
				onclick={() => void ask(() => (confirmSelected = true))}
				data-testid="run-selected"
			>
				Run selected
			</Button>
			{#if selectedIds.length > 0}
				<Button onclick={() => (selectedIds = [])}>Clear selection</Button>
			{/if}
			<Button onclick={toggleSelecting}>Cancel</Button>
		</div>
	</div>
{/if}

{#if sync.job || sync.note}
	<p class="sync-note" role="status" data-testid="sync-note">
		{#if sync.job}
			{syncLine(sync.job)}
			<a href="/activity?job={sync.job.id}">View in Activity</a>
		{:else}
			{sync.note}
		{/if}
	</p>
{/if}

{#if runsJob || runsMessage}
	<p class="sync-note" role="status" data-testid="runs-note">
		{#if runsJob}
			{runsNote(runsJob)}
			<a href="/activity?job={runsJob.id}">View in Activity</a>
		{:else}
			{runsMessage}
		{/if}
	</p>
{/if}

<p class="count" aria-live="polite">
	{#if total !== null}Movies: {total}{/if}
</p>

{#if failure && movies.length === 0}
	<Notice tone="bad" message="Failed to load: {failure}">
		{#snippet action()}
			<Button onclick={() => load(1, filters, generation)}>Try again</Button>
		{/snippet}
	</Notice>
{:else if total === 0}
	<Notice message={isFiltered(filters) ? 'No matches.' : 'No movies. Sync from Radarr.'}>
		{#snippet action()}
			{#if isFiltered(filters)}<Button onclick={clearFilters}>Clear filters</Button>{/if}
		{/snippet}
	</Notice>
{:else}
	<div class="grid" data-testid="library-grid">
		{#each movies as movie (movie.id)}
			<MovieTile
				{movie}
				selectable={selecting}
				selected={selectedSet.has(movie.id)}
				onToggle={toggleMovie}
			/>
		{/each}
		{#if loading}
			{#each Array.from({ length: movies.length ? 6 : 12 }, (_, i) => i) as i (i)}
				<div class="ghost" aria-hidden="true"></div>
			{/each}
		{/if}
	</div>
	{#if loading && movies.length === 0}
		<p class="sr-only" role="status">Loading…</p>
	{/if}
	{#if failure && movies.length > 0}
		<Notice tone="bad" message="Failed to load more: {failure}">
			{#snippet action()}<Button onclick={loadMore}>Try again</Button>{/snippet}
		</Notice>
	{:else if hasMore}
		<div class="more" use:moreWhenVisible>
			<Button onclick={loadMore} busy={loading}>Load more</Button>
		</div>
	{/if}
{/if}

<ConfirmDialog
	open={confirmMissing && (missing ?? 0) > 0}
	title={missing === 1 ? 'Run 1 missing poster?' : `Run ${missing ?? 0} missing posters?`}
	message="Estimated time: {rerunEstimate(
		missing ?? 0
	)}. Movies appear in Review as their runs finish."
	confirmLabel="Run"
	onConfirm={runMissing}
	onCancel={() => (confirmMissing = false)}
/>

<ConfirmDialog
	open={confirmSelected && selectedIds.length > 0}
	title={selectedIds.length === 1
		? 'Run 1 selected movie?'
		: `Run ${selectedIds.length} selected movies?`}
	message="Estimated time: {rerunEstimate(
		selectedIds.length
	)}. Movies appear in Review as their runs finish."
	confirmLabel="Run"
	onConfirm={runSelected}
	onCancel={() => (confirmSelected = false)}
/>

<style>
	.toolbar {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 10px 14px;
		margin-bottom: 10px;
	}
	.search {
		flex: 1 1 220px;
		max-width: 360px;
	}
	.filters {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 8px;
	}
	.sort-group {
		display: flex;
		align-items: flex-end;
		gap: 4px;
	}
	.order-btn {
		min-width: 34px;
		padding-inline: 8px;
		text-align: center;
		cursor: pointer;
	}
	.check-field {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		height: 34px;
		font-size: 12.5px;
		color: var(--muted);
		cursor: pointer;
	}
	.check-field input {
		accent-color: var(--gold);
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin-left: auto;
	}
	.select-bar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 8px 12px;
		margin: 0 0 10px;
		padding: 8px 12px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel);
	}
	.select-count {
		font-size: 13px;
		font-weight: 550;
	}
	.select-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.sync-note {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 10px;
		margin: 0 0 10px;
		font-size: 13px;
	}
	.sync-note a {
		color: var(--gold-copy);
	}
	.count {
		margin: 0 0 12px;
		min-height: 1.2em;
		color: var(--muted);
		font-size: 12.5px;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
		gap: 18px 14px;
	}
	.ghost {
		aspect-ratio: 2 / 3;
		border-radius: var(--radius-sm);
		background: var(--panel2);
		animation: mq-pulse 1.4s ease-in-out infinite;
	}
	.more {
		display: flex;
		justify-content: center;
		margin-top: 22px;
	}
	@media (max-width: 720px) {
		.search {
			max-width: none;
			flex-basis: 100%;
		}
		.filters {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
			width: 100%;
		}
		.actions {
			margin-left: 0;
		}
		.grid {
			grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
			gap: 14px 10px;
		}
	}
</style>
