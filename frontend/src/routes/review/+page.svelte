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

<div class="top">
	<div class="lead">
		<TextProfileButton labelled onApplied={() => void load(true)} />
		<p class="intro">Each answer trains the taste profile.</p>
	</div>
	{#if items && items.length > 0}
		<Button onclick={askRerunAll} data-testid="rerun-all">
			<Icon name="refresh" size={14} />
			Rerun all
		</Button>
	{/if}
</div>

{#if beingRun > 0}
	<div class="away" data-testid="being-run">
		<Notice message={beingRunLine(beingRun)}>
			{#snippet action()}<a href="/activity">View in Activity</a>{/snippet}
		</Notice>
	</div>
{/if}

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={() => load()}>Try again</Button>{/snippet}
	</Notice>
{:else if items === null}
	<Notice tone="loading" message="Loading…" />
{:else if items.length === 0}
	{#if beingRun === 0}<Notice message="No runs awaiting review." />{/if}
{:else}
	<!-- How many runs wait is the side menu's number beside Review, on this screen too. -->
	<div class="bar">
		<div class="views" role="group" aria-label="View">
			{#each QUEUE_VIEWS as option (option.value)}
				<button
					type="button"
					aria-pressed={view === option.value}
					onclick={() => queueView.set(option.value)}
				>
					<Icon name={option.icon} size={14} />
					{option.label}
				</button>
			{/each}
		</div>
	</div>

	{#if view === 'gallery'}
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
		<Notice tone="bad" message="Rerun failed: {rerunError}" />
	{/if}
</ConfirmDialog>

<style>
	/* The page's first row: the text profile runs use and what the list is, and the page's
	   own action at its right. */
	.top {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 14px;
		margin-bottom: 14px;
	}
	.lead {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 14px;
		min-width: 0;
	}
	.top :global(.btn) {
		flex: none;
	}
	.intro {
		margin: 0;
		font-size: 13px;
		color: var(--muted);
		max-width: 70ch;
	}
	.away {
		margin-bottom: 12px;
	}
	.away a {
		font-size: 13px;
		color: var(--gold-copy);
	}
	.away a:hover {
		text-decoration: underline;
	}
	/* The list's own controls: the view switch, at the right under the page's action. */
	.bar {
		display: flex;
		justify-content: flex-end;
		margin-bottom: 12px;
	}

	/* The view switch: two buttons in one outline, the chosen one lit. */
	.views {
		display: inline-flex;
		padding: 2px;
		gap: 2px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel);
	}
	.views button {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: 28px;
		padding: 0 10px;
		border: 0;
		border-radius: 5px;
		background: transparent;
		color: var(--muted);
		font: inherit;
		font-size: 12.5px;
		cursor: pointer;
	}
	.views button:hover {
		color: var(--text);
	}
	.views button[aria-pressed='true'] {
		background: var(--gold-soft);
		color: var(--gold-copy);
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* List: two columns of cards; each card spans two of these rows (QueueCard). */
	.queue {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 12px;
	}
	/* Gallery: one tile per run, showing only its pick. */
	.gallery {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
		gap: 18px 14px;
	}
	@media (max-width: 760px) {
		.queue {
			grid-template-columns: minmax(0, 1fr);
		}
		.gallery {
			grid-template-columns: repeat(auto-fill, minmax(118px, 1fr));
			gap: 14px 10px;
		}
	}
</style>
