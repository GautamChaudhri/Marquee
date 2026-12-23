<script lang="ts">
	import type { FeedbackEvent } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import { canUndo, eventLine } from './review';

	/** A run's previous answers, newest first, each with Undo unless it was undone or is
	 *  itself an undo. */
	let {
		events,
		busyId = null,
		onUndo
	}: {
		events: FeedbackEvent[];
		busyId?: number | null;
		onUndo: (event: FeedbackEvent) => void;
	} = $props();

	const newestFirst = $derived([...events].sort((a, b) => b.id - a.id));
</script>

<ol class="events" data-testid="run-events">
	{#each newestFirst as event (event.id)}
		<li class:revoked={event.revoked_by}>
			<div class="words">
				<span class="what">{eventLine(event)}</span>
				<span class="when">Answer {event.id} · {formatWhen(event.created_at)}</span>
				{#if event.revoked_by}<span class="when">Undone by answer {event.revoked_by}</span>{/if}
			</div>
			{#if canUndo(event)}
				<Button
					size="sm"
					busy={busyId === event.id}
					disabled={busyId !== null}
					onclick={() => onUndo(event)}>Undo</Button
				>
			{/if}
		</li>
	{/each}
</ol>

<style>
	.events {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* Undo keeps the row's end however many lines the words take. */
	li {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-12);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		font-size: var(--fs-control);
	}
	li + li {
		border-top: 1px solid var(--line);
	}
	.words {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-2) var(--space-12);
		min-width: 0;
	}
	.what {
		overflow-wrap: anywhere;
	}
	li.revoked .what {
		text-decoration: line-through;
		color: var(--muted);
	}
	.when {
		color: var(--muted);
		font-size: var(--fs-note);
	}
</style>
