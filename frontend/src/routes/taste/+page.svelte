<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar, Job, TasteStatus } from '#lib/api/types.ts';
	import { describeJob, followJob, isFinal, jobLine } from '#lib/features/jobs/jobs.ts';
	import { AnswerFeed } from '#lib/features/taste/answerFeed.svelte.ts';
	import AnswerRows from '#lib/features/taste/AnswerRows.svelte';
	import AnswersDialog from '#lib/features/taste/AnswersDialog.svelte';
	import FirstProfile from '#lib/features/jump-start/FirstProfile.svelte';
	import { noProfileBlock } from '#lib/features/jump-start/jumpStart.ts';
	import JumpStartBlock from '#lib/features/jump-start/JumpStartBlock.svelte';
	import BuildProfile from '#lib/features/taste/BuildProfile.svelte';
	import {
		changeSince,
		evaluationConfirmation,
		percentOf,
		stateLine
	} from '#lib/features/taste/evaluation.ts';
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
	import { formatDay } from '#lib/format.ts';
	import { pressOnce } from '#lib/heldKey.ts';
	import { jumpStart, refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';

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

	let reads = 0;
	let gone = false;

	async function load() {
		const mine = ++reads;
		error = null;
		const result = await call(api.GET('/api/taste'));
		// Another read has started since, or the page is gone: this answer is an old one.
		if (mine !== reads || gone) return;
		if (!result.ok) {
			error = result.message;
			return;
		}
		status = result.data;
		if (!result.data.profile_ready) void refreshJumpStart().then(() => (asked = true));
		run.sync(result.data.evaluation.running);
	}

	onMount(() => {
		void load();
		void feed.reload();
	});

	// Rebuild
	let rebuildJob = $state<Job | null>(null);
	let rebuildBusy = $state(false);
	let rebuildNote = $state<{ text: string; bad: boolean } | null>(null);
	let stopRebuild: () => void = () => {};
	const rebuilding = $derived(rebuildJob !== null && !isFinal(rebuildJob.state));

	async function rebuild() {
		if (rebuildBusy) return;
		rebuildBusy = true;
		rebuildNote = null;
		const result = await call(api.POST('/api/taste/rebuild', { body: { force: false } }));
		if (gone) return;
		if (!result.ok) {
			rebuildBusy = false;
			rebuildNote = { text: `Not queued: ${result.message}`, bad: true };
			return;
		}
		rebuildJob = result.data;
		stopRebuild();
		stopRebuild = followJob(
			result.data.id,
			(job) => {
				rebuildJob = job;
				rebuildNote = null;
				if (!isFinal(job.state)) return;
				rebuildBusy = false;
				const reason = buildReason(job);
				if (reason !== null) {
					// Nothing to build is no failure.
					rebuildNote = {
						text: `Not rebuilt: ${reason}`,
						bad: job.state !== 'succeeded'
					};
				}
				toast(jobLine('Taste rebuild', job), job.state === 'succeeded' ? 'good' : 'bad');
				void load();
				version += 1;
			},
			(message) => (rebuildNote = { text: `Failed to load: ${message}`, bad: true })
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
		gone = true;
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
	const ready = $derived(status?.profile_ready ?? false);
	/** What stands in the profile's place: a profile that was registered and is not ready was
	 *  lost. */
	const block = $derived(noProfileBlock(status !== null && status.profile !== null, $jumpStart));
	/** Where jump start stands was asked for, and is known or cannot be read. */
	let asked = $state(false);
	let progress = $state<JumpStartBlock>();
	const learning = $derived(status ? learningFigure(status.residual) : null);
	const blind = $derived(status?.agreement.blind ?? null);
</script>

<svelte:window onkeydowncapture={pressOnce} />

<svelte:head><title>Taste · Marquee</title></svelte:head>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !status}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="page">
		<header class="status">
			<h1 class="sr-only">Taste</h1>
			<div class="words">
				<div class="phrase" data-testid="taste-status">
					{#if ready && status.profile}
						<span class="name">Taste profile</span>
					{:else}
						<span class="name">Taste profile: Not built</span>
					{/if}
					{#if rebuilding && rebuildJob}
						<Badge tone="info">Rebuilding</Badge>
						<span data-testid="rebuild-job">
							{describeJob(rebuildJob)} · Job {rebuildJob.id}
							<TextLink inline href="/activity?job={rebuildJob.id}">View in Activity</TextLink>
						</span>
					{:else if ready && status.profile && status.rebuild_due}
						<Badge tone="warn" testid="rebuild-due">Rebuild due</Badge>
					{:else if ready && status.profile}
						<Badge tone="good">Up to date</Badge>
					{/if}
					{#if ready && status.profile}
						<span>Built: {formatDay(status.profile.created_at)}</span>
						<span class="more"
							><Button variant="link" size="sm" onclick={() => (popup = 'profile')}>Details</Button
							></span
						>
					{/if}
				</div>
				{#if rebuildNote}
					<Note tone={rebuildNote.bad ? 'bad' : 'muted'} live testid="rebuild-note"
						>{rebuildNote.text}</Note
					>
				{/if}
			</div>
			{#if ready}
				<Button
					variant={status.rebuild_due ? 'primary' : 'secondary'}
					busy={rebuildBusy}
					onclick={rebuild}>Rebuild profile</Button
				>
			{/if}
		</header>
		{#if !ready}
			{#if block === 'rebuild'}
				<BuildProfile {liked} problem={$jumpStart?.problem?.text} onBuilt={changed} />
			{:else if block === 'active'}
				<JumpStartBlock bind:this={progress} onBuilt={changed} />
			{:else if $jumpStart === null && !asked}
				<Notice tone="loading" message="Loading…" />
			{:else}
				<FirstProfile place="taste" onBuilt={changed} onStarted={() => progress?.focus()} />
			{/if}
		{/if}

		<div class="pair">
			<Card pad="even" labelledby="taste-placement" testid="evaluation-card">
				<div class="stack">
					<CardHead id="taste-placement" title="Placement of your posters">
						{#snippet actions()}
							{#if latest || run.current}
								<Button variant="link" onclick={() => (popup = 'evaluation')}>Details</Button>
							{/if}
						{/snippet}
					</CardHead>
					<RunningLine {run} />
					{#if latest}
						{#if stateLine(latest)}<Note tone="warn">{stateLine(latest)}</Note>{/if}
						<div class="figures">
							<div class="figure" data-testid="figure-top-pick">
								<span class="label">Top pick match</span>
								<span class="value big">{topNow ?? 0}%</span>
								{#if change}
									<span class="change {change.tone}" data-testid="figure-change">{change.text}</span
									>
								{/if}
							</div>
							<div class="figure" data-testid="figure-first-three">
								<span class="label">First 3 designs</span>
								<span class="value">{first3 ?? 0}%</span>
							</div>
						</div>
						<OutcomeBar tally={latest.summary.seed} />
					{:else if !run.current}
						<Notice plain message="No blind evaluations" />
					{/if}
					<div class="run">
						<Button
							busy={run.busy}
							disabled={run.current !== null}
							onclick={(e) => void run.ask(e.currentTarget)}>Run blind evaluation</Button
						>
						{#if run.note}<Note tone="bad" live testid="evaluation-note">{run.note}</Note>{/if}
					</div>
				</div>
			</Card>
			<TasteMapCard {version} />
		</div>

		<Card pad="even" labelledby="taste-posters" testid="posters-section">
			<CardHead id="taste-posters" title="Training posters">
				{#snippet actions()}
					<Button
						variant="link"
						aria-label="All training posters: {liked + disliked}"
						onclick={() => openPosters()}>All {liked + disliked}</Button
					>
				{/snippet}
			</CardHead>
			<PosterRow {version} onOpen={(exemplar) => openPosters(exemplar)} />
		</Card>

		<Card pad="even" labelledby="taste-answers" testid="answers-section">
			<CardHead id="taste-answers" title="Your answers">
				{#snippet actions()}
					{#if feed.total > 0}
						<Button
							variant="link"
							aria-label="All answers: {feed.total}"
							onclick={() => (popup = 'answers')}>All {feed.total}</Button
						>
					{/if}
				{/snippet}
			</CardHead>
			<div class="tiles">
				<StatCard
					label="Top pick agreement"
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
				<Notice
					plain
					tone="bad"
					message="Failed to load: {feed.error}"
					onRetry={() => feed.reload()}
				/>
			{:else if feed.items === null}
				<Notice plain tone="loading" message="Loading…" />
			{:else if feed.items.length === 0}
				<Notice plain message="No answers" />
			{:else}
				<AnswerRows {feed} items={feed.items} onChanged={changed} />
			{/if}
		</Card>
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
		message={evaluationConfirmation(liked)}
		confirmLabel="Run blind evaluation"
		busy={run.busy}
		onConfirm={() => run.start()}
		onCancel={() => (run.confirming = false)}
	/>
{/if}

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	.status {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-8) var(--space-20);
	}
	.words {
		flex: 1 1 0;
		min-width: min(100%, 15rem);
	}
	.phrase {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-12);
		min-height: var(--control-h);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	/* The button's invisible edge is not a gap. */
	.more {
		margin-left: -11px;
	}
	.name {
		color: var(--text);
		font-size: var(--fs-card);
		font-weight: 600;
	}
	.pair {
		display: grid;
		grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
		gap: var(--space-16);
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		height: 100%;
	}
	/* The page's one large figure, with the smaller one beside it, on one base line. */
	.figures {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-12) var(--space-24);
	}
	.figure {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-6) var(--space-12);
	}
	.label {
		flex-basis: 100%;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.value {
		font-size: var(--fs-figure);
		font-weight: 600;
		line-height: 1;
		font-variant-numeric: tabular-nums;
	}
	.big {
		font-size: 44px;
		letter-spacing: -0.01em;
	}
	.change {
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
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
		gap: var(--space-8) var(--space-12);
		margin-top: auto;
		padding-top: var(--space-4);
	}
	.tiles {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-12);
		margin-bottom: var(--space-12);
	}
	@media (max-width: 1000px) {
		.pair {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 480px) {
		.tiles {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
