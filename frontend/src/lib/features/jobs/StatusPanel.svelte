<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Job, WorkerInfo, WorkerIssue } from '#lib/api/types.ts';
	import { formatEstimate, formatSeconds } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Status from '#lib/ui/Status.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import {
		activeLine,
		batchName,
		type DetailAction,
		gpuLine,
		issueLine,
		remainingSeconds,
		workerView
	} from './activity';
	import BatchBar from './BatchBar.svelte';

	/** The worker's state as a pill in its colour, what runs now (with its batch's progress),
	 *  each open issue with its button, and, at the foot, whatever the page adds. */
	let {
		info,
		unreachable,
		batches,
		typical = {},
		now,
		busy,
		onOpen,
		onRetry,
		onDismiss,
		children
	}: {
		info: WorkerInfo | null;
		unreachable: boolean;
		/** The batch of each running job that has one, by id. */
		batches: Record<number, Job>;
		/** Each kind's typical seconds, from the summary. */
		typical?: Record<string, number>;
		now: number;
		/** What is being asked of a job now, by its id. */
		busy: Readonly<Record<number, DetailAction>>;
		/** A running job's link was followed. */
		onOpen: (job: Job, e: MouseEvent) => void;
		onRetry: (job: Job) => void;
		onDismiss: (job: Job) => void;
		children?: Snippet;
	} = $props();

	const view = $derived(workerView(info, unreachable));
	const offline = $derived(view.word === 'Offline');
	const gpu = $derived(offline || unreachable ? null : gpuLine(info));

	const ISSUE_LINKS = {
		general: { href: '/settings?tab=general', label: 'General settings' },
		connections: { href: '/settings?tab=connections', label: 'Connections settings' },
		health: { href: '/settings?tab=system', label: 'System settings' },
		backups: { href: '/settings?tab=backups', label: 'Backups settings' }
	} as const;

	function batchProgress(parent: Job) {
		const c = parent.children;
		if (!c) return null;
		const done = c.succeeded + c.failed + c.cancelled;
		const started = parent.started_at ? new Date(parent.started_at).getTime() : null;
		const elapsed = started === null ? null : Math.max(0, (now - started) / 1000);
		const remaining =
			elapsed === null ? null : remainingSeconds(elapsed, done, c.total, typical['poster_run']);
		return {
			name: batchName(parent),
			position: `${Math.min(done + c.running, c.total)} of ${c.total}`,
			times: [
				elapsed === null ? '' : `Elapsed: ${formatSeconds(elapsed)}`,
				remaining === null ? '' : `Remaining: ${formatEstimate(remaining)}`
			]
				.filter(Boolean)
				.join(' · ')
		};
	}

	function issueKey(issue: WorkerIssue, index: number): string {
		return issue.job ? `${issue.kind}-${issue.job.id}` : `${issue.kind}-${index}`;
	}
</script>

<Card pad="even" aria-label="Worker" testid="worker-panel" data-state={view.word}>
	<div class="panel">
		{#if view.word === '…'}
			<Notice plain tone="loading" message="Loading…" />
		{:else}
			<div class="head">
				<Status
					pill
					live={view.word === 'Running'}
					tone={view.tone}
					label={view.word}
					testid="worker-state"
				/>
				{#if view.word === 'Running' && view.issues > 0}
					<Status tone="warn" label="Issues: {view.issues}" testid="worker-issues" />
				{/if}
				<span class="facts">
					{#if offline}
						{#if view.queued}<span data-testid="worker-offline">Queued: {view.queued}</span>{/if}
					{:else if !unreachable}
						<span data-testid="worker-counts">Running: {view.active} · Queued: {view.queued}</span>
					{/if}
					{#if gpu}<span data-testid="worker-gpu">{gpu}</span>{/if}
				</span>
			</div>
		{/if}

		{#if info && !unreachable && info.active.length}
			<ul class="active" aria-label="Running">
				{#each info.active as job (job.id)}
					{@const parent = job.parent_id ? batches[job.parent_id] : undefined}
					{@const batch = parent ? batchProgress(parent) : null}
					<li data-testid="active-job">
						<span
							><TextLink
								href="/activity?job={job.id}"
								data-sveltekit-reset="false"
								onclick={(e) => onOpen(job, e)}>{activeLine(job)}</TextLink
							></span
						>
						{#if batch}
							<div class="batch">
								<span>Batch: {batch.name} · {batch.position}</span>
								{#if batch.times}<span>{batch.times}</span>{/if}
							</div>
							<BatchBar children={parent?.children} />
						{:else if job.progress?.total}
							<ProgressBar
								value={(job.progress.current ?? 0) / job.progress.total}
								label="{activeLine(job)}: {job.progress.current ?? 0} of {job.progress.total}"
							/>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if info && !unreachable && info.issues.length}
			<ul class="issues" aria-label="Issues">
				{#each info.issues as issue, index (issueKey(issue, index))}
					{@const line = issueLine(issue)}
					<li data-testid="issue" data-kind={issue.kind}>
						<StatusDot inline quiet tone="warn" label="Issue" />
						<span class="text">{line.text}</span>
						{#if line.action === 'retry_dismiss' && issue.job}
							{@const job = issue.job}
							<span class="buttons">
								<Button
									size="sm"
									aria-label="Retry: Job {job.id}"
									busy={busy[job.id] === 'retry'}
									disabled={busy[job.id] !== undefined}
									onclick={() => onRetry(job)}>Retry</Button
								>
								<Button
									size="sm"
									aria-label="Dismiss: Job {job.id}"
									busy={busy[job.id] === 'dismiss'}
									disabled={busy[job.id] !== undefined}
									onclick={() => onDismiss(job)}>Dismiss</Button
								>
							</span>
						{:else if line.action && line.action !== 'retry_dismiss'}
							<TextLink inline href={ISSUE_LINKS[line.action].href}
								>{ISSUE_LINKS[line.action].label}</TextLink
							>
						{/if}
					</li>
				{/each}
			</ul>
			{#if info.issues_total > info.issues.length}
				<p>Issues shown: {info.issues.length} of {info.issues_total}</p>
			{/if}
		{/if}
		{@render children?.()}
	</div>
</Card>

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		font-size: var(--fs-control);
	}
	.head {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-8) var(--space-12);
	}
	.facts {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4) var(--space-16);
		margin-left: auto;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	p {
		margin: 0;
		color: var(--muted);
	}
	ul {
		list-style: none;
		margin: 0;
		padding: var(--space-12) 0 0;
		border-top: 1px solid var(--line);
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.active li {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}
	.batch {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: var(--space-2) var(--space-16);
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	/* As tall as a row with buttons, so the issues stand in even lines. */
	.issues li {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-4) var(--space-12);
		min-height: var(--control-h-sm);
	}
	.text {
		flex: 1 1 0;
		min-width: min(100%, 14rem);
		overflow-wrap: anywhere;
	}
	.buttons {
		display: flex;
		align-items: center;
		gap: var(--space-8);
	}
	/* What an issue offers goes under its words, not under its dot. */
	@media (max-width: 480px) {
		.issues li {
			display: grid;
			grid-template-columns: auto minmax(0, 1fr);
			justify-items: start;
		}
		.text {
			min-width: 0;
		}
		.issues li > :global(:nth-child(3)) {
			grid-column: 2;
		}
		.facts {
			margin-left: 0;
		}
	}
</style>
