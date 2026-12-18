<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { Job, JobEvent } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		type DetailAction,
		batchName,
		batchResult,
		evaluationIdOf,
		formatSeconds,
		jobSeconds,
		resultLine,
		runIdOf,
		stageCount,
		stageParts,
		waitedSeconds
	} from './activity';
	import BatchBar from './BatchBar.svelte';
	import { canCancel, canRetry, detailHeadline, kindLabel, subjectLabel } from './jobs';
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
	// One line under the title: progress while it runs, what it produced once it succeeded.
	// The state is in the badge and a failure's error just below, so neither is repeated.
	const headline = $derived(
		isBatch || job.state === 'failed' || job.state === 'cancelled'
			? ''
			: job.state === 'succeeded'
				? resultLine(job).text
				: detailHeadline(job)
	);

	// "Open review" only for a run that still exists: one read when the panel opens.
	let runExists = $state<number | null>(null);
	$effect(() => {
		const id = runId;
		const movie = job.subject?.movie_id;
		runExists = null;
		if (id === null || movie === undefined) return;
		void (async () => {
			const result = await call(
				api.GET('/api/runs', { params: { query: { movie_id: movie, page_size: 200 } } })
			);
			if (result.ok && result.data.items.some((run) => run.id === id)) runExists = id;
		})();
	});

	const STAGE_TONES = ['s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8'];
</script>

<section class="detail" aria-label="Job {job.id}" data-testid="job-detail">
	<header>
		<h2>Job {job.id} · {isBatch ? batchName(job) : kindLabel(job.kind)}</h2>
		<StateBadge state={job.state} />
		<button class="close" onclick={onClose} aria-label="Close the job">×</button>
	</header>
	{#if headline}<p class="line" data-testid="job-headline">{headline}</p>{/if}
	{#if job.error}<p class="error" role="alert">{job.error}</p>{/if}

	{#if isBatch && job.children}
		<div class="batch" data-testid="detail-batch">
			<BatchBar children={job.children} />
			<p class="line">{batchResult(job).text}</p>
		</div>
	{/if}

	<dl>
		{#if job.subject}<dt>Movie</dt>
			<dd>
				<a href="/movies/{job.subject.movie_id}" data-testid="job-movie"
					>{subjectLabel(job.subject)}</a
				>
			</dd>{/if}
		<dt>Queued</dt>
		<dd>{formatWhen(job.created_at)}</dd>
		<dt>Started</dt>
		<dd>{formatWhen(job.started_at)}</dd>
		<dt>Finished</dt>
		<dd>{formatWhen(job.finished_at)}</dd>
		{#if waited !== null}<dt>Waited</dt>
			<dd>{formatSeconds(waited)}</dd>{/if}
		{#if took !== null}<dt>Duration</dt>
			<dd>{formatSeconds(took)}</dd>{/if}
		{#if !isBatch}<dt>Attempt</dt>
			<dd>{job.attempt} of {job.max_attempts}</dd>{/if}
		{#if job.parent_id}<dt>Batch</dt>
			<dd><a href="/activity?job={job.parent_id}">Job {job.parent_id}</a></dd>{/if}
		{#if job.dismissed_at}<dt>Dismissed</dt>
			<dd data-testid="job-dismissed">{formatWhen(job.dismissed_at)}</dd>{/if}
	</dl>

	{#if stages.length}
		<div class="stages" data-testid="stage-bar">
			<div class="stage-bar" aria-hidden="true">
				{#each stages as part, index (part.name)}
					<span
						class="seg {STAGE_TONES[index % STAGE_TONES.length]}"
						style:flex-grow={Math.max(part.share, 0.01)}
						title="{part.name} · {formatSeconds(part.seconds)}"
					></span>
				{/each}
			</div>
			<ol class="stage-list">
				{#each stages as part, index (part.name)}
					<li>
						<span class="key {STAGE_TONES[index % STAGE_TONES.length]}" aria-hidden="true"></span>
						<span class="stage-name">{part.name}</span>
						<span class="stage-time">{formatSeconds(part.seconds)}</span>
						<span class="stage-count">{stageCount(part)}</span>
					</li>
				{/each}
			</ol>
		</div>
	{/if}

	{#if runExists !== null || evaluation !== null}
		<div class="links">
			{#if runExists !== null}<a href="/review/{runExists}" data-testid="open-review">Open review</a
				>{/if}
			{#if evaluation !== null}<a href="/taste/evaluations/{evaluation}" data-testid="open-results"
					>Open results</a
				>{/if}
		</div>
	{/if}

	<div class="buttons">
		{#if isBatch}
			{#if canCancel(job)}
				<Button
					variant="danger"
					busy={busy === 'cancel'}
					disabled={busy !== null}
					onclick={() => onAction('cancel')}>Cancel batch</Button
				>
			{/if}
			{#if job.children?.failed}
				<Button
					busy={busy === 'retry_failed'}
					disabled={busy !== null}
					onclick={() => onAction('retry_failed')}>Retry failed</Button
				>
			{/if}
		{:else}
			{#if canCancel(job)}
				<Button
					variant="danger"
					busy={busy === 'cancel'}
					disabled={busy !== null}
					onclick={() => onAction('cancel')}
				>
					{job.state === 'running' ? 'Ask it to stop' : 'Cancel'}
				</Button>
			{/if}
			{#if canRetry(job)}
				<Button busy={busy === 'retry'} disabled={busy !== null} onclick={() => onAction('retry')}
					>Retry</Button
				>
			{/if}
			{#if job.counts_as_issue}
				<Button
					busy={busy === 'dismiss'}
					disabled={busy !== null}
					onclick={() => onAction('dismiss')}>Dismiss</Button
				>
			{/if}
		{/if}
	</div>

	<h3>Events</h3>
	{#if eventsError}
		<Notice tone="bad" message="The events could not be loaded. {eventsError}" />
	{:else if events === null}
		<Notice tone="loading" message="Loading the events…" />
	{:else if events.length === 0}
		<Notice message="No events yet." />
	{:else}
		<ol class="events" data-testid="job-events">
			{#each events as event (event.id)}
				<li>
					<span class="type">{event.type.replaceAll('_', ' ')}</span>
					<span class="when">{formatWhen(event.at)}</span>
					{#if event.message}<span class="message">{event.message}</span>{/if}
				</li>
			{/each}
		</ol>
	{/if}
</section>

<style>
	.detail {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 14px 16px;
		border: 1px solid var(--line2);
		border-radius: var(--radius);
		background: var(--panel);
	}
	header {
		display: flex;
		align-items: center;
		gap: 10px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
	}
	.close {
		margin-left: auto;
		border: 0;
		background: none;
		color: var(--muted);
		font-size: 18px;
		line-height: 1;
	}
	.line {
		margin: 0;
		font-size: 13px;
	}
	.error {
		margin: 0;
		padding: 8px 10px;
		border-radius: var(--radius-sm);
		background: color-mix(in srgb, var(--bad) 10%, var(--panel));
		color: var(--bad);
		font-size: 12.5px;
		overflow-wrap: anywhere;
	}
	.batch {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	dl {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 4px 12px;
		margin: 0;
		font-size: 12.5px;
	}
	dt {
		color: var(--muted);
	}
	dd {
		margin: 0;
		font-variant-numeric: tabular-nums;
	}
	dd a,
	.links a {
		color: var(--gold-copy);
	}
	.stages {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.stage-bar {
		display: flex;
		gap: 2px;
		height: 10px;
		border-radius: var(--radius-pill);
		overflow: hidden;
	}
	.seg {
		flex-basis: 0;
		min-width: 3px;
	}
	/* The stages in order, each in one of the taste map's category colours. */
	.s1 {
		background: var(--map-cat-1);
	}
	.s2 {
		background: var(--map-cat-2);
	}
	.s3 {
		background: var(--map-cat-3);
	}
	.s4 {
		background: var(--map-cat-4);
	}
	.s5 {
		background: var(--map-cat-5);
	}
	.s6 {
		background: var(--map-cat-6);
	}
	.s7 {
		background: var(--map-cat-7);
	}
	.s8 {
		background: var(--map-cat-8);
	}
	.stage-list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 4px;
		font-size: 12.5px;
	}
	.stage-list li {
		display: grid;
		grid-template-columns: 10px minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 8px;
	}
	.key {
		width: 9px;
		height: 9px;
		border-radius: 2px;
	}
	.stage-time {
		color: var(--muted);
		font-variant-numeric: tabular-nums;
		text-align: right;
	}
	.stage-count {
		min-width: 9.5em;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.links {
		display: flex;
		gap: 16px;
		font-size: 13px;
	}
	.buttons {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.buttons:empty {
		display: none;
	}
	h3 {
		margin: 6px 0 0;
		font-size: 13px;
	}
	.events {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 12.5px;
	}
	.events li {
		display: grid;
		grid-template-columns: 120px minmax(0, 1fr);
		gap: 0 10px;
	}
	.type {
		font-weight: 600;
		text-transform: capitalize;
	}
	.when {
		color: var(--muted);
	}
	.message {
		grid-column: 2;
		color: var(--muted);
		overflow-wrap: anywhere;
	}
</style>
