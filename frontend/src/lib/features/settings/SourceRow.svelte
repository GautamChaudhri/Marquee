<script lang="ts">
	/** One poster and metadata source: a line of the sources card, its columns lined up with
	 *  the other sources' (SourcesCard sets them), and beneath it what went wrong and the form
	 *  while it is open. On a narrow card the columns stack, each under its own label. */
	import type { Snippet } from 'svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Status from '#lib/ui/Status.svelte';
	import { lastCheckLine, type Tone } from './settings.ts';

	let {
		kind,
		name,
		view,
		checkedAt,
		detail = null,
		key,
		used,
		actions,
		form
	}: {
		kind: string;
		name: string;
		view: { label: string; tone: Tone };
		checkedAt: string | null | undefined;
		/** What the last check said when it did not pass. */
		detail?: string | null;
		key: Snippet;
		/** Whether runs ask it: a word, or its switch. */
		used: Snippet;
		actions?: Snippet;
		form?: Snippet;
	} = $props();
</script>

<section class="source" aria-labelledby="conn-{kind}-name" data-testid="connection-{kind}">
	<h3 class="name" id="conn-{kind}-name">{name}</h3>
	<div class="status">
		<Status tone={view.tone} label={view.label} testid="{kind}-status" />
		<Note>{lastCheckLine(checkedAt)}</Note>
	</div>
	<div class="cell">
		<span class="cap">Key</span>
		<div>{@render key()}</div>
	</div>
	<div class="cell">
		<span class="cap" id="conn-{kind}-used">Used in runs</span>
		<div>{@render used()}</div>
	</div>
	{#if actions}<div class="end">{@render actions()}</div>{/if}
	{#if detail}
		<div class="under" data-testid="{kind}-detail">
			<Notice plain tone={view.tone === 'bad' ? 'bad' : 'info'} message={detail} />
		</div>
	{/if}
	{#if form}<div class="under">{@render form()}</div>{/if}
</section>

<style>
	.source {
		grid-column: 1 / -1;
		display: grid;
		grid-template-columns: subgrid;
		align-items: center;
		row-gap: var(--space-6);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	.name {
		margin: 0;
		font-size: var(--fs-control);
		font-weight: 600;
	}
	.status {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-2) var(--space-12);
	}
	.end {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-8);
	}
	.under {
		grid-column: 1 / -1;
	}
	@container sources (max-width: 720px) {
		.source {
			grid-template-columns: minmax(0, 1fr);
			padding: var(--space-12) 0;
		}
		.source:first-of-type {
			padding-top: 0;
			border-top: 0;
		}
		.cell {
			display: grid;
			grid-template-columns: 120px minmax(0, 1fr);
			align-items: center;
		}
		.cap {
			color: var(--muted);
		}
		.end {
			justify-content: flex-start;
		}
	}
	/* With room for the columns, their headings say it once; a screen reader still hears it. */
	@container sources (min-width: 720.01px) {
		.cap {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
	}
</style>
