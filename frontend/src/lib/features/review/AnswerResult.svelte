<script lang="ts">
	import type { FeedbackResult, Job } from '#lib/api/types.ts';
	import { describeJob, followJob } from '#lib/features/jobs/jobs.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ExemplarChanges from './ExemplarChanges.svelte';
	import { canUndo, folderLine, recordedLine } from './review';

	/** What an answer did, kept on the page until the owner moves on: the event, the
	 *  exemplars, the deploy and the rebuild followed to their end, and Undo and Next. */
	let {
		result,
		status,
		asked,
		movieId,
		undone = null,
		undoBusy = false,
		undoError = null,
		nextBusy = false,
		nextNote = null,
		onUndo,
		onNext
	}: {
		result: FeedbackResult;
		status: number;
		asked: string;
		movieId: number;
		undone?: FeedbackResult | null;
		undoBusy?: boolean;
		undoError?: string | null;
		nextBusy?: boolean;
		nextNote?: string | null;
		onUndo: () => void;
		onNext: () => void;
	} = $props();

	let deployJob = $state<Job | null>(null);
	let rebuildJob = $state<Job | null>(null);
	let undoRebuild = $state<Job | null>(null);

	function follow(id: number | null | undefined, set: (job: Job) => void): () => void {
		return id ? followJob(id, set) : () => {};
	}

	$effect(() => {
		deployJob = null;
		rebuildJob = null;
		const stops = [
			follow(result.jobs.deploy, (job) => (deployJob = job)),
			follow(result.jobs.rebuild, (job) => (rebuildJob = job))
		];
		return () => stops.forEach((stop) => stop());
	});

	$effect(() => {
		undoRebuild = null;
		const stop = follow(undone?.jobs.rebuild, (job) => (undoRebuild = job));
		return stop;
	});

	const lines = $derived(recordedLine(result.event, status, asked));
	const folder = $derived(folderLine(result.event.action, result.jobs.deploy, result.deploy_note));
	/** Whether this answer's poster was written, so an undo has one to restore. */
	const wrote = $derived(result.jobs.deploy ? deployJob?.state === 'succeeded' : false);
</script>

<section class="result" aria-label="What your answer did" data-testid="answer-result">
	{#each lines as line (line)}<p class="lead">{line}</p>{/each}
	{#if !result.jobs.deploy}
		<p data-testid="answer-folder">{folder}</p>
	{/if}
	{#if result.jobs.deploy}
		<p class="job" data-testid="deploy-job">
			Deploy job {result.jobs.deploy}: {deployJob ? describeJob(deployJob) : 'Loading…'}
			<a href="/activity?job={result.jobs.deploy}">View in Activity</a>
		</p>
	{/if}
	{#if result.jobs.rebuild}
		<p class="job" data-testid="rebuild-job">
			Taste rebuild job {result.jobs.rebuild}: {rebuildJob ? describeJob(rebuildJob) : 'Loading…'}
			<a href="/activity?job={result.jobs.rebuild}">View in Activity</a>
		</p>
	{:else}
		<p class="job">Taste rebuild: Not needed</p>
	{/if}
	<ExemplarChanges changes={result.exemplars} />

	{#if undone}
		<div class="undone" data-testid="undo-result">
			<p class="lead">
				Answer {result.event.id} undone. Folder poster unchanged.
				{#if wrote}
					<a href="/movies/{movieId}">Restore from poster history</a>
				{/if}
			</p>
			{#if undone.jobs.rebuild}
				<p class="job">
					Taste rebuild job {undone.jobs.rebuild}: {undoRebuild
						? describeJob(undoRebuild)
						: 'Loading…'}
					<a href="/activity?job={undone.jobs.rebuild}">View in Activity</a>
				</p>
			{/if}
			<ExemplarChanges changes={undone.exemplars} />
		</div>
	{/if}
	{#if undoError}<Notice tone="bad" message="Undo failed: {undoError}" />{/if}
	{#if nextNote}<p class="note" role="status">{nextNote}</p>{/if}

	<div class="buttons">
		{#if !undone && canUndo(result.event)}
			<Button busy={undoBusy} onclick={onUndo}>Undo</Button>
		{/if}
		<Button variant="primary" busy={nextBusy} onclick={onNext}>Next</Button>
	</div>
</section>

<style>
	.result {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px 16px;
		border-radius: var(--radius);
		border: 1px solid var(--gold-deep);
		background: var(--gold-soft);
		font-size: 13px;
	}
	p {
		margin: 0;
	}
	.lead {
		font-weight: 550;
	}
	.job,
	.note {
		color: var(--muted);
	}
	.job a,
	.undone a {
		color: var(--gold-copy);
		margin-left: 4px;
	}
	.undone {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-top: 8px;
		border-top: 1px solid var(--line2);
	}
	.buttons {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin-top: 4px;
	}
</style>
