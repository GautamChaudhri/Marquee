<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { Job, JobEvent } from '#lib/api/types.ts';
	import { formatSeconds, formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import FactList, { type Fact } from '#lib/ui/FactList.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import {
		type DetailAction,
		batchName,
		batchResult,
		evaluationIdOf,
		jobSeconds,
		resultLine,
		runIdOf,
		stageCount,
		stageParts,
		waitedSeconds
	} from './activity';
	import BatchBar from './BatchBar.svelte';
	import {
		canCancel,
		canRetry,
		detailHeadline,
		errorLine,
		eventLabel,
		eventMessage,
		kindLabel,
		subjectLabel
	} from './jobs';
	import StateBadge from './StateBadge.svelte';

	/** One job: its state, times, result, a run's stages, its events, and what may be done
	 *  with it. A batch shows its children's counts, "Cancel batch", and "Retry failed". */
	let {
		job,
		events,
		eventsError = null,
		busy = null,
		now,
		onAction,
		onClose
	}: {
		job: Job;
		events: JobEvent[] | null;
		eventsError?: string | null;
		busy?: DetailAction | null;
		now: number;
		onAction: (action: DetailAction) => void;
		onClose: () => void;
	} = $props();

	const isBatch = $derived(job.job_class === 'batch');
	const stages = $derived(stageParts(job.result));
	const waited = $derived(waitedSeconds(job));
	const took = $derived(jobSeconds(job, now));
	const evaluation = $derived(evaluationIdOf(job));
	const runId = $derived(runIdOf(job));
	const movieId = $derived(job.subject?.movie_id);
	const error = $derived(errorLine(job));
	// One line under the title: progress while it runs, what it produced once it succeeded.
	// The state is in the badge and a failure's error just below, so neither is repeated.
	const headline = $derived(
		isBatch ? '' : job.state === 'succeeded' ? resultLine(job).text : detailHeadline(job)
	);

	// "View in Review" only for a run that still exists: one read when the panel opens.
	let runExists = $state<number | null>(null);
	$effect(() => {
		const id = runId;
		const movie = movieId;
		runExists = null;
		if (id === null || movie === undefined) return;
		// An answer that comes once another job is open says nothing about that one.
		let shown = true;
		void (async () => {
			const result = await call(
				api.GET('/api/runs', { params: { query: { movie_id: movie, page_size: 200 } } })
			);
			if (shown && result.ok && result.data.items.some((run) => run.id === id)) runExists = id;
		})();
		return () => (shown = false);
	});

	const facts = $derived<Fact[]>([
		...(job.subject ? [{ label: 'Movie', value: movieLink }] : []),
		{ label: 'Queued', value: formatWhen(job.created_at) },
		{ label: 'Started', value: formatWhen(job.started_at) },
		{ label: 'Finished', value: formatWhen(job.finished_at) },
		...(waited === null ? [] : [{ label: 'Wait time', value: formatSeconds(waited) }]),
		...(took === null ? [] : [{ label: 'Run time', value: formatSeconds(took) }]),
		...(isBatch ? [] : [{ label: 'Attempt', value: `${job.attempt} of ${job.max_attempts}` }]),
		...(job.parent_id ? [{ label: 'Batch', value: batchLink }] : []),
		...(job.dismissed_at
			? [{ label: 'Dismissed', value: formatWhen(job.dismissed_at), testid: 'job-dismissed' }]
			: [])
	]);

	const cancellable = $derived(canCancel(job));
	const retriable = $derived(!isBatch && canRetry(job));
	const failedMovies = $derived(isBatch && (job.children?.failed ?? 0) > 0);
	const acts = $derived(
		cancellable ||
			retriable ||
			failedMovies ||
			job.counts_as_issue ||
			runExists !== null ||
			evaluation !== null
	);

	const STAGE_TONES = 8;
</script>

{#snippet movieLink()}
	{#if job.subject}<TextLink href="/movies/{job.subject.movie_id}" data-testid="job-movie"
			>{subjectLabel(job.subject)}</TextLink
		>{/if}
{/snippet}
{#snippet batchLink()}
	<TextLink href="/activity?job={job.parent_id}" data-sveltekit-reset="false"
		>Job {job.parent_id}</TextLink
	>
{/snippet}

{#snippet act(action: DetailAction, words: string)}
	<Button
		size="sm"
		variant={action === 'cancel' && job.state === 'running' ? 'danger' : 'secondary'}
		busy={busy === action}
		disabled={busy !== null}
		onclick={() => onAction(action)}>{words}</Button
	>
{/snippet}

<Card as="div" pad="even" testid="job-detail">
	<CardHead title="Job {job.id} · {isBatch ? batchName(job) : kindLabel(job.kind)}">
		<StateBadge state={job.state} />
		{#snippet actions()}
			<Button icon="x" look="bare" aria-label="Close" onclick={onClose} />
		{/snippet}
	</CardHead>
	<div class="detail">
		{#if headline}<p data-testid="job-headline">{headline}</p>{/if}
		{#if error}<Notice tone="bad" message={error} testid="job-error" />{/if}

		{#if isBatch && job.children}
			<div class="batch" data-testid="detail-batch">
				<BatchBar children={job.children} />
				<p>{batchResult(job).text}</p>
			</div>
		{/if}

		{#if acts}
			<div class="acts">
				{#if runExists !== null}<TextLink href="/review/{runExists}" data-testid="open-review"
						>View in Review</TextLink
					>{/if}
				{#if evaluation !== null}<TextLink
						href="/taste/evaluations/{evaluation}"
						data-testid="open-results">View results</TextLink
					>{/if}
				{#if retriable}{@render act('retry', 'Retry')}{/if}
				{#if failedMovies}{@render act('retry_failed', 'Retry failed')}{/if}
				{#if !isBatch && job.counts_as_issue}{@render act('dismiss', 'Dismiss')}{/if}
				<!-- What stops work stands apart, at the other end. -->
				{#if cancellable}<span class="apart"
						>{@render act('cancel', isBatch ? 'Cancel batch' : 'Cancel')}</span
					>{/if}
			</div>
		{/if}

		<FactList {facts} />

		{#if stages.length}
			<div class="stages" data-testid="stage-bar">
				<div class="stage-bar" aria-hidden="true">
					{#each stages as part, index (part.name)}
						<span
							style:--stage="var(--map-cat-{(index % STAGE_TONES) + 1})"
							style:flex-grow={Math.max(part.share, 0.01)}
							title="{part.name}: {formatSeconds(part.seconds)}"
						></span>
					{/each}
				</div>
				<ol class="stage-list">
					{#each stages as part, index (part.name)}
						<li>
							<span
								class="key"
								style:--stage="var(--map-cat-{(index % STAGE_TONES) + 1})"
								aria-hidden="true"
							></span>
							<span class="stage-name">{part.name}</span>
							<span class="figure">{formatSeconds(part.seconds)}</span>
							<span class="figure count">{stageCount(part)}</span>
						</li>
					{/each}
				</ol>
			</div>
		{/if}

		<section class="log" aria-labelledby="job-events-head">
			<h3 id="job-events-head">Events</h3>
			{#if eventsError}
				<Notice plain tone="bad" message="Failed to load: {eventsError}" />
			{:else if events === null}
				<Notice plain tone="loading" message="Loading…" />
			{:else if events.length === 0}
				<Notice plain message="No events" />
			{:else}
				<ol class="events" data-testid="job-events">
					{#each events as event (event.id)}
						{@const message = eventMessage(event)}
						<li>
							<span class="type">{eventLabel(event.type)}</span>
							<span class="figure">{formatWhen(event.at)}</span>
							{#if message}<span class="message">{message}</span>{/if}
						</li>
					{/each}
				</ol>
			{/if}
		</section>
	</div>
</Card>

<style>
	.detail {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
	}
	.batch {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.acts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-12);
	}
	.apart {
		margin-left: auto;
	}
	.stages {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
	}
	.stage-bar {
		display: flex;
		gap: var(--space-2);
		height: 10px;
		border-radius: var(--radius-pill);
		overflow: hidden;
	}
	/* The stages in order, each in one of the taste map's category colours. */
	.stage-bar > span {
		flex-basis: 0;
		min-width: 3px;
		background: var(--stage);
	}
	.key {
		width: 9px;
		height: 9px;
		border-radius: calc(var(--radius-xs) / 2);
		background: var(--stage);
	}
	ol {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: var(--space-6);
	}
	.stage-list li {
		display: grid;
		grid-template-columns: 9px minmax(0, 1fr) auto auto;
		align-items: center;
		gap: var(--space-8);
	}
	.figure {
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.count {
		min-width: 9.5em;
	}
	h3 {
		margin: 0 0 var(--space-8);
		font-size: var(--fs-control);
		font-weight: 600;
	}
	.events li {
		display: grid;
		grid-template-columns: 120px minmax(0, 1fr);
		gap: 0 var(--space-12);
	}
	.message {
		grid-column: 2;
		color: var(--muted);
		overflow-wrap: anywhere;
	}
</style>
