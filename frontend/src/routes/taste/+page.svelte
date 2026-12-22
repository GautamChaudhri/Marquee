<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar, Job, TasteStatus } from '#lib/api/types.ts';
	import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import { AnswerFeed } from '#lib/features/taste/answerFeed.svelte.ts';
	import AnswerRows from '#lib/features/taste/AnswerRows.svelte';
	import AnswersDialog from '#lib/features/taste/AnswersDialog.svelte';
	import BuildProfile from '#lib/features/taste/BuildProfile.svelte';
	import { changeSince, duration, percentOf, stateLine } from '#lib/features/taste/evaluation.ts';
	import EvaluationDialog from '#lib/features/taste/EvaluationDialog.svelte';
	import { EvaluationRun } from '#lib/features/taste/evaluationRun.svelte.ts';
	import LearningDialog from '#lib/features/taste/LearningDialog.svelte';
	import OutcomeBar from '#lib/features/taste/OutcomeBar.svelte';
	import PosterRow from '#lib/features/taste/PosterRow.svelte';
	import PostersDialog from '#lib/features/taste/PostersDialog.svelte';
	import ProfileDialog from '#lib/features/taste/ProfileDialog.svelte';
	import ReviewsDialog from '#lib/features/taste/ReviewsDialog.svelte';
	import RunningLine from '#lib/features/taste/RunningLine.svelte';
	import { buildReason, learningFigure } from '#lib/features/taste/taste.ts';
	import TasteMapCard from '#lib/features/taste/TasteMapCard.svelte';
	import { sentence } from '#lib/features/setup/taste.ts';
	import { formatDay } from '#lib/format.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';

	/** Everything Marquee knows about the owner's taste, on one calm page: the profile's
	 *  status, where the hand-picked posters landed beside the taste map, one row of the
	 *  posters it learns from, and the owner's answers with two tiles (reviews, learning).
	 *  Each fact appears once; each popup has one way in, and one popup is open at a time. */
	type Popup = 'profile' | 'evaluation' | 'posters' | 'learning' | 'reviews' | 'answers';

	let status = $state<TasteStatus | null>(null);
	let error = $state<string | null>(null);
	let popup = $state<Popup | null>(null);
	let postersAt = $state<Exemplar | null>(null);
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
		if (result.status === 200) rebuildNote = `Rebuild already ${result.data.state}`;
		stopRebuild();
		stopRebuild = followJob(
			result.data.id,
			(job) => {
				rebuildJob = job;
				if (!isFinal(job.state)) return;
				rebuildBusy = false;
				const reason = buildReason(job);
				rebuildNote = reason && `Not rebuilt: ${sentence(reason)}`;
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
	const topNow = $derived(
		latest ? percentOf(latest.summary.seed.same_design, latest.summary.seed.evaluated) : null
	);
	const first3 = $derived(
		latest ? percentOf(latest.summary.seed.top3, latest.summary.seed.evaluated) : null
	);
	const topWas = $derived(
		previous ? percentOf(previous.summary.seed.same_design, previous.summary.seed.evaluated) : null
	);
	const change = $derived(
		previous && topNow !== null && topWas !== null ? changeSince(topNow, topWas, previous.id) : null
	);
	const liked = $derived(status?.exemplars['active']?.['positive'] ?? 0);
	const disliked = $derived(status?.exemplars['active']?.['negative'] ?? 0);
	const records = $derived(
		Object.values(status?.exemplars ?? {})
			.flatMap((byPolarity) => Object.values(byPolarity))
			.reduce((sum, n) => sum + n, 0)
	);
	const ready = $derived(status?.profile_ready ?? false);
	const learning = $derived(status ? learningFigure(status.residual) : null);
	const blind = $derived(status?.agreement.blind ?? null);
	const movies = $derived(liked);
</script>

<svelte:head><title>Taste · Marquee</title></svelte:head>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !status}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="page">
		<header class="status">
			<h1 class="sr-only">Taste</h1>
			<div class="phrase" data-testid="taste-status">
				{#if ready && status.profile}
					<span class="name">Taste profile {status.profile.id}</span>
				{:else}
					<span class="name">No taste profile</span>
				{/if}
				{#if rebuilding && rebuildJob}
					<Badge tone="info">Rebuilding</Badge>
					<span data-testid="rebuild-job">
						Job {rebuildJob.id}: {describeJob(rebuildJob)}
						<a href="/activity?job={rebuildJob.id}">View in Activity</a>
					</span>
				{:else if ready && status.profile && status.rebuild_due}
					<Badge tone="warn" testid="rebuild-due">Rebuild due</Badge>
				{:else if ready && status.profile}
					<Badge tone="good">Up to date</Badge>
				{/if}
				{#if ready && status.profile}
					<span class="built">Built: {formatDay(status.profile.created_at)}</span>
					<button class="link" type="button" onclick={() => (popup = 'profile')}>Profile</button>
				{/if}
			</div>
			{#if ready}
				<div class="actions">
					<Button
						variant={status.rebuild_due ? 'primary' : 'secondary'}
						busy={rebuildBusy}
						onclick={rebuild}>Rebuild</Button
					>
				</div>
			{/if}
		</header>
		{#if !ready}<BuildProfile {liked} {records} onBuilt={changed} />{/if}
		{#if rebuildNote}<p class="note" role="status">{rebuildNote}</p>{/if}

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
					{#if latest || run.current}
						<button class="link more" type="button" onclick={() => (popup = 'evaluation')}
							>Details</button
						>
					{/if}
				</div>
				<RunningLine {run} />
				{#if latest}
					{#if stateLine(latest)}<p class="line warn">{stateLine(latest)}</p>{/if}
					<div class="figures">
						<div class="figure big" data-testid="figure-top-pick">
							<span class="value">{topNow ?? 0}%</span>
							<span class="label">Top pick match</span>
							{#if change}
								<span class="change {change.tone}" data-testid="figure-change">{change.text}</span>
							{/if}
						</div>
						<div class="figure" data-testid="figure-first-three">
							<span class="value">{first3 ?? 0}%</span>
							<span class="label">First 3 designs</span>
						</div>
					</div>
					<OutcomeBar tally={latest.summary.seed} />
				{:else if !run.current}
					<Notice message="No blind evaluations." />
				{/if}
				<div class="run">
					<Button busy={run.busy} disabled={run.current !== null} onclick={() => void run.ask()}
						>Run blind evaluation</Button
					>
					{#if run.note}<span class="line" role="status">{run.note}</span>{/if}
				</div>
			</section>
			<TasteMapCard />
		</div>

		<section class="card" data-testid="posters-section">
			<div class="head">
				<LabelTerm label="Training posters" term="exemplars" as="h2" />
				<button
					class="link more"
					type="button"
					aria-label="All {liked + disliked} {liked + disliked === 1 ? 'poster' : 'posters'}"
					onclick={() => openPosters()}>All {liked + disliked}</button
				>
			</div>
			<PosterRow {version} onOpen={(exemplar) => openPosters(exemplar)} />
		</section>

		<section class="card" data-testid="answers-section">
			<div class="head">
				<LabelTerm label="Your answers" term="feedback" as="h2" />
				{#if feed.total > 0}
					<button
						class="link more"
						type="button"
						aria-label="All {feed.total} {feed.total === 1 ? 'answer' : 'answers'}"
						onclick={() => (popup = 'answers')}>All {feed.total}</button
					>
				{/if}
			</div>
			<div class="tiles">
				<StatCard
					label="Top pick kept"
					term="agreement"
					value={blind && blind.reviewed > 0 ? String(blind.agreed) : '–'}
					unit={blind && blind.reviewed > 0
						? `of ${blind.reviewed} blind ${blind.reviewed === 1 ? 'review' : 'reviews'}`
						: 'No blind reviews'}
					testid="card-reviews"
					onclick={() => (popup = 'reviews')}
				/>
				{#if learning}
					<StatCard
						label="Learned correction"
						term="residual"
						value={learning.value}
						unit={learning.unit}
						line={learning.line}
						testid="card-learning"
						onclick={() => (popup = 'learning')}
					>
						{#if learning.progress !== null}
							<ProgressBar value={learning.progress} label="Movies with answers" />
						{/if}
					</StatCard>
				{/if}
			</div>
			{#if feed.error}
				<Notice tone="bad" message="Failed to load: {feed.error}">
					{#snippet action()}<Button onclick={() => feed.reload()}>Try again</Button>{/snippet}
				</Notice>
			{:else if feed.items === null}
				<Notice tone="loading" message="Loading…" />
			{:else if feed.items.length === 0}
				<Notice message="No answers." />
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
		<PostersDialog
			counts={status.exemplars}
			selected={postersAt}
			onChanged={changed}
			onClose={() => (popup = null)}
		/>
	{:else if popup === 'learning'}
		<LearningDialog residual={status.residual} onClose={() => (popup = null)} />
	{:else if popup === 'reviews'}
		<ReviewsDialog agreement={status.agreement} onClose={() => (popup = null)} />
	{:else if popup === 'answers'}
		<AnswersDialog onChanged={changed} onClose={() => (popup = null)} />
	{/if}

	<ConfirmDialog
		open={run.confirming}
		title="Run blind evaluation?"
		message={`Movies: ${movies} · Estimated time: ${duration(movies)} · Re-downloads candidates from TMDB. ` +
			'Posters, answers, and profile are unchanged.'}
		confirmLabel="Run evaluation"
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
	}
	.status {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px 18px;
	}
	.phrase {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 14px;
		color: var(--muted);
		font-size: 13.5px;
	}
	.name {
		color: var(--text);
		font-size: 15px;
		font-weight: 600;
	}
	.phrase a {
		color: var(--gold-copy);
		margin-left: 6px;
	}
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
	.pair {
		display: grid;
		grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
		gap: 16px;
	}
	.card {
		display: flex;
		flex-direction: column;
		gap: 18px;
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
	/* The page's one large figure, with the smaller one beside it. */
	.figures {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 12px 44px;
	}
	.figure {
		display: grid;
		grid-template-columns: auto auto;
		align-items: baseline;
		column-gap: 14px;
		row-gap: 6px;
	}
	.value {
		grid-column: 1;
		font-size: 24px;
		font-weight: 600;
		line-height: 1;
		font-variant-numeric: tabular-nums;
	}
	.big .value {
		font-size: 44px;
		letter-spacing: -0.01em;
	}
	.label {
		grid-column: 1 / -1;
		grid-row: 2;
		color: var(--muted);
		font-size: 13px;
	}
	.change {
		grid-column: 2;
		grid-row: 1;
		font-size: 13px;
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.change.good {
		color: var(--good);
	}
	.change.low {
		color: var(--low);
	}
	.change.muted {
		color: var(--muted);
	}
	.run {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px 14px;
		margin-top: auto;
		padding-top: 4px;
	}
	.tiles {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 16px;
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
		.card {
			padding: 18px 16px;
		}
		.tiles {
			gap: 12px;
		}
		.big .value {
			font-size: 38px;
		}
	}
</style>
