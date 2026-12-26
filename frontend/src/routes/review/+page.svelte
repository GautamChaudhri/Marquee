<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { api, call } from '#lib/api/client.ts';
	import type { PendingReview } from '#lib/api/types.ts';
	import JumpStartBanner from '#lib/features/jump-start/JumpStartBanner.svelte';
	import { NO_RUNS_QUEUED } from '#lib/features/library/runMissing.ts';
	import {
		pass,
		PASS_HREF,
		PASS_TEXT,
		passRunHref,
		undone,
		type PreviousAnswer
	} from '#lib/features/review/pass.ts';
	import PreviousNotice from '#lib/features/review/PreviousNotice.svelte';
	import QueueCard from '#lib/features/review/QueueCard.svelte';
	import QueueTile from '#lib/features/review/QueueTile.svelte';
	import TextProfileButton from '#lib/features/text-profiles/TextProfileButton.svelte';
	import { asQueueView, QUEUE_VIEWS, queueView } from '#lib/features/review/queue.ts';
	import {
		PIPELINE_NOTE,
		pipelineLine,
		rerunAllConfirmation
	} from '#lib/features/review/review.ts';
	import { jumpStart } from '#lib/stores/jumpStart.ts';
	import { followReviews, readReviewList } from '#lib/stores/review.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	let items = $state<PendingReview[] | null>(null);
	/** Movies with a run running, and queued: left out of the list until those runs finish. */
	let pipeline = $state({ running: 0, queued: 0 });
	let error = $state<string | null>(null);

	const view = $derived(asQueueView($queueView));
	const coming = $derived(pipelineLine(pipeline));
	let title = $state<HTMLElement>();
	/** One gold button: jump start's offer of ranked runs comes before "Review all". */
	const offering = $derived($jumpStart?.phase === 'ready');

	let gone = false;
	let asked = 0;
	let answered = $state(0);
	/** The newest read sent before jump start could queue runs again: it was reading the library,
	 *  or had a problem. */
	let heldUntil = $state(0);
	let holding = false;
	onDestroy(
		jumpStart.subscribe((jump) => {
			if (holding) heldUntil = asked;
			holding = !!jump?.reading || !!jump?.problem;
		})
	);
	const queue = $derived(
		items && {
			listed: items.length,
			coming: pipeline.running + pipeline.queued,
			held: answered <= heldUntil
		}
	);

	/** Read the list. A quiet read (the list following the runs by itself) leaves the page as
	 *  it is when it fails, and the next one tries again. An answer older than the newest one
	 *  is dropped: it could show a movie the page has just sent to be run again. */
	async function read(quiet: boolean) {
		const seq = ++asked;
		if (!quiet) error = null;
		const result = await readReviewList();
		if (gone || seq < answered) return;
		if (!result.ok && quiet) return;
		answered = seq;
		if (!result.ok) {
			error = result.message;
			return;
		}
		error = null;
		const { running, queued } = result.data;
		items = result.data.items;
		pipeline = { running, queued };
	}

	const list = followReviews(read);

	onMount(() => {
		void list.now();
	});

	onDestroy(() => {
		gone = true;
		list.stop();
	});

	// ── Review all ───────────────────────────────────────────────────────

	/** A "Review all" pass that led here is over. What it did last is said once more, so that
	 *  the last answer of a pass can be undone too. */
	const over = get(pass);
	pass.set(null);
	const previous = over?.previous && over.previous.kind !== 'undone' ? over.previous : null;

	/** Undone: the pass goes on, with that movie open again. */
	async function afterUndo(answer: PreviousAnswer, wrote: boolean, here: boolean) {
		if (!here || !over) return;
		pass.set(undone(over, answer, wrote));
		await goto(passRunHref(answer.runId));
	}

	// ── Rerun all ────────────────────────────────────────────────────────

	let asking = $state(false);
	let rerunBusy = $state(false);
	let rerunError = $state<string | null>(null);
	const confirmation = $derived(rerunAllConfirmation(items?.length ?? 0));

	async function askRerunAll() {
		rerunError = null;
		if (await mayRun()) asking = true;
	}

	/** Queue one batch naming every movie the list shows; each leaves the list until its run
	 *  finishes. */
	async function rerunAll() {
		if (!items || items.length === 0) return;
		rerunBusy = true;
		rerunError = null;
		const result = await call(
			api.POST('/api/runs/batch', {
				body: { movie_ids: items.map((item) => item.movie_id), rerun: true }
			})
		);
		rerunBusy = false;
		if (!result.ok) {
			rerunError = result.message;
			return;
		}
		asking = false;
		if (result.data.queued === 0) toast(NO_RUNS_QUEUED);
		await list.now();
	}
</script>

<svelte:head><title>Review · Marquee</title></svelte:head>

<h1 class="sr-only" tabindex="-1" bind:this={title}>Review</h1>

<JumpStartBanner {queue} onChanged={() => list.now()} onOver={() => title?.focus()} />

<!-- One row: the text profile runs use, how the list is shown, and the page's own action. How
     many runs wait is the side menu's number beside Review, on this screen too. -->
<div class="top">
	<Toolbar testid="review-toolbar">
		<TextProfileButton labelled onApplied={() => void read(true)} />
		{#snippet actions()}
			{#if items && items.length > 0}
				<Segmented
					buttons
					label="View"
					options={QUEUE_VIEWS}
					value={view}
					onchange={(next) => queueView.set(next)}
				/>
				<Button onclick={askRerunAll} data-testid="rerun-all">
					<Icon name="refresh" size={14} />
					Rerun all
				</Button>
			{/if}
			{#if items && items.length > 1}
				<Button
					variant={offering ? 'secondary' : 'primary'}
					href={PASS_HREF}
					data-testid="review-all">{PASS_TEXT.name}</Button
				>
			{/if}
		{/snippet}
	</Toolbar>
</div>

{#if previous}
	<PreviousNotice {previous} runHref="/review/{previous.runId}" onUndone={afterUndo} />
{/if}

{#if coming}
	<div class="coming">
		<Notice message={coming} testid="pipeline">
			{#snippet action()}
				<span>{PIPELINE_NOTE}</span>
				<span class="end"><TextLink href="/activity">View in Activity</TextLink></span>
			{/snippet}
		</Notice>
	</div>
{/if}

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={() => void list.now()} />
{:else if items === null}
	<Notice tone="loading" message="Loading…" />
{:else if items.length === 0}
	{#if !coming}<Notice message="No runs awaiting review" />{/if}
{:else if view === 'gallery'}
	<ul class="gallery" data-testid="review-gallery">
		{#each items as item (item.run_id)}
			<QueueTile {item} />
		{/each}
	</ul>
{:else}
	<ul class="queue" data-testid="review-queue">
		{#each items as item (item.run_id)}
			<QueueCard {item} />
		{/each}
	</ul>
{/if}

<ConfirmDialog
	open={asking}
	title={confirmation.title}
	message={confirmation.message}
	confirmLabel="Rerun all"
	busy={rerunBusy}
	onConfirm={rerunAll}
	onCancel={() => (asking = false)}
>
	{#if rerunError}
		<Notice tone="bad" message="Not queued: {rerunError}" />
	{/if}
</ConfirmDialog>

<style>
	.top {
		margin-bottom: var(--space-16);
	}
	.coming {
		margin-bottom: var(--space-16);
	}
	.end {
		margin-left: auto;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* List: two columns of cards, or one where two would leave their posters too small to
	   judge; each card spans two of these rows (QueueCard). */
	.queue {
		display: grid;
		grid-template-columns: repeat(
			auto-fill,
			minmax(min(100%, max(440px, calc(50% - var(--space-6)))), 1fr)
		);
		gap: var(--space-12);
	}
	/* Gallery: one tile per run, showing only its pick. */
	.gallery {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
		gap: var(--space-20) var(--space-16);
	}
	@media (max-width: 720px) {
		.gallery {
			grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
			gap: var(--space-16) var(--space-12);
		}
	}
</style>
