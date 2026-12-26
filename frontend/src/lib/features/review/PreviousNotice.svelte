<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { Job } from '#lib/api/types.ts';
	import { followJob } from '#lib/features/jobs/jobs.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import { refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { PASS_TEXT, previousLine, type Previous, type PreviousAnswer } from './pass.ts';
	import { undoneLine } from './review.ts';

	/** What a "Review all" pass did to the previous movie, over the next one: what was recorded,
	 *  its deploy followed to its end, and "Undo". The Review list shows it too, when a pass
	 *  ends there. */
	let {
		previous,
		runHref = null,
		onUndone
	}: {
		previous: Previous;
		/** Where "Open run" leads when the poster was not written; null on that run's own page. */
		runHref?: string | null;
		/** The answer was undone. `wrote`: its poster is in the folder. `here`: the page it was
		 *  asked on is still open. */
		onUndone: (answer: PreviousAnswer, wrote: boolean, here: boolean) => void;
	} = $props();

	let job = $state<Job | null>(null);
	let undoing = $state<number | null>(null);

	const answer = $derived(previous.kind === 'answer' ? previous : null);
	const deployJob = $derived(answer?.deployJob ?? null);
	const said = $derived(previous.kind === 'undone' ? null : previousLine(previous, job));

	$effect(() => {
		job = null;
		if (deployJob === null) return;
		return followJob(deployJob, (now) => (job = now));
	});

	async function undo(of: PreviousAnswer) {
		const here = stillHere();
		undoing = of.eventId;
		const result = await call(
			api.POST('/api/feedback/{event_id}/revoke', { params: { path: { event_id: of.eventId } } })
		);
		if (undoing === of.eventId) undoing = null;
		if (!result.ok) {
			toast(`Not undone: ${result.message}`, 'bad');
			return;
		}
		void refreshPendingReviews();
		void refreshJumpStart();
		onUndone(of, said?.wrote ?? false, here());
	}
</script>

<div class="previous">
	{#if previous.kind === 'undone'}
		<Notice message={undoneLine(previous.eventId)} testid="previous">
			{#snippet action()}
				{#if previous.kind === 'undone' && previous.wrote}
					<TextLink inline href="/movies/{previous.movieId}">View poster history</TextLink>
				{/if}
			{/snippet}
		</Notice>
	{:else if said}
		<Notice tone={said.bad ? 'bad' : 'info'} message={said.message} testid="previous">
			{#snippet action()}
				{#if said.bad && runHref}
					<TextLink inline href={runHref}>{PASS_TEXT.openRun}</TextLink>
				{/if}
				{#if answer}
					<Button size="sm" busy={undoing === answer.eventId} onclick={() => undo(answer)}
						>Undo</Button
					>
				{/if}
			{/snippet}
		</Notice>
	{/if}
</div>

<style>
	.previous {
		margin-bottom: var(--space-16);
	}
</style>
