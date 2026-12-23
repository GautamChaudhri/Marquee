<script lang="ts">
	import type { FeedbackResult, Job } from '#lib/api/types.ts';
	import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import { rebuildLine } from '#lib/features/taste/taste.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import ExemplarChanges from './ExemplarChanges.svelte';
	import { canUndo, folderLine, recordedLine, undoneLine } from './review';

	/** What an answer did, kept on the page until the owner moves on: the event, the
	 *  exemplars, the deploy and the rebuild followed to their end, and Undo and Next run. */
	let {
		result,
		status,
		movieId,
		undone = null,
		undoBusy = false,
		undoError = null,
		nextBusy = false,
		nextNote = null,
		onUndo,
		onNext,
		onDeployEnd
	}: {
		result: FeedbackResult;
		status: number;
		movieId: number;
		undone?: FeedbackResult | null;
		undoBusy?: boolean;
		undoError?: string | null;
		nextBusy?: boolean;
		/** Why "Next run" opened nothing. */
		nextNote?: { tone: 'info' | 'bad'; message: string } | null;
		onUndo: () => void;
		onNext: () => void;
		/** The deploy job ended: the movie's current poster may be another one now. */
		onDeployEnd?: () => void;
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
			follow(result.jobs.deploy, (job) => {
				deployJob = job;
				if (isFinal(job.state)) onDeployEnd?.();
			}),
			follow(result.jobs.rebuild, (job) => (rebuildJob = job))
		];
		return () => stops.forEach((stop) => stop());
	});

	$effect(() => {
		undoRebuild = null;
		const stop = follow(undone?.jobs.rebuild, (job) => (undoRebuild = job));
		return stop;
	});

	const lines = $derived(recordedLine(result.event, status));
	const folder = $derived(folderLine(result.event.action, result.jobs.deploy, result.deploy_note));
	/** An unranked run's answers never change the profile, so nothing is said about it. */
	const teaches = $derived(result.event.action !== 'select' && result.event.action !== 'dismiss');
	/** Whether this answer's poster was written, so an undo has one to restore. */
	const wrote = $derived(result.jobs.deploy ? deployJob?.state === 'succeeded' : false);
</script>

{#snippet followed(line: string, id: number)}
	{line}
	<TextLink inline href="/activity?job={id}">View in Activity</TextLink>
{/snippet}

<section class="result" aria-label="Answer result" data-testid="answer-result">
	{#each lines as line (line)}<p class="lead">{line}</p>{/each}
	{#if result.jobs.deploy}
		<p class="job" data-testid="deploy-job">
			{@render followed(
				`Deploy job ${result.jobs.deploy}: ${deployJob ? describeJob(deployJob) : 'Loading…'}`,
				result.jobs.deploy
			)}
		</p>
	{:else}
		<p data-testid="answer-folder">{folder}</p>
	{/if}
	{#if result.jobs.rebuild}
		<p class="job" data-testid="rebuild-job">
			{@render followed(rebuildLine(result.jobs.rebuild, rebuildJob), result.jobs.rebuild)}
		</p>
	{/if}
	{#if teaches}<ExemplarChanges changes={result.exemplars} />{/if}

	{#if undone}
		<div class="undone" data-testid="undo-result">
			<p class="lead">
				{undoneLine(result.event.id)}
				{#if wrote}
					<TextLink inline href="/movies/{movieId}">View poster history</TextLink>
				{/if}
			</p>
			{#if undone.jobs.rebuild}
				<p class="job">
					{@render followed(rebuildLine(undone.jobs.rebuild, undoRebuild), undone.jobs.rebuild)}
				</p>
			{/if}
			{#if teaches}<ExemplarChanges changes={undone.exemplars} />{/if}
		</div>
	{/if}
	{#if undoError}<Notice tone="bad" message="Not undone: {undoError}" />{/if}
	{#if nextNote}<Notice tone={nextNote.tone} message={nextNote.message} testid="next-note" />{/if}

	<div class="buttons">
		{#if !undone && canUndo(result.event)}
			<Button busy={undoBusy} onclick={onUndo}>Undo</Button>
		{/if}
		<Button variant="primary" busy={nextBusy} onclick={onNext}>Next run</Button>
	</div>
</section>

<style>
	/* In gold, so what the answer did is seen right after it was sent. */
	.result {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		padding: var(--space-16);
		border: 1px solid var(--gold-deep);
		border-radius: var(--radius);
		background: var(--gold-soft);
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
		overflow-wrap: anywhere;
	}
	.lead {
		font-weight: 600;
	}
	.job {
		color: var(--muted-strong);
	}
	.undone {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		padding-top: var(--space-8);
		border-top: 1px solid var(--line2);
	}
	.buttons {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8);
		margin-top: var(--space-4);
	}
</style>
