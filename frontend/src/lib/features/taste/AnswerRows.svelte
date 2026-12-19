<script lang="ts">
	import type { FeedbackListItem } from '#lib/api/types.ts';
	import { canUndo, movieLabel } from '#lib/features/review/review.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import type { AnswerFeed } from './answerFeed.svelte.ts';
	import { answerAction, answerChange } from './taste';

	/** The answers in a feed, one row each: the movie, what was done, a badge for each thing it
	 *  changed in the profile, the date, and Undo where it still applies. `full` (the Answers
	 *  popup) adds the answer's number, how many designs were hated, and a link to the run's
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

	function hated(item: FeedbackListItem): string | null {
		const hated = item.context?.['hated'];
		return Array.isArray(hated) && hated.length > 0
			? `${hated.length} hated ${hated.length === 1 ? 'design' : 'designs'}`
			: null;
	}
</script>

{#if feed.note}
	<p class="note" role="status">
		{feed.note.text}
		{#if feed.note.canRestore}
			<a href="/movies/{feed.note.movieId}">Restore from poster history</a>
		{/if}
	</p>
{/if}
{#if feed.undoError}<Notice tone="bad" message="Undo failed: {feed.undoError}" />{/if}

<ol class="rows" data-testid={full ? 'answers-all' : 'recent-feedback'}>
	{#each items as item (item.id)}
		{@const known = feed.exemplars[item.movie_id]}
		<li class:revoked={item.revoked_by} data-testid="answer">
			<div class="main">
				<a class="movie" href="/movies/{item.movie_id}">{movieLabel(item)}</a>
				<span class="what">{answerAction(item)}</span>
				{#if known}
					<span class="changes" data-testid="answer-changes">
						{#each answerChange(item, known) as change (change)}<Badge>{change}</Badge>{/each}
					</span>
				{/if}
				{#if full}
					<span class="meta">
						Answer {item.id}{#if hated(item)}&nbsp;· {hated(item)}{/if}
					</span>
				{/if}
				{#if item.revoked_by}<span class="meta">Undone by answer {item.revoked_by}</span>{/if}
			</div>
			<span class="side">
				<time class="when" datetime={item.created_at} title={formatWhen(item.created_at)}
					>{formatDay(item.created_at)}</time
				>
				{#if full && item.run_id}<a class="run" href="/review/{item.run_id}">Run {item.run_id}</a
					>{/if}
				{#if canUndo(item)}
					<Button
						busy={feed.busy === item.id}
						disabled={feed.busy !== null}
						onclick={() => feed.undo(item, onChanged)}>Undo</Button
					>
				{/if}
			</span>
		</li>
	{/each}
</ol>

<style>
	.note {
		margin: 0 0 12px;
		font-size: 13px;
		color: var(--muted);
	}
	.note a,
	.run {
		color: var(--gold-copy);
	}
	.rows {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		gap: 10px 18px;
		padding: 13px 0;
		border-top: 1px solid var(--line);
		font-size: 13.5px;
	}
	li:first-child {
		border-top: 0;
	}
	.main {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 12px;
		min-width: 0;
		flex: 1 1 auto;
	}
	.movie {
		font-weight: 600;
		color: var(--text);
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
		gap: 6px;
	}
	li.revoked .what,
	li.revoked .changes {
		text-decoration: line-through;
		opacity: 0.7;
	}
	.meta {
		flex-basis: 100%;
		color: var(--faint);
		font-size: 12.5px;
	}
	.side {
		flex: none;
		display: flex;
		align-items: center;
		gap: 14px;
		font-size: 12.5px;
	}
	.when {
		color: var(--faint);
		white-space: nowrap;
	}
	@media (max-width: 560px) {
		li {
			flex-wrap: wrap;
		}
		.side {
			margin-left: auto;
		}
	}
</style>
