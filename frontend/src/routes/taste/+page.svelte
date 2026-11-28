<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar, Job, TasteStatus } from '#lib/api/types.ts';
	import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import { AnswerFeed } from '#lib/features/taste/answerFeed.svelte.ts';
	import AnswerRows from '#lib/features/taste/AnswerRows.svelte';
	import AnswersDialog from '#lib/features/taste/AnswersDialog.svelte';
	import { cardFigure, duration, progressLine, stateLine } from '#lib/features/taste/evaluation.ts';
	import EvaluationDialog from '#lib/features/taste/EvaluationDialog.svelte';
	import { EvaluationRun } from '#lib/features/taste/evaluationRun.svelte.ts';
	import LearningDialog from '#lib/features/taste/LearningDialog.svelte';
	import OutcomeBar from '#lib/features/taste/OutcomeBar.svelte';
	import PosterRow from '#lib/features/taste/PosterRow.svelte';
	import PostersDialog from '#lib/features/taste/PostersDialog.svelte';
	import ProfileDialog from '#lib/features/taste/ProfileDialog.svelte';
	import ReviewsDialog from '#lib/features/taste/ReviewsDialog.svelte';
	import { learningFigure } from '#lib/features/taste/taste.ts';
	import TasteMapCard from '#lib/features/taste/TasteMapCard.svelte';
	import { formatDay } from '#lib/format.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';

	/** Everything Marquee knows about the owner's taste, on one calm page: a status row, four
	 *  headline figures, where the hand-picked posters landed beside the taste map's place, one
	 *  row of the posters it learns from, and the newest answers. Each section opens a popup
	 *  with the fuller story; one popup is open at a time. */
	type Popup = 'profile' | 'evaluation' | 'posters' | 'learning' | 'reviews' | 'answers';

	let status = $state<TasteStatus | null>(null);
	let error = $state<string | null>(null);
	let popup = $state<Popup | null>(null);
	let postersAt = $state<Exemplar | null>(null);
	let posterTotal = $state(0);
	// Moves on whenever the posters or the answers may have changed (an undo, a rebuild).
	let version = $state(0);

	const feed = new AnswerFeed(5);
	const run = new EvaluationRun(() => void load());

	async function load() {
		error = null;
		const result = await call(api.GET('/api/taste'));
		if (!result.ok) {
			error = result.message;
			return;
		}
		status = result.data;
		run.sync(result.data.evaluation.running);
	}

	onMount(() => {
		void load();
		void feed.reload();
	});

	// Rebuild
	let rebuildJob = $state<Job | null>(null);
	let rebuildBusy = $state(false);
	let rebuildNote = $state<string | null>(null);
	let stopRebuild: () => void = () => {};
	const rebuilding = $derived(rebuildJob !== null && !isFinal(rebuildJob.state));

	async function rebuild() {
		rebuildBusy = true;
		rebuildNote = null;
		const result = await call(api.POST('/api/taste/rebuild', { body: { force: false } }));
		if (!result.ok) {
			rebuildBusy = false;
			rebuildNote = result.message;
			return;
		}
		rebuildJob = result.data;
		if (result.status === 200) rebuildNote = `A rebuild is already ${result.data.state}.`;
		stopRebuild();
		stopRebuild = followJob(
			result.data.id,
			(job) => {
				rebuildJob = job;
				if (!isFinal(job.state)) return;
				rebuildBusy = false;
				rebuildNote = null;
				toast(
					`Rebuild job ${job.id}: ${describeJob(job)}`,
					job.state === 'succeeded' ? 'good' : 'bad'
				);
				void load();
				version += 1;
			},
			(message) => (rebuildNote = message)
		);
	}

	/** After an undo: the status, the posters, the answers, and the Review count. */
	function changed() {
		void load();
		version += 1;
		feed.forget();
		void feed.reload();
		void refreshPendingReviews();
	}

	function openPosters(at: Exemplar | null = null) {
		postersAt = at;
		popup = 'posters';
	}

	onDestroy(() => {
		stopRebuild();
		run.stop();
	});

	const latest = $derived(status?.evaluation.latest ?? null);
	const previous = $derived(status?.evaluation.previous ?? null);
	const top = $derived(
		cardFigure(
			latest?.summary.seed.same_design ?? 0,
			latest?.summary.seed.evaluated ?? 0,
			previous
				? { count: previous.summary.seed.same_design, of: previous.summary.seed.evaluated }
				: null
		)
	);
	const first3 = $derived(
		cardFigure(latest?.summary.seed.top3 ?? 0, latest?.summary.seed.evaluated ?? 0)
	);
	const liked = $derived(status?.exemplars['active']?.['positive'] ?? 0);
	const disliked = $derived(status?.exemplars['active']?.['negative'] ?? 0);
	const learning = $derived(status ? learningFigure(status.residual) : null);
	const blind = $derived(status?.agreement.blind ?? null);
</script>

<svelte:head><title>Taste · Marquee</title></svelte:head>

{#if error}
	<Notice tone="bad" message="The taste profile could not be loaded. {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !status}
	<Notice tone="loading" message="Loading the taste profile…" />
{:else}
	<div class="page">
		<header class="status">
			<h1>Taste</h1>
			<p class="phrase" data-testid="taste-status">
				{#if rebuilding && rebuildJob}
					<span data-testid="rebuild-job">
						Rebuilding… Rebuild job {rebuildJob.id}: {describeJob(rebuildJob)}
						<a href="/activity?job={rebuildJob.id}">Activity</a>
					</span>
				{:else if !status.profile}
					No taste profile yet
				{:else if status.rebuild_due}
					<span class="due" data-testid="rebuild-due">
						A rebuild is due: your answers changed the posters it learns from
					</span>
				{:else}
					Up to date · built {formatDay(status.profile.created_at)}
				{/if}
			</p>
			<button class="link" type="button" onclick={() => (popup = 'profile')}>Details</button>
			<div class="actions">
				<Button
					busy={run.busy}
					disabled={run.current !== null}
					onclick={() => (run.confirming = true)}>Run a blind evaluation</Button
				>
				<Button
					variant={status.rebuild_due ? 'primary' : 'secondary'}
					busy={rebuildBusy}
					onclick={rebuild}>Rebuild</Button
				>
			</div>
		</header>
		{#if rebuildNote}<p class="note" role="status">{rebuildNote}</p>{/if}
		{#if run.note && popup !== 'evaluation'}<p class="note" role="status">{run.note}</p>{/if}

		<div class="cards">
			<StatCard
				label="Top pick is your design"
				term="blind evaluation"
				value={top.value}
				line={top.line}
				tone={top.trend === 'up' ? 'good' : 'muted'}
				testid="card-top-pick"
				onclick={() => (popup = 'evaluation')}
			/>
			<StatCard
				label="In the first three"
				term="blind evaluation"
				value={first3.value}
				line={first3.line}
				testid="card-first-three"
				onclick={() => (popup = 'evaluation')}
			/>
			<StatCard
				label="Posters it learns from"
				term="exemplars"
				value={String(liked + disliked)}
				line="{liked} liked · {disliked} disliked"
				testid="card-posters"
				onclick={() => openPosters()}
			/>
			{#if learning}
				<StatCard
					label="Learning from your answers"
					term="residual"
					value={learning.value}
					unit={learning.unit}
					line={learning.line}
					testid="card-learning"
					onclick={() => (popup = 'learning')}
				>
					{#if learning.progress !== null}
						<ProgressBar value={learning.progress} label="Movies with answers, of those it needs" />
					{/if}
				</StatCard>
			{/if}
		</div>

		<div class="pair">
			<section class="card landed" data-testid="evaluation-card">
				<div class="head">
					<LabelTerm
						label="Where your posters landed"
						term={latest
							? `blind evaluation ${latest.id} · ${formatDay(latest.finished_at ?? latest.created_at)}`
							: 'blind evaluation'}
						as="h2"
					/>
					<button class="link more" type="button" onclick={() => (popup = 'evaluation')}
						>More</button
					>
				</div>
				{#if run.current}
					<p class="line" role="status" data-testid="evaluation-progress">
						Evaluation {run.current.id} is running: {progressLine(run.current)}
						{#if run.batch}<a href="/activity?job={run.batch.id}">Activity</a>{/if}
						<a href="/taste/evaluations/{run.current.id}">Results so far</a>
					</p>
				{/if}
				{#if latest}
					{#if stateLine(latest)}<p class="line warn">{stateLine(latest)}</p>{/if}
					<OutcomeBar tally={latest.summary.seed} />
				{:else if !run.current}
					<Notice message="No blind evaluation yet." />
				{/if}
				<div class="reviews">
					<button
						class="plain"
						type="button"
						onclick={() => (popup = 'reviews')}
						data-testid="reviews-line"
					>
						<span>
							{#if blind && blind.reviewed > 0}
								Your reviews: kept the top pick in {blind.agreed} of {blind.reviewed}
							{:else}
								Your reviews: none yet
							{/if}
						</span>
						<span class="term">agreement</span>
					</button>
					<a class="wait" href="/review" data-testid="pending-reviews"
						>{status.pending_reviews}
						{status.pending_reviews === 1 ? 'run waits' : 'runs wait'} · Review</a
					>
				</div>
			</section>
			<TasteMapCard />
		</div>

		<section class="card" data-testid="posters-section">
			<div class="head">
				<LabelTerm label="Posters it learns from" term="exemplars" as="h2" />
				<button class="link more" type="button" onclick={() => openPosters()}
					>See all {posterTotal}</button
				>
			</div>
			<PosterRow {version} bind:total={posterTotal} onOpen={(exemplar) => openPosters(exemplar)} />
		</section>

		<section class="card" data-testid="answers-section">
			<div class="head">
				<LabelTerm label="Your answers" term="feedback" as="h2" />
				{#if feed.total > 0}
					<button class="link more" type="button" onclick={() => (popup = 'answers')}
						>See all {feed.total}</button
					>
				{/if}
			</div>
			{#if feed.error}
				<Notice tone="bad" message="Your answers could not be loaded. {feed.error}">
					{#snippet action()}<Button onclick={() => feed.reload()}>Try again</Button>{/snippet}
				</Notice>
			{:else if feed.items === null}
				<Notice tone="loading" message="Loading your answers…" />
			{:else if feed.items.length === 0}
				<Notice message="No feedback yet. Answer a run on the Review page." />
			{:else}
				<AnswerRows {feed} items={feed.items} onChanged={changed} />
			{/if}
		</section>
	</div>

	{#if popup === 'profile'}
		<ProfileDialog {status} onClose={() => (popup = null)} />
	{:else if popup === 'evaluation'}
		<EvaluationDialog evaluation={status.evaluation} {run} onClose={() => (popup = null)} />
	{:else if popup === 'posters'}
		<PostersDialog counts={status.exemplars} selected={postersAt} onClose={() => (popup = null)} />
	{:else if popup === 'learning'}
		<LearningDialog residual={status.residual} onClose={() => (popup = null)} />
	{:else if popup === 'reviews'}
		<ReviewsDialog
			agreement={status.agreement}
			pending={status.pending_reviews}
			onClose={() => (popup = null)}
		/>
	{:else if popup === 'answers'}
		<AnswersDialog onChanged={changed} onClose={() => (popup = null)} />
	{/if}

	<ConfirmDialog
		open={run.confirming}
		title="Run a blind evaluation?"
		message={`This runs ${status.exemplars['active']?.['positive'] ?? 0} movies again, each without its own poster in the taste profile, ` +
			`${duration(status.exemplars['active']?.['positive'] ?? 0)} on the GPU, and downloads their candidates from TMDB again. It changes ` +
			'no poster in your library, no answer, and no taste profile.'}
		confirmLabel="Run it"
		busy={run.busy}
		onConfirm={() => run.start()}
		onCancel={() => (run.confirming = false)}
	/>
{/if}

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: 28px;
		max-width: 1240px;
	}
	.status {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px 18px;
	}
	h1 {
		margin: 0;
		font-size: 19px;
		font-weight: 650;
	}
	.phrase {
		margin: 0;
		color: var(--muted);
		font-size: 13.5px;
	}
	.phrase a,
	.line a {
		color: var(--gold-copy);
		margin-left: 4px;
	}
	.due,
	.warn {
		color: var(--warn-copy);
	}
	.link {
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font-size: 13px;
	}
	.link:hover {
		text-decoration: underline;
	}
	.actions {
		margin-left: auto;
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
	}
	.note {
		margin: -14px 0 0;
		color: var(--muted);
		font-size: 13px;
	}
	.cards {
		display: grid;
		grid-template-columns: repeat(4, minmax(0, 1fr));
		gap: 16px;
	}
	.pair {
		display: grid;
		grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
		gap: 16px;
	}
	.card {
		display: flex;
		flex-direction: column;
		gap: 16px;
		min-width: 0;
		padding: 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.head {
		display: flex;
		align-items: flex-start;
		gap: 12px;
	}
	.more {
		margin-left: auto;
		white-space: nowrap;
	}
	.line {
		margin: 0;
		color: var(--muted);
		font-size: 13px;
	}
	.reviews {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 8px 16px;
		margin-top: auto;
		padding-top: 16px;
		border-top: 1px solid var(--line);
		font-size: 13.5px;
	}
	.plain {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
		padding: 0;
		border: 0;
		background: none;
		color: var(--text);
		text-align: left;
	}
	.plain:hover span:first-child {
		text-decoration: underline;
	}
	.term {
		color: var(--faint);
		font-size: 11.5px;
	}
	.wait {
		margin-left: auto;
		color: var(--gold-copy);
		font-size: 13px;
	}
	@media (max-width: 1100px) {
		.cards {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
	}
	@media (max-width: 900px) {
		.pair {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 560px) {
		.actions {
			margin-left: 0;
		}
		.cards {
			gap: 12px;
		}
		.card {
			padding: 18px 16px;
		}
	}
</style>
