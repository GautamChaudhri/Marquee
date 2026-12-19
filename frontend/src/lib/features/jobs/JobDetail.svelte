<script lang="ts">
	import type { Job, JobEvent } from '#lib/api/types.ts';
	import { formatDuration, formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { canCancel, canRetry, detailHeadline, kindLabel, subjectLabel } from './jobs';
	import StateBadge from './StateBadge.svelte';

	/** One job: its state, error, and events, with Cancel and Retry where the API allows. */
	let {
		job,
		events,
		eventsError = null,
		children = null,
		childrenTotal = null,
		childrenError = null,
		busy = null,
		onCancel,
		onRetry,
		onClose
	}: {
		job: Job;
		events: JobEvent[] | null;
		eventsError?: string | null;
		children?: Job[] | null;
		childrenTotal?: number | null;
		childrenError?: string | null;
		busy?: 'cancel' | 'retry' | null;
		onCancel: () => void;
		onRetry: () => void;
		onClose: () => void;
	} = $props();

	const headline = $derived(detailHeadline(job));
</script>

<section class="detail" aria-label="Job {job.id}" data-testid="job-detail">
	<header>
		<h2>Job {job.id} · {kindLabel(job.kind)}</h2>
		<StateBadge state={job.state} />
		<button class="close" onclick={onClose} aria-label="Close job">×</button>
	</header>
	{#if headline}<p class="line">{headline}</p>{/if}
	{#if job.error}<p class="error" role="alert">{job.error}</p>{/if}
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
		<dt>Run time</dt>
		<dd>{formatDuration(job.started_at, job.finished_at)}</dd>
		<dt>Attempt</dt>
		<dd>{job.attempt} of {job.max_attempts}</dd>
		{#if job.parent_id}<dt>Batch</dt>
			<dd><a href="/activity?job={job.parent_id}" data-testid="job-parent">Job {job.parent_id}</a></dd>{/if}
	</dl>
	<div class="buttons">
		{#if canCancel(job)}
			<Button variant="danger" busy={busy === 'cancel'} disabled={busy !== null} onclick={onCancel}>
				{job.state === 'running' ? 'Stop' : 'Cancel'}
			</Button>
		{/if}
		{#if canRetry(job)}
			<Button busy={busy === 'retry'} disabled={busy !== null} onclick={onRetry}>Retry</Button>
		{/if}
	</div>
	{#if job.kind === 'batch'}
		<h3>Jobs{childrenTotal !== null ? ` (${childrenTotal})` : ''}</h3>
		{#if childrenError}
			<Notice tone="bad" message="Failed to load: {childrenError}" />
		{:else if children === null}
			<Notice tone="loading" message="Loading…" />
		{:else if children.length === 0}
			<Notice message="No jobs." />
		{:else}
			<ul class="children" data-testid="batch-children">
				{#each children as child (child.id)}
					<li>
						<a href="/activity?job={child.id}">#{child.id}</a>
						<span class="child-subject">{subjectLabel(child.subject) ?? kindLabel(child.kind)}</span>
						<StateBadge state={child.state} />
					</li>
				{/each}
			</ul>
			{#if childrenTotal !== null && childrenTotal > children.length}
				<p class="more">Showing first {children.length} of {childrenTotal}.</p>
			{/if}
		{/if}
	{/if}
	<h3>Events</h3>
	{#if eventsError}
		<Notice tone="bad" message="Failed to load: {eventsError}" />
	{:else if events === null}
		<Notice tone="loading" message="Loading…" />
	{:else if events.length === 0}
		<Notice message="No events." />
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
		gap: 10px;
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
	}
	.buttons {
		display: flex;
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
	.children {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 12.5px;
	}
	.children li {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.children a,
	dd a {
		color: var(--gold-copy);
		font-variant-numeric: tabular-nums;
	}
	.child-subject {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.more {
		margin: 0;
		font-size: 12px;
		color: var(--muted);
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
