<script lang="ts">
	import type { Job } from '#lib/api/types.ts';
	import { formatClock, formatSeconds, formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Table from '#lib/ui/Table.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import {
		type BatchChildren,
		batchName,
		batchResult,
		batchSize,
		dayHeader,
		type DetailAction,
		jobSeconds,
		resultLine,
		slowMark
	} from './activity';
	import BatchBar from './BatchBar.svelte';
	import { kindIcon, kindLabel, subjectLabel } from './jobs';
	import StateBadge from './StateBadge.svelte';

	/** The jobs under their day, newest first. A batch is one row whose chevron opens its
	 *  movies beneath it; a search lists every match flat, each naming its batch. Where the
	 *  table is narrow (a phone, or beside an open job) a row is a block instead: its number,
	 *  state, and action on the first line. */
	let {
		groups,
		open,
		children,
		parents,
		typical,
		selected,
		now,
		busy,
		hrefFor,
		onOpen,
		onToggle,
		onMore,
		onDismiss
	}: {
		groups: { day: string; jobs: Job[] }[];
		open: ReadonlySet<number>;
		children: Record<number, BatchChildren>;
		/** The batch of a job listed on its own (a search), by id. */
		parents: Record<number, Job>;
		typical: Record<string, number>;
		selected: number | null;
		now: number;
		/** What is being asked of a job now, by its id. */
		busy: Readonly<Record<number, DetailAction>>;
		hrefFor: (job: Job) => string;
		/** A job's link was followed. */
		onOpen: (job: Job, e: MouseEvent) => void;
		onToggle: (job: Job) => void;
		onMore: (job: Job) => void;
		onDismiss: (job: Job) => void;
	} = $props();

	let noPoster = $state<Record<number, boolean>>({});

	function duration(job: Job): string {
		const seconds = jobSeconds(job, now);
		return seconds === null ? '' : formatSeconds(seconds);
	}

	function result(job: Job) {
		return job.job_class === 'batch' ? batchResult(job) : resultLine(job);
	}
</script>

{#snippet poster(job: Job)}
	{#if job.subject}
		{#if noPoster[job.subject.movie_id]}
			<span class="thumb empty" aria-hidden="true"></span>
		{:else}
			<img
				class="thumb"
				src="/api/movies/{job.subject.movie_id}/poster?width=160"
				alt=""
				loading="lazy"
				width="22"
				height="33"
				onerror={() => {
					if (job.subject) noPoster[job.subject.movie_id] = true;
				}}
			/>
		{/if}
	{/if}
{/snippet}

{#snippet row(job: Job, child: boolean)}
	{@const line = result(job)}
	{@const mark = slowMark(job, typical, now)}
	{@const isBatch = job.job_class === 'batch'}
	{@const opened = open.has(job.id)}
	<tr
		class="job"
		class:child
		aria-selected={selected === job.id ? 'true' : undefined}
		data-testid={child ? 'child-row' : 'job-row'}
		data-job={job.id}
	>
		<td class="chev">
			{#if isBatch}
				<Button
					icon={opened ? 'chevron-down' : 'chevron'}
					look="bare"
					size="sm"
					aria-expanded={opened}
					aria-label="{opened ? 'Hide' : 'Show'} movies: Job {job.id}"
					onclick={() => onToggle(job)}
					data-testid="batch-toggle"
				/>
			{/if}
		</td>
		<td class="id">
			<!-- The page stays where it is; the job opens beside the list. -->
			<TextLink
				href={hrefFor(job)}
				aria-label="Job {job.id}"
				data-sveltekit-reset="false"
				onclick={(e) => onOpen(job, e)}>{job.id}</TextLink
			>
		</td>
		<td class="what">
			{#if isBatch}
				<span class="stack">
					<span class="name">
						<Icon name="layers" size={14} />
						<span>{batchName(job)} · {batchSize(job)}</span>
					</span>
					<BatchBar children={job.children} thin />
				</span>
			{:else}
				<span class="name">
					{#if !child}<Icon name={kindIcon(job.kind)} size={14} />{/if}
					{#if !child || !job.subject}<span>{kindLabel(job.kind)}</span>{/if}
					{#if job.subject}
						{@render poster(job)}
						<TextLink href="/movies/{job.subject.movie_id}">{subjectLabel(job.subject)}</TextLink>
					{/if}
				</span>
				{#if !child && job.parent_id}
					{@const parent = parents[job.parent_id]}
					<span class="in-batch" data-testid="in-batch"
						>Batch: {parent ? `${batchName(parent)} · ` : ''}Job {job.parent_id}</span
					>
				{/if}
			{/if}
		</td>
		<td class="state"><StateBadge state={job.state} /></td>
		<td class="result" class:bad={line.tone === 'bad'}>{line.text}</td>
		<td
			class="when"
			class:unstarted={!job.started_at}
			title={formatWhen(job.started_at ?? job.created_at)}>{formatClock(job.started_at)}</td
		>
		<td class="took">
			{duration(job)}
			{#if mark}
				<span class="slow" title={mark} data-testid="slow-mark"
					><Icon name="clock" size={12} /><span class="sr-only">{mark}</span></span
				>
			{/if}
		</td>
		<td class="act">
			{#if job.counts_as_issue}
				<Button
					size="sm"
					aria-label="Dismiss: Job {job.id}"
					busy={busy[job.id] === 'dismiss'}
					disabled={busy[job.id] !== undefined}
					onclick={() => onDismiss(job)}>Dismiss</Button
				>
			{/if}
		</td>
	</tr>
{/snippet}

<div class="jobs">
	<Table label="Jobs" dense grouped testid="jobs">
		{#snippet head()}
			<th class="chev"><span class="sr-only">Expand</span></th>
			<th aria-sort="descending">Job</th>
			<th>Description</th>
			<th>State</th>
			<th>Result</th>
			<th>Started</th>
			<th>Run time</th>
			<td class="act"></td>
		{/snippet}
		{#each groups as group (group.day)}
			<tbody data-testid="day">
				<tr class="day">
					<th colspan="8" scope="rowgroup">{dayHeader(group.day, new Date(now))}</th>
				</tr>
				{#each group.jobs as job (job.id)}
					{@render row(job, false)}
					{#if job.job_class === 'batch' && open.has(job.id)}
						{@const kids = children[job.id]}
						{#if kids}
							{#each kids.items as kid (kid.id)}
								{@render row(kid, true)}
							{/each}
							{#if kids.error}
								<tr class="child note"
									><td colspan="8"
										><Notice plain tone="bad" message="Failed to load: {kids.error}" /></td
									></tr
								>
							{:else if kids.items.length < kids.total}
								<tr class="child note"
									><td colspan="8"
										><Button
											size="sm"
											busy={kids.loading && kids.items.length > 0}
											onclick={() => onMore(job)}
											>Load more · Shown: {kids.items.length} of {kids.total}</Button
										></td
									></tr
								>
							{:else if kids.loading && kids.items.length === 0}
								<tr class="child note"
									><td colspan="8"><Notice plain tone="loading" message="Loading…" /></td></tr
								>
							{/if}
						{/if}
					{/if}
				{/each}
			</tbody>
		{/each}
	</Table>
</div>

<style>
	.jobs {
		position: relative;
		container: jobs / inline-size;
	}
	/* One height for every row: a job's, a batch's with its bar, and one with a poster. */
	.job > td {
		height: 46px;
	}
	.day > th {
		padding-top: var(--space-16);
		font-size: var(--fs-note);
	}
	.child:not([aria-selected]) > td {
		background: var(--ink2);
	}
	.chev {
		width: var(--control-h-sm);
	}
	.what {
		width: 34%;
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}
	.name {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		min-width: 0;
	}
	.name > :global(svg) {
		flex: none;
		color: var(--muted);
	}
	.child .name {
		padding-left: var(--space-4);
	}
	.thumb {
		width: 22px;
		height: 33px;
		flex: none;
		border-radius: var(--radius-xs);
		object-fit: cover;
		background: var(--panel2);
	}
	.empty {
		border: 1px solid var(--line2);
	}
	.in-batch {
		display: block;
		margin-top: 3px;
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.result {
		color: var(--muted);
		overflow-wrap: anywhere;
	}
	.bad {
		color: var(--bad);
	}
	/* The red alone falls short of 4.5:1 on the soft gold of the light theme. */
	[aria-selected] > .bad {
		color: color-mix(in srgb, var(--bad) 75%, var(--text));
	}
	.when,
	.took {
		color: var(--muted);
		white-space: nowrap;
	}
	.slow {
		display: inline-grid;
		place-items: center;
		margin-left: var(--space-4);
		vertical-align: -1px;
		color: var(--warn-copy);
	}
	/* The action stands at the end of the row, in one column; without one it takes no room. */
	.act {
		width: 1px;
		white-space: nowrap;
	}
	/* Beside an open job, or on a small screen, a row is two lines: what it is, then what came
	   of it. The number, the state, and the action stand at the same place in every row. */
	@container jobs (max-width: 860px) {
		/* Out of sight only: a screen reader still hears the columns and the order. */
		.jobs :global(thead) {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
		.jobs :global(:is(table, tbody)),
		.day,
		.day > th,
		.note,
		.note > td {
			display: block;
		}
		.job {
			display: grid;
			grid-template-columns: 3.4em 92px minmax(0, 1fr) auto;
			grid-template-areas:
				'id state what end'
				'id state result times';
			align-items: center;
			gap: var(--space-2) var(--space-12);
			padding: var(--space-8);
			border-bottom: 1px solid var(--line);
		}
		.jobs .job > td {
			width: auto;
			height: auto;
			padding: 0;
			border: 0;
			background: none;
		}
		.id {
			grid-area: id;
		}
		.state {
			grid-area: state;
		}
		.what {
			grid-area: what;
		}
		.result {
			grid-area: result;
		}
		.chev,
		.act {
			grid-area: end;
			justify-self: end;
		}
		/* A batch that failed has both. */
		.chev:not(:empty) ~ .act {
			margin-right: calc(var(--control-h-sm) + var(--space-8));
		}
		.when,
		.took {
			grid-area: times;
			justify-self: end;
			font-size: var(--fs-note);
		}
		.when {
			margin-right: 7.5em;
		}
		/* With no heading over it, a dash says nothing. */
		.jobs .job > .unstarted {
			display: none;
		}
		.child {
			background: var(--ink2);
		}
		.job[aria-selected] {
			background: var(--switched-bg);
		}
	}
	@container jobs (max-width: 560px) {
		.job {
			grid-template-columns: auto auto minmax(0, 1fr) auto;
			grid-template-areas:
				'id state . end'
				'what what what what'
				'result result result result'
				'times times times times';
			row-gap: 0;
		}
		.jobs .job > :is(.what, .result, .when, .took):not(:empty) {
			margin-top: var(--space-6);
		}
		.job > .when {
			justify-self: start;
			margin-right: 0;
		}
	}
</style>
