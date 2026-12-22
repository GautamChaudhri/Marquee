<script lang="ts">
	import type { Job, WorkerInfo, WorkerIssue } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import {
		activeLine,
		batchName,
		formatSeconds,
		gpuLine,
		issueLine,
		remainingSeconds,
		workerView
	} from './activity';
	import BatchBar from './BatchBar.svelte';

	/** The worker's state as a pill in its colour, what runs now (with its batch's progress),
	 *  and each open issue with its button. */
	let {
		info,
		unreachable,
		batches,
		typical = {},
		now,
		busy,
		onRetry,
		onDismiss
	}: {
		info: WorkerInfo | null;
		unreachable: boolean;
		/** The batch of each running job that has one, by id. */
		batches: Record<number, Job>;
		/** Each kind's typical seconds, from the summary. */
		typical?: Record<string, number>;
		now: number;
		/** The job a button is working on, if any. */
		busy: number | null;
		onRetry: (job: Job) => void;
		onDismiss: (job: Job) => void;
	} = $props();

	const view = $derived(workerView(info, unreachable));
	const gpu = $derived(view.word === 'Offline' ? null : gpuLine(info));
	const offline = $derived(view.word === 'Offline');

	const ISSUE_LINKS = {
		general: { href: '/settings?tab=general', label: 'Open general' },
		connections: { href: '/settings?tab=connections', label: 'Open connections' },
		health: { href: '/settings?tab=system', label: 'Open health check' },
		backups: { href: '/settings?tab=backups', label: 'Open backups' }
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
				remaining === null ? '' : `Remaining: about ${formatSeconds(remaining)}`
			]
				.filter(Boolean)
				.join(' · ')
		};
	}

	function issueKey(issue: WorkerIssue, index: number): string {
		return issue.job ? `${issue.kind}-${issue.job.id}` : `${issue.kind}-${index}`;
	}
</script>

<section class="panel" aria-label="Worker" data-testid="worker-panel" data-state={view.word}>
	{#if view.word === '…'}
		<Notice tone="loading" message="Reading the worker’s state…" />
	{:else}
		<div class="head">
			<span class="pill {view.tone}" data-testid="worker-state">
				<span class="dot" class:pulse={view.word === 'Running'} aria-hidden="true"></span>
				{view.word}
			</span>
			{#if view.word === 'Running' && view.issues > 0}
				<span class="issue-count" data-testid="worker-issues">Issues: {view.issues}</span>
			{/if}
			<span class="facts">
				{#if info && !unreachable && !offline}
					<span>Active: {view.active} · Queued: {view.queued}</span>
				{/if}
				{#if gpu && !unreachable}<span data-testid="worker-gpu">{gpu}</span>{/if}
			</span>
		</div>
	{/if}

	{#if offline}
		<p class="line offline" data-testid="worker-offline">
			<span>No worker is connected.</span>
			{#if view.queued}<span class="muted">Queued: {view.queued}</span>{/if}
		</p>
	{/if}

	{#if info && !unreachable && info.active.length}
		<ul class="active" aria-label="Running">
			{#each info.active as job (job.id)}
				{@const parent = job.parent_id ? batches[job.parent_id] : undefined}
				{@const batch = parent ? batchProgress(parent) : null}
				<li data-testid="active-job">
					<a class="what" href="/activity?job={job.id}">{activeLine(job)}</a>
					{#if batch}
						<div class="batch">
							<span>Batch: {batch.name} · {batch.position}</span>
							{#if batch.times}<span class="muted">{batch.times}</span>{/if}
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
					<span class="mark" aria-hidden="true"></span>
					<span class="text">{line.text}</span>
					<span class="buttons">
						{#if line.action === 'retry_dismiss' && issue.job}
							{@const job = issue.job}
							<Button busy={busy === job.id} disabled={busy !== null} onclick={() => onRetry(job)}
								>Retry</Button
							>
							<Button disabled={busy !== null} onclick={() => onDismiss(job)}>Dismiss</Button>
						{:else if line.action && line.action !== 'retry_dismiss'}
							<a class="link" href={ISSUE_LINKS[line.action].href}
								>{ISSUE_LINKS[line.action].label}</a
							>
						{/if}
					</span>
				</li>
			{/each}
		</ul>
		{#if info.issues_total > info.issues.length}
			<p class="line muted">Issues shown: {info.issues.length} of {info.issues_total}</p>
		{/if}
	{/if}
</section>

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 14px 16px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		font-size: 13px;
	}
	.head {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}
	.pill {
		--tone: var(--faint);
		display: inline-flex;
		align-items: center;
		gap: 8px;
		padding: 5px 12px 5px 10px;
		border-radius: var(--radius-pill);
		border: 1px solid color-mix(in srgb, var(--tone) 45%, transparent);
		background: color-mix(in srgb, var(--tone) 12%, var(--panel));
		color: var(--tone);
		font-size: 14px;
		font-weight: 600;
	}
	.pill.good {
		--tone: var(--good);
	}
	.pill.info {
		--tone: var(--info);
	}
	.pill.warn {
		--tone: var(--warn-copy);
	}
	.pill.bad {
		--tone: var(--bad);
	}
	.dot {
		width: 9px;
		height: 9px;
		border-radius: 50%;
		background: currentColor;
	}
	@media (prefers-reduced-motion: no-preference) {
		.dot.pulse {
			animation: pulse 2.4s ease-in-out infinite;
		}
	}
	@keyframes pulse {
		0%,
		100% {
			box-shadow: 0 0 0 0 color-mix(in srgb, currentColor 45%, transparent);
		}
		50% {
			box-shadow: 0 0 0 5px color-mix(in srgb, currentColor 0%, transparent);
		}
	}
	.issue-count {
		color: var(--warn-copy);
		font-weight: 550;
	}
	.facts {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 16px;
		margin-left: auto;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.line {
		margin: 0;
	}
	.offline {
		display: flex;
		flex-wrap: wrap;
		gap: 2px 8px;
	}
	.muted {
		color: var(--muted);
	}
	.active,
	.issues {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.active li {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.what {
		color: var(--text);
		font-weight: 550;
	}
	.batch {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 2px 16px;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.issues {
		padding-top: 10px;
		border-top: 1px solid var(--line);
		gap: 8px;
	}
	.issues li {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 6px 10px;
	}
	.mark {
		width: 7px;
		height: 7px;
		flex: none;
		border-radius: 50%;
		background: var(--warn);
	}
	.text {
		flex: 1 1 260px;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.buttons {
		display: flex;
		gap: 8px;
		align-items: center;
	}
	.buttons:empty {
		display: none;
	}
	.link {
		color: var(--gold-copy);
		font-size: 12.5px;
	}
</style>
