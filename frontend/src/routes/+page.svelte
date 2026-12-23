<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onDestroy } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Job, Movie } from '#lib/api/types.ts';
	import JobNote from '#lib/features/jobs/JobNote.svelte';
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
	import LoadingTile from '#lib/features/library/LoadingTile.svelte';
	import MovieTile from '#lib/features/library/MovieTile.svelte';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import {
		RUN_MISSING_SCOPE,
		RUN_MISSING_TIP,
		runsQueuedMessage
	} from '#lib/features/library/runMissing.ts';
	import { rerunEstimate } from '#lib/features/review/review.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Checkbox from '#lib/ui/Checkbox.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import CountDot from '#lib/ui/CountDot.svelte';
	import Field from '#lib/ui/Field.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import SearchField from '#lib/ui/SearchField.svelte';
	import Select from '#lib/ui/Select.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	const filters = $derived(filtersFromParams(page.url.searchParams));
	const currentOrder = $derived(effectiveOrder(filters));
	const orderLabel = $derived(
		`Sort direction: ${currentOrder === 'asc' ? 'Ascending' : 'Descending'}`
	);

	let movies = $state<Movie[]>([]);
	let total = $state<number | null>(null);
	let pageLoaded = $state(0);
	let loading = $state(false);
	let failure = $state<string | null>(null);
	/** The page of the list that failed: what "Try again" asks for. */
	let failedPage = $state(1);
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
			failedPage = next;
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

	function retry() {
		void load(failedPage, filters, generation);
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

	/** Moves on when the selection is given up: what was asked about it is no longer wanted. */
	let selection = 0;

	function clearSelected() {
		selection += 1;
		selectedIds = [];
	}

	function toggleSelecting() {
		selecting = !selecting;
		clearSelected();
	}

	function toggleMovie(id: number) {
		selectedIds = selectedSet.has(id)
			? selectedIds.filter((item) => item !== id)
			: [...selectedIds, id];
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
	/** The last batch request queued nothing, or was refused. */
	let runsMessage = $state<string | null>(null);
	let runsRefused = $state(false);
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
		runsRefused = false;
		const result = await call(api.POST('/api/runs/batch', { body }));
		runsBusy = false;
		if (!result.ok) {
			runsMessage = `Not queued: ${result.message}`;
			runsRefused = true;
			return false;
		}
		const { batch, movies: covered, queued } = result.data;
		const message = runsQueuedMessage(queued, covered);
		void readMissing();
		if (queued === 0) {
			// Nothing to follow; a batch followed already stays on the page.
			if (runsJob && isFinal(runsJob.state)) runsJob = null;
			runsMessage = message;
			return true;
		}
		toast(message, 'good');
		runsJob = batch;
		stopFollowingRuns();
		stopFollowingRuns = followJob(batch.id, (job) => {
			runsJob = job;
			if (isFinal(job.state)) {
				// Why nothing was queued held only while this batch ran.
				if (!runsRefused) runsMessage = null;
				void readMissing();
				reload();
				void refreshPendingReviews();
			}
		});
		return true;
	}

	/** What a confirmation says of `n` runs. */
	const estimate = (n: number) =>
		`Estimated time: ${rerunEstimate(n)} · Results: In Review as each run finishes`;

	/** Ask before queuing, once a run may start at all, and only if it is still `wanted`. */
	async function ask(open: () => void, wanted?: () => boolean) {
		runsBusy = true;
		const allowed = await mayRun(wanted);
		runsBusy = false;
		if (allowed) open();
	}

	function askSelected() {
		const mine = selection;
		void ask(
			() => (confirmSelected = true),
			() => mine === selection && selectedIds.length > 0
		);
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
			clearSelected();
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

<div class="bars">
	<Toolbar>
		<div class="search">
			<SearchField
				label="Search movies"
				value={search}
				oninput={(e) => onSearch(e.currentTarget.value)}
			/>
		</div>
		{#snippet actions()}
			<div
				class="actions"
				role={selecting ? 'region' : undefined}
				aria-label={selecting ? 'Selection actions' : undefined}
				data-testid={selecting ? 'select-bar' : undefined}
			>
				{#if selecting}
					<span class="fact">Selected: {selectedIds.length}</span>
					{#if selectedIds.length > 0}
						<Button onclick={clearSelected}>Clear selection</Button>
					{/if}
				{/if}
				<!-- One button in both, so the keyboard's place is kept. -->
				<Button onclick={toggleSelecting} data-testid="toggle-select"
					>{selecting ? 'Cancel' : 'Select'}</Button
				>
				{#if selecting}
					<Button
						variant="primary"
						busy={runsBusy}
						disabled={selectedIds.length === 0}
						onclick={askSelected}
						data-testid="run-selected">Run selected</Button
					>
				{:else}
					<Button
						busy={runsBusy}
						disabled={!missing}
						title={RUN_MISSING_TIP}
						onclick={() => void ask(() => (confirmMissing = true))}
						data-testid="run-missing"
					>
						Run missing
						{#if missing}<CountDot inline count={missing} label="Movies" />{/if}
					</Button>
					<Button variant="primary" busy={sync.syncing} onclick={syncNow} data-testid="sync-now"
						>Sync now</Button
					>
				{/if}
			</div>
		{/snippet}
	</Toolbar>

	<Toolbar>
		<div class="filters">
			<Field label="Poster">
				<Select
					value={filters.poster}
					onchange={(poster) => apply({ poster })}
					options={[
						{ value: 'any', label: 'Any' },
						{ value: 'yes', label: 'Present' },
						{ value: 'no', label: 'Missing' }
					]}
				/>
			</Field>
			<Field label="Origin">
				<Select
					value={filters.origin}
					onchange={(origin) => apply({ origin })}
					options={[
						{ value: 'any', label: 'Any' },
						{ value: 'library', label: 'Yours' },
						{ value: 'marquee', label: 'Marquee' }
					]}
				/>
			</Field>
			<Field label="Runs">
				<Select
					value={filters.run}
					onchange={(run) => apply({ run })}
					options={[
						{ value: 'any', label: 'Any' },
						{ value: 'yes', label: 'Has run' },
						{ value: 'no', label: 'Never run' }
					]}
				/>
			</Field>
			<Field label="Review">
				<Select
					value={filters.review}
					onchange={(review) => apply({ review })}
					options={[
						{ value: 'any', label: 'Any' },
						{ value: 'yes', label: 'Awaiting' },
						{ value: 'no', label: 'Not awaiting' }
					]}
				/>
			</Field>
			<Field label="Text settings">
				<Select
					value={filters.text}
					onchange={(text) => apply({ text })}
					data-testid="filter-text"
					options={[
						{ value: 'any', label: 'Any' },
						{ value: 'custom', label: 'Movie-specific' }
					]}
				/>
			</Field>
			<div class="sort">
				<Field label="Sort">
					<Select
						value={filters.sort}
						onchange={(sort) => apply({ sort, order: null })}
						options={[
							{ value: 'title', label: 'Title' },
							{ value: 'year', label: 'Year' },
							{ value: 'added', label: 'Added' }
						]}
					/>
				</Field>
				<Button
					icon={currentOrder === 'asc' ? 'arrow-up' : 'arrow-down'}
					aria-label={orderLabel}
					title={orderLabel}
					onclick={toggleOrder}
					data-testid="sort-order"
				/>
			</div>
			<div class="unavailable">
				<Checkbox
					label="Include unavailable"
					checked={filters.unavailable}
					onchange={(unavailable) => apply({ unavailable })}
					testid="show-unavailable"
				/>
			</div>
			<span class="fact count" aria-live="polite"
				>{#if total}Movies: {total}{/if}</span
			>
		</div>
	</Toolbar>
</div>

{#if sync.job || sync.note || runsJob || runsMessage}
	<div class="notes">
		{#if sync.job}
			<JobNote label="Sync" job={sync.job} testid="sync-note" />
		{:else if sync.note}
			<Notice tone="bad" message={sync.note} testid="sync-note" />
		{/if}
		{#if runsJob}<JobNote label="Runs" job={runsJob} testid="runs-note" />{/if}
		{#if runsMessage}
			<Notice
				tone={runsRefused ? 'bad' : 'info'}
				message={runsMessage}
				testid={runsJob ? 'runs-message' : 'runs-note'}
			/>
		{/if}
	</div>
{/if}

{#if failure && movies.length === 0}
	<Notice tone="bad" message="Failed to load: {failure}" onRetry={retry} />
{:else if total === 0}
	<Notice
		message={isFiltered(filters) ? 'No matches' : 'No movies. Use Sync now to import from Radarr.'}
	>
		{#snippet action()}
			{#if isFiltered(filters)}<Button size="sm" onclick={clearFilters}>Clear filters</Button>{/if}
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
				<LoadingTile />
			{/each}
		{/if}
	</div>
	{#if loading && movies.length === 0}
		<p class="sr-only" role="status">Loading…</p>
	{/if}
	{#if failure && movies.length > 0}
		<div class="more-failed">
			<Notice
				tone="bad"
				message="{failedPage === 1 ? 'Failed to load' : 'Failed to load more'}: {failure}"
				onRetry={retry}
			/>
		</div>
	{:else if hasMore}
		<LoadMore busy={loading} rootMargin="600px 0px" onMore={loadMore} />
	{/if}
{/if}

<ConfirmDialog
	open={confirmMissing && (missing ?? 0) > 0}
	title={missing === 1
		? 'Run 1 movie with no poster?'
		: `Run ${missing ?? 0} movies with no poster?`}
	message={estimate(missing ?? 0)}
	confirmLabel="Run"
	onConfirm={runMissing}
	onCancel={() => (confirmMissing = false)}
/>

<ConfirmDialog
	open={confirmSelected && selectedIds.length > 0}
	title={selectedIds.length === 1
		? 'Run 1 selected movie?'
		: `Run ${selectedIds.length} selected movies?`}
	message={estimate(selectedIds.length)}
	confirmLabel="Run"
	onConfirm={runSelected}
	onCancel={() => (confirmSelected = false)}
/>

<style>
	.bars {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		margin-bottom: var(--space-16);
	}
	.search {
		flex: 1 1 220px;
		max-width: 360px;
	}
	.actions,
	.filters {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-8);
	}
	.actions {
		justify-content: flex-end;
	}
	.filters {
		flex: 1;
	}
	.count {
		margin-left: auto;
	}
	.sort {
		display: flex;
		align-items: flex-end;
		gap: var(--space-4);
	}
	/* The checkbox is no field: a little more room sets it apart from the ones before it. */
	.unavailable {
		margin-left: var(--space-8);
	}
	/* As tall as the controls it stands beside. */
	.fact {
		display: inline-flex;
		align-items: center;
		min-height: var(--control-h);
		color: var(--muted);
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.actions .fact {
		margin-right: var(--space-4);
		color: var(--text);
		font-weight: 600;
	}
	.notes {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-24);
		margin-bottom: var(--space-16);
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
		gap: var(--space-20) var(--space-16);
	}
	.more-failed {
		margin-top: var(--space-20);
	}
	@media (max-width: 720px) {
		.search {
			max-width: none;
		}
		.filters {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: var(--space-12) var(--space-8);
		}
		.sort > :global(.field) {
			flex: 1;
		}
		.unavailable {
			margin-left: 0;
		}
		.grid {
			grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
			gap: var(--space-16) var(--space-12);
		}
	}
	/* A line of its own, so the buttons under it stay together. */
	@media (max-width: 480px) {
		.actions .fact {
			flex: 1 1 100%;
			min-height: 0;
			margin-right: 0;
		}
	}
</style>
