<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { PendingReview } from '#lib/api/types.ts';
	import { NO_RUNS_QUEUED } from '#lib/features/library/runMissing.ts';
	import QueueCard from '#lib/features/review/QueueCard.svelte';
	import QueueTile from '#lib/features/review/QueueTile.svelte';
	import TextProfileButton from '#lib/features/text-profiles/TextProfileButton.svelte';
	import { asQueueView, QUEUE_VIEWS, queueView } from '#lib/features/review/queue.ts';
	import { beingRunLine, rerunAllConfirmation } from '#lib/features/review/review.ts';
	import { pendingReviews } from '#lib/stores/review.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	/** While movies are being run again, the list is read again this often, so each comes back
	 *  without a reload when its run finishes. */
	const FOLLOW_MS = 4000;

	let items = $state<PendingReview[] | null>(null);
	/** Movies being run again: left out of the list until their runs finish. */
	let beingRun = $state(0);
	let error = $state<string | null>(null);

	const view = $derived(asQueueView($queueView));

	let timer: ReturnType<typeof setTimeout> | undefined;
	let gone = false;

	/** Read the list. A quiet read (while following runs) leaves the page as it is when it
	 *  fails, and the next one tries again. */
	async function load(quiet = false) {
		if (!quiet) error = null;
		const result = await call(api.GET('/api/review'));
		if (gone) return;
		if (result.ok) {
			error = null;
			items = result.data.items;
			beingRun = result.data.being_run;
			pendingReviews.set(result.data.items.length);
		} else if (!quiet) {
			error = result.message;
		}
		follow();
	}

	/** Read the list again soon while any movie is being run again; stop once none is. */
	function follow() {
		clearTimeout(timer);
		timer = undefined;
		if (beingRun === 0) return;
		timer = setTimeout(() => {
			if (document.hidden) follow();
			else void load(true);
		}, FOLLOW_MS);
	}

	onMount(() => {
		void load();
	});

	onDestroy(() => {
		gone = true;
		clearTimeout(timer);
	});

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
		await load();
	}
</script>

<svelte:head><title>Review · Marquee</title></svelte:head>

<h1 class="sr-only">Review</h1>

<!-- One row: the text profile runs use, how the list is shown, and the page's own action. How
     many runs wait is the side menu's number beside Review, on this screen too. -->
<div class="top">
	<Toolbar testid="review-toolbar">
		<TextProfileButton labelled onApplied={() => void load(true)} />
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
		{/snippet}
	</Toolbar>
</div>

{#if beingRun > 0}
	<div class="away" data-testid="being-run">
		<Notice message={beingRunLine(beingRun)}>
			{#snippet action()}<TextLink inline href="/activity">View in Activity</TextLink>{/snippet}
		</Notice>
	</div>
{/if}

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={() => void load()} />
{:else if items === null}
	<Notice tone="loading" message="Loading…" />
{:else if items.length === 0}
	{#if beingRun === 0}<Notice message="No runs awaiting review" />{/if}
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
	.away {
		margin-bottom: var(--space-12);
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
