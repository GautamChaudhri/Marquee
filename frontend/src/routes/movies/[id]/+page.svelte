<script lang="ts">
	import { page } from '$app/state';
	import { onDestroy } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Deployment, Job, Movie, RunDetail } from '#lib/api/types.ts';
	import JobNote from '#lib/features/jobs/JobNote.svelte';
	import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import PosterHistory from '#lib/features/library/PosterHistory.svelte';
	import { originLabel, thumbnailUrl } from '#lib/features/library/poster.ts';
	import { groupIntoCards } from '#lib/features/review/panel.ts';
	import DesignRow from '#lib/features/review/DesignRow.svelte';
	import SourceLine from '#lib/features/review/SourceLine.svelte';
	import MovieTextSettings from '#lib/features/text-profiles/MovieTextSettings.svelte';
	import { restoreQuestion, runSummary } from '#lib/features/runs/runs.ts';
	import UnrankedBadge from '#lib/features/runs/UnrankedBadge.svelte';
	import { formatBytes, formatDuration, formatWhen } from '#lib/format.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import FactList, { type Fact } from '#lib/ui/FactList.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';

	const movieId = $derived(Number(page.params.id));

	let movie = $state<Movie | null>(null);
	let movieError = $state<string | null>(null);
	let notFound = $state(false);
	let run = $state<RunDetail | null>(null);
	let runError = $state<string | null>(null);
	let runLoading = $state(false);
	/** The run the page shows: none while it loads, or when it could not be read. */
	const shownRun = $derived(
		movie && movie.latest_run_id !== null && !runLoading && !runError ? run : null
	);
	let history = $state<Deployment[] | null>(null);
	let historyError = $state<string | null>(null);
	let posterBroken = $state(false);
	const origin = $derived(
		movie ? originLabel(movie.poster_origin, history?.[0]?.initiated_by) : null
	);
	/** The deployment that wrote the poster in the folder now, when Marquee wrote it: its
	 *  source, and its creator where the source names one. */
	const writer = $derived(
		movie?.poster &&
			(history?.[0]?.action === 'deploy' || history?.[0]?.action === 'recover') &&
			history[0].new_sha256 === movie.poster.sha256
			? history[0]
			: null
	);

	async function loadMovie(id: number) {
		movieError = null;
		notFound = false;
		const result = await call(
			api.GET('/api/movies/{movie_id}', { params: { path: { movie_id: id } } })
		);
		if (id !== movieId) return;
		if (!result.ok) {
			if (result.status === 404) notFound = true;
			else movieError = result.message;
			return;
		}
		movie = result.data;
		posterBroken = false;
		await loadRun(result.data.latest_run_id);
	}

	async function loadRun(runId: number | null) {
		const here = stillHere();
		runError = null;
		runLoading = runId !== null;
		if (runId === null) {
			run = null;
			return;
		}
		const result = await call(
			api.GET('/api/runs/{run_id}', { params: { path: { run_id: runId } } })
		);
		// Another movie was opened meanwhile: its own run is read by its own request.
		if (!here()) return;
		runLoading = false;
		if (result.ok) run = result.data;
		else runError = result.message;
	}

	async function loadHistory(id: number) {
		historyError = null;
		const result = await call(
			api.GET('/api/deployments', { params: { query: { movie_id: id, page_size: 50 } } })
		);
		if (id !== movieId) return;
		if (result.ok) history = result.data.items;
		else historyError = result.message;
	}

	$effect(() => {
		const id = movieId;
		movie = null;
		run = null;
		history = null;
		leaveMovie();
		if (!Number.isInteger(id) || id < 1) {
			movieError = null;
			notFound = true;
			return;
		}
		void loadMovie(id);
		void loadHistory(id);
	});

	// Run
	let runJob = $state<Job | null>(null);
	let runNote = $state<string | null>(null);
	let runBusy = $state(false);
	let stopRun: () => void = () => {};

	/** Another movie is open: the run and the restore started for the one before are not its. */
	function leaveMovie() {
		stopRun();
		runJob = null;
		runNote = null;
		runBusy = false;
		stopRestore();
		confirming = null;
		restoreJob = null;
		restoringId = null;
		restoreNote = null;
	}

	async function startRun() {
		// The movie the button was pressed for, whichever is open by the time it is queued.
		const id = movieId;
		runBusy = true;
		runNote = null;
		if (!(await mayRun())) {
			if (id === movieId) runBusy = false;
			return;
		}
		const result = await call(
			api.POST('/api/movies/{movie_id}/run', { params: { path: { movie_id: id } } })
		);
		if (id !== movieId) return;
		if (!result.ok) {
			runBusy = false;
			runNote = `Not queued: ${result.message}`;
			return;
		}
		runJob = result.data;
		stopRun();
		stopRun = followJob(
			result.data.id,
			(job) => {
				runJob = job;
				runNote = null;
				if (!isFinal(job.state)) return;
				runBusy = false;
				toast(`Run: ${describeJob(job)}`, job.state === 'succeeded' ? 'good' : 'bad');
				void loadMovie(movieId);
				void refreshPendingReviews();
			},
			(message) => (runNote = `Failed to load: ${message}`)
		);
	}

	// Restore
	let confirming = $state<Deployment | null>(null);
	let restoreJob = $state<Job | null>(null);
	let restoringId = $state<number | null>(null);
	let restoreNote = $state<string | null>(null);
	let stopRestore: () => void = () => {};

	async function restore(deployment: Deployment) {
		const here = stillHere();
		confirming = null;
		restoringId = deployment.id;
		restoreNote = null;
		const result = await call(
			api.POST('/api/deployments/{deployment_id}/restore', {
				params: { path: { deployment_id: deployment.id } }
			})
		);
		if (!here()) return;
		if (!result.ok) {
			restoringId = null;
			restoreNote = `Not restored: ${result.message}`;
			return;
		}
		restoreJob = result.data;
		stopRestore();
		stopRestore = followJob(
			result.data.id,
			(job) => {
				restoreJob = job;
				restoreNote = null;
				if (!isFinal(job.state)) return;
				restoringId = null;
				toast(`Restore: ${describeJob(job)}`, job.state === 'succeeded' ? 'good' : 'bad');
				void loadMovie(movieId);
				void loadHistory(movieId);
			},
			(message) => (restoreNote = `Failed to load: ${message}`)
		);
	}

	const question = $derived(confirming ? restoreQuestion(confirming, !!movie?.poster) : null);

	/** The movie's facts, those about its text settings among them. */
	function facts(of: Movie, text: Fact[]): Fact[] {
		const rows: (Fact | null)[] = [
			of.genres.length ? { label: 'Genres', value: of.genres.join(', ') } : null,
			of.director ? { label: 'Director', value: of.director } : null,
			of.production_companies?.length
				? { label: 'Studios', value: of.production_companies.join(', ') }
				: null,
			...text,
			{ label: 'Movie file', value: of.has_file ? formatBytes(of.file_size_bytes) : 'None' },
			{ label: 'Added', value: formatWhen(of.added_at) },
			of.tmdb_id !== null ? { label: 'TMDB ID', value: of.tmdb_id } : null,
			of.imdb_id ? { label: 'IMDb ID', value: of.imdb_id } : null
		];
		return rows.filter((row) => row !== null);
	}

	onDestroy(() => {
		stopRun();
		stopRestore();
	});
</script>

<svelte:head>
	<title>{movie ? `${movie.title} · Marquee` : 'Movie · Marquee'}</title>
</svelte:head>

<PageHeader title={movie?.title ?? null} back={{ href: '/', label: 'Library' }}>
	{#if movie?.year}<span>{movie.year}</span>{/if}
	{#if movie?.tagline}<span>{movie.tagline}</span>{/if}
	{#snippet actions()}<Button variant="primary" busy={runBusy} onclick={startRun}>Run</Button
		>{/snippet}
</PageHeader>

{#if notFound}
	<Notice tone="bad" message="Movie not found" />
{:else if movieError}
	<Notice
		tone="bad"
		message="Failed to load: {movieError}"
		onRetry={() => void loadMovie(movieId)}
	/>
{:else if !movie}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if runJob || runNote}
		<div class="notes">
			{#if runJob}<JobNote label="Run" job={runJob} testid="run-job" />{/if}
			{#if runNote}<Notice tone="bad" message={runNote} testid="run-note" />{/if}
		</div>
	{/if}

	<div class="sections">
		<div class="about">
			<div class="poster">
				<div class="frame">
					{#if movie.poster && !posterBroken}
						<img
							src={thumbnailUrl(movie.poster, 640)}
							alt="Poster of {movie.title}"
							width="640"
							height="960"
							onerror={() => (posterBroken = true)}
						/>
					{:else}
						<PosterPlaceholder fill label={movie.poster ? 'Poster not loaded' : 'No poster'} />
					{/if}
				</div>
				{#if origin}<span class="origin" data-testid="poster-origin">{origin}</span>{/if}
				{#if writer?.provider || movie.poster_unranked}
					<div class="came-from">
						{#if writer?.provider}
							<SourceLine provider={writer.provider} creator={writer.creator} wrap />
						{/if}
						{#if movie.poster_unranked}<UnrankedBadge />{/if}
					</div>
				{/if}
			</div>
			<Card pad="even">
				{#key movie.id}
					<MovieTextSettings
						mode="rows"
						movieId={movie.id}
						movieTitle={movie.title}
						onResorted={() => void loadRun(movie?.latest_run_id ?? null)}
					>
						{#snippet children(text)}
							{#if movie}<FactList ruled facts={facts(movie, text)} testid="movie-facts" />{/if}
						{/snippet}
					</MovieTextSettings>
				{/key}
			</Card>
		</div>

		<Card pad="even" labelledby="latest-run">
			<div data-testid={shownRun ? 'run-meta' : undefined}>
				<CardHead id="latest-run" title="Latest run">
					{#if shownRun?.run_type === 'unranked'}<UnrankedBadge />{/if}
					{#if shownRun?.state === 'completed'}
						<Badge tone={shownRun.reviewed ? 'good' : 'gold'}
							>{shownRun.reviewed ? 'Reviewed' : 'Awaiting review'}</Badge
						>
					{/if}
					{#snippet actions()}
						{#if shownRun?.state === 'completed'}
							<Button href="/review/{shownRun.id}" data-testid="review-this-run"
								>View in Review</Button
							>
						{/if}
					{/snippet}
				</CardHead>
				{#if shownRun}
					<p class="run">
						Run {shownRun.id} · {formatWhen(shownRun.started_at)} · Run time: {formatDuration(
							shownRun.started_at,
							shownRun.finished_at
						)} · {runSummary(shownRun)}
					</p>
				{/if}
			</div>
			{#if runError}
				<Notice
					plain
					tone="bad"
					message="Failed to load: {runError}"
					onRetry={() => void loadRun(movie?.latest_run_id ?? null)}
				/>
			{:else if movie.latest_run_id === null}
				<Notice plain message="No runs" />
			{:else if !shownRun}
				<Notice plain tone="loading" message="Loading…" />
			{:else if groupIntoCards(shownRun.candidates).length > 0}
				<DesignRow
					candidates={shownRun.candidates}
					href={shownRun.state === 'completed' ? `/review/${shownRun.id}` : undefined}
				/>
			{/if}
		</Card>

		<Card labelledby="poster-history">
			<CardHead id="poster-history" title="Poster history" />
			{#if historyError}
				<Notice
					plain
					tone="bad"
					message="Failed to load: {historyError}"
					onRetry={() => void loadHistory(movieId)}
				/>
			{:else if history === null}
				<Notice plain tone="loading" message="Loading…" />
			{:else if history.length === 0}
				<Notice plain message="No deployments" />
			{:else}
				{#if restoreJob || restoreNote}
					<div class="notes">
						{#if restoreJob}
							<JobNote label="Restore" job={restoreJob} testid="restore-job" />
						{/if}
						{#if restoreNote}
							<Notice tone="bad" message={restoreNote} testid="restore-note" />
						{/if}
					</div>
				{/if}
				<PosterHistory
					deployments={history}
					busyId={restoringId}
					disabled={restoringId !== null}
					onRestore={(deployment) => (confirming = deployment)}
				/>
			{/if}
		</Card>
	</div>
{/if}

<ConfirmDialog
	open={question !== null}
	title={question?.title ?? ''}
	message={question?.message ?? ''}
	confirmLabel={question?.confirmLabel}
	tone={question?.tone}
	onConfirm={() => confirming && restore(confirming)}
	onCancel={() => (confirming = null)}
/>

<style>
	.notes {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-24);
		margin-bottom: var(--space-16);
	}
	.sections {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	.about {
		display: grid;
		grid-template-columns: minmax(0, 320px) minmax(0, 1fr);
		gap: var(--space-24);
		align-items: start;
	}
	.poster {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	/* The page's main picture: a card's corners, not a tile's. */
	.frame {
		position: relative;
		aspect-ratio: 2 / 3;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		overflow: hidden;
		background: var(--panel2);
	}
	img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.origin {
		font-size: var(--fs-note);
		color: var(--muted);
	}
	/* Where the poster came from, and that it was not ranked, on one line where both fit. */
	.came-from {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-8);
	}
	.run {
		margin: 0 0 var(--space-16);
		font-size: var(--fs-control);
		color: var(--muted);
	}
	/* Beside the navigation too: a 320 px poster would leave the facts no room to be read. */
	@media (max-width: 1000px) {
		.about {
			grid-template-columns: minmax(0, 1fr);
			gap: var(--space-16);
		}
		.poster {
			max-width: 240px;
		}
	}
</style>
