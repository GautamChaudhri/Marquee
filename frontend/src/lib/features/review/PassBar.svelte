<script lang="ts">
	import type { PendingReview } from '#lib/api/types.ts';
	import { thumbnailUrl } from '#lib/features/library/poster.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import { PASS_TEXT, placeLine, type Place } from './pass.ts';
	import { movieLabel } from './review.ts';

	/** The bar over every page of a "Review all" pass: the way back to the list, where the open
	 *  movie stands, and at the right the movie that comes next with "Skip". The page that waits
	 *  for runs has no movie open, so it gives none of the last three. */
	let {
		at = null,
		said = '',
		next = null,
		busy = false,
		disabled = false,
		onSkip
	}: {
		/** Null until the list is read. */
		at?: Place | null;
		/** Read out as it changes: which movie has opened. The bar stays as the page goes from
		 *  one run to the next, and the page's title is read before its movie is known. */
		said?: string;
		next?: PendingReview | null;
		/** The next page is on its way. */
		busy?: boolean;
		/** An answer is being sent: it opens the next movie itself. */
		disabled?: boolean;
		onSkip?: () => void;
	} = $props();

	const picture = $derived(
		next
			? next.poster
				? thumbnailUrl(next.poster, 160)
				: (next.pick_image_url ?? next.design_image_urls?.[0] ?? null)
			: null
	);
</script>

<div class="pass" role="group" aria-label={PASS_TEXT.name} data-testid="pass-bar">
	<a class="back" href="/review"><Icon name="chevron-left" size={14} />{PASS_TEXT.back}</a>
	<p class="where" data-testid="pass-place">
		{PASS_TEXT.name}{#if at}<span>{` · ${placeLine(at)}`}</span>{/if}
	</p>
	<p class="sr-only" role="status" data-testid="pass-said">{said}</p>
	{#if onSkip}
		<div class="ahead">
			{#if next}
				<div class="next" data-testid="pass-next">
					{#if picture}<img src={picture} alt="" />{:else}<span class="blank"></span>{/if}
					<p class="words">
						<span class="label">{PASS_TEXT.next}</span>
						<span class="title">{movieLabel({ title: next.title, year: next.year })}</span>
					</p>
				</div>
			{/if}
			<Button title={PASS_TEXT.skipNote} {busy} {disabled} onclick={onSkip} data-testid="pass-skip">
				{PASS_TEXT.skip}
				{#if !busy}<Icon name="arrow-right" size={14} />{/if}
			</Button>
		</div>
	{/if}
</div>

<style>
	.pass {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-16);
		margin-bottom: var(--space-16);
		padding-bottom: var(--space-12);
		border-bottom: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
	}
	/* As a page header's own way back. */
	.back {
		display: inline-flex;
		align-items: center;
		gap: var(--space-4);
		color: var(--muted);
	}
	.back:hover {
		color: var(--text);
	}
	.where {
		font-weight: 600;
	}
	.where span {
		color: var(--muted);
		font-weight: 400;
	}
	.ahead {
		display: flex;
		align-items: center;
		gap: var(--space-12);
		min-width: 0;
		margin-left: auto;
	}
	.next {
		display: flex;
		align-items: center;
		gap: var(--space-12);
		min-width: 0;
	}
	/* Grey, so the poster to judge is the only one in color above the fold. */
	img,
	.blank {
		flex: none;
		width: 30px;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius-xs);
		background: var(--panel2);
		object-fit: cover;
		filter: grayscale(1);
		opacity: 0.7;
	}
	.words {
		display: grid;
		min-width: 0;
		line-height: 1.3;
	}
	.label {
		color: var(--faint);
		font-size: var(--fs-label);
	}
	.title {
		overflow: hidden;
		color: var(--muted);
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	/* The next movie takes a line of its own, with "Skip" at its end. */
	@media (max-width: 720px) {
		.ahead {
			flex: 1 0 100%;
			justify-content: flex-end;
		}
		.next {
			flex: 1;
		}
	}
</style>
