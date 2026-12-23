<script lang="ts">
	import { tick } from 'svelte';
	import type { FeedbackListItem } from '#lib/api/types.ts';
	import { canUndo, movieLabel } from '#lib/features/review/review.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import type { AnswerFeed } from './answerFeed.svelte.ts';
	import { answerAction, answerChange } from './taste';

	/** The answers in a feed, one row each: the movie, what was done, a badge for each thing it
	 *  changed in the profile, the date, and Undo where it still applies. `full` (the Answers
	 *  popup) adds the answer's number, how many designs were disliked, and a link to the run's
	 *  review page. */
	let {
		feed,
		items,
		full = false,
		onChanged
	}: {
		feed: AnswerFeed;
		items: FeedbackListItem[];
		full?: boolean;
		onChanged: () => void;
	} = $props();

	let note = $state<HTMLElement>();

	/** "Answer 12 · Disliked: 2". */
	function meta(item: FeedbackListItem): string {
		const hated = item.context?.['hated'];
		const n = Array.isArray(hated) ? hated.length : 0;
		return `Answer ${item.id}${n > 0 ? ` · Disliked: ${n}` : ''}`;
	}

	async function undo(item: FeedbackListItem, button: HTMLElement) {
		await feed.undo(item, onChanged);
		await tick();
		if (document.activeElement !== document.body) return;
		// The focus went with the button: to the line that says it is undone, or, when it
		// is not, back to the button.
		if (feed.undoError) button.focus();
		else note?.focus();
	}
</script>

{#if feed.note}
	<p class="note" role="status" tabindex="-1" bind:this={note} data-testid="undo-note">
		{feed.note.text}
		{#if feed.note.canRestore}
			<TextLink inline href="/movies/{feed.note.movieId}">View poster history</TextLink>
		{/if}
	</p>
{/if}
{#if feed.undoError}<Notice tone="bad" message="Not undone: {feed.undoError}" />{/if}

<ol class="rows" class:full data-testid={full ? 'answers-all' : 'recent-feedback'}>
	{#each items as item (item.id)}
		{@const known = feed.exemplars[item.movie_id]}
		<li class:revoked={item.revoked_by} data-testid="answer">
			<div class="main">
				<a class="movie" href="/movies/{item.movie_id}">{movieLabel(item)}</a>
				<span class="what">{answerAction(item)}</span>
				{#if known}
					{@const changes = answerChange(item, known)}
					{#if changes.length > 0}
						<span class="changes" data-testid="answer-changes">
							{#each changes as change (change)}<Badge>{change}</Badge>{/each}
						</span>
					{/if}
				{/if}
				{#if full}<span class="meta">{meta(item)}</span>{/if}
				{#if item.revoked_by}<span class="meta">Undone by answer {item.revoked_by}</span>{/if}
			</div>
			<time class="when" datetime={item.created_at} title={formatWhen(item.created_at)}
				>{formatDay(item.created_at)}</time
			>
			{#if full}
				<span class="run">
					{#if item.run_id}<TextLink href="/review/{item.run_id}">Run {item.run_id}</TextLink>{/if}
				</span>
			{/if}
			<span class="act">
				{#if canUndo(item)}
					<Button
						size="sm"
						busy={feed.busy === item.id}
						disabled={feed.busy !== null}
						onclick={(e) => undo(item, e.currentTarget)}>Undo</Button
					>
				{/if}
			</span>
		</li>
	{/each}
</ol>

<style>
	.note {
		margin: 0 0 var(--space-12);
		border-radius: var(--radius-xs);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	/* One set of columns for every row, so the dates, the runs, and the buttons line up
	   whether or not a row has them all. */
	.rows {
		list-style: none;
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto auto;
		column-gap: var(--space-16);
		margin: 0;
		padding: 0;
	}
	.rows.full {
		grid-template-columns: minmax(0, 1fr) auto auto auto;
	}
	li {
		grid-column: 1 / -1;
		display: grid;
		grid-template-columns: subgrid;
		align-items: center;
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	li:first-child {
		border-top: 0;
	}
	.main {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-4) var(--space-12);
		min-width: 0;
	}
	.movie {
		color: var(--text);
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.movie:hover {
		text-decoration: underline;
	}
	.what {
		color: var(--muted);
		overflow-wrap: anywhere;
	}
	.changes {
		display: inline-flex;
		flex-wrap: wrap;
		gap: var(--space-6);
	}
	li.revoked .what,
	li.revoked .changes {
		color: var(--faint);
		text-decoration: line-through;
	}
	.meta {
		flex-basis: 100%;
		color: var(--faint);
		font-size: var(--fs-note);
	}
	.when,
	.run {
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.when {
		color: var(--faint);
	}
	.act {
		grid-column: -2 / -1;
		display: flex;
		justify-content: flex-end;
	}
	@media (max-width: 480px) {
		li {
			row-gap: var(--space-8);
		}
		.main {
			grid-column: 1 / -1;
		}
	}
</style>
