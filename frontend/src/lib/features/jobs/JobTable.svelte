<script lang="ts">
	import type { Job } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import {
		type BatchChildren,
		batchName,
		batchResult,
		batchSize,
		dayHeader,
		formatSeconds,
		jobSeconds,
		resultLine,
		slowMark
	} from './activity';
	import BatchBar from './BatchBar.svelte';
	import { kindIcon, kindLabel, subjectLabel } from './jobs';
	import StateBadge from './StateBadge.svelte';

	/** The jobs under their day, newest first. A batch is one row whose chevron opens its
	 *  movies beneath it; a search lists every match flat, each naming its batch. */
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
		busy: number | null;
		hrefFor: (job: Job) => string;
		onToggle: (job: Job) => void;
		onMore: (job: Job) => void;
		onDismiss: (job: Job) => void;
	} = $props();

	let noPoster = $state<Record<number, boolean>>({});

	function started(job: Job): string {
		if (!job.started_at) return job.state === 'queued' ? 'Queued' : '—';
		return new Date(job.started_at).toLocaleTimeString(undefined, {
			hour: 'numeric',
			minute: '2-digit'
		});
	}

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
	<tr
		class:child
		class:selected={selected === job.id}
		class:batch={isBatch}
		data-testid={child ? 'child-row' : 'job-row'}
		data-job={job.id}
	>
		<td class="chev">
			{#if isBatch}
				<button
					class="toggle"
					type="button"
					aria-expanded={open.has(job.id)}
					aria-label="{open.has(job.id) ? 'Close' : 'Open'} the movies of job {job.id}"
					onclick={() => onToggle(job)}
					data-testid="batch-toggle"
				>
					<Icon name={open.has(job.id) ? 'chevron-down' : 'chevron'} size={15} />
				</button>
			{/if}
		</td>
		<td class="id"><a href={hrefFor(job)}>#{job.id}</a></td>
		<td class="what">
			{#if isBatch}
				<span class="stack">
					<span class="name">
						<Icon name="layers" size={14} />
						{batchName(job)} · {batchSize(job)}
					</span>
					<BatchBar children={job.children} thin />
				</span>
			{:else}
				<span class="name">
					{#if !child}<Icon name={kindIcon(job.kind)} size={14} />{/if}
					{#if !child || !job.subject}<span class="kind">{kindLabel(job.kind)}</span>{/if}
					{#if job.subject}
						{@render poster(job)}
						<a class="movie" href="/movies/{job.subject.movie_id}">{subjectLabel(job.subject)}</a>
					{/if}
				</span>
				{#if !child && job.parent_id}
					{@const parent = parents[job.parent_id]}
					<span class="in-batch" data-testid="in-batch"
						>Batch: {parent ? batchName(parent) : 'Job'} · Job {job.parent_id}</span
					>
				{/if}
			{/if}
		</td>
		<td class="state"><StateBadge state={job.state} /></td>
		<td class="result" class:bad={line.tone === 'bad'}>
			<span class="text">{line.text}</span>
			{#if job.counts_as_issue}
				<span class="dismiss">
					<Button disabled={busy !== null} onclick={() => onDismiss(job)}>Dismiss</Button>
				</span>
			{/if}
		</td>
		<td class="when" title={formatWhen(job.started_at ?? job.created_at)}>{started(job)}</td>
		<td class="dur">
			{duration(job)}
			{#if mark}
				<span class="slow" title={mark} data-testid="slow-mark"
					><Icon name="clock" size={12} /><span class="sr-only">{mark}</span></span
				>
			{/if}
		</td>
	</tr>
{/snippet}

<table data-testid="jobs">
	<thead>
		<tr>
			<th class="chev"><span class="sr-only">Open</span></th>
			<th>Job</th>
			<th>What</th>
			<th>State</th>
			<th>Result</th>
			<th>Started</th>
			<th>Duration</th>
		</tr>
	</thead>
	{#each groups as group (group.day)}
		<tbody data-testid="day">
			<tr class="day">
				<th colspan="7" scope="colgroup">{dayHeader(group.day, new Date(now))}</th>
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
								><td colspan="7"
									><Notice tone="bad" message="The movies could not be loaded. {kids.error}" /></td
								></tr
							>
						{:else if kids.items.length < kids.total}
							<tr class="child note"
								><td colspan="7"
									><LoadMore
										busy={kids.loading}
										onMore={() => onMore(job)}
										label="Load more · {kids.items.length} of {kids.total}"
									/></td
								></tr
							>
						{:else if kids.loading && kids.items.length === 0}
							<tr class="child note"
								><td colspan="7"><Notice tone="loading" message="Loading the movies…" /></td></tr
							>
						{/if}
					{/if}
				{/if}
			{/each}
		</tbody>
	{/each}
</table>

<style>
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 13px;
	}
	thead th {
		text-align: left;
		font-weight: 550;
		color: var(--muted);
		font-size: 12px;
		padding: 6px 8px;
		border-bottom: 1px solid var(--line);
	}
	tr.day th {
		padding: 18px 8px 6px;
		text-align: left;
		font-weight: 550;
		font-size: 12.5px;
		color: var(--muted);
		border-bottom: 1px solid var(--line);
	}
	td {
		padding: 9px 8px;
		border-bottom: 1px solid var(--line);
		vertical-align: middle;
	}
	tr.child td {
		background: var(--ink2);
	}
	tr.selected td {
		background: var(--gold-soft);
	}
	.chev {
		width: 28px;
		padding-right: 0;
	}
	.toggle {
		display: grid;
		place-items: center;
		width: 26px;
		height: 26px;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--muted);
	}
	.toggle:hover {
		color: var(--text);
		background: var(--panel2);
	}
	.id a {
		color: var(--gold-copy);
		font-variant-numeric: tabular-nums;
	}
	.what {
		min-width: 0;
		width: 34%;
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.name {
		display: flex;
		align-items: center;
		gap: 7px;
		min-width: 0;
	}
	tr.child .name {
		padding-left: 4px;
	}
	.kind {
		white-space: nowrap;
	}
	.movie {
		color: var(--text);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.movie:hover {
		color: var(--gold-copy);
	}
	.thumb {
		width: 22px;
		height: 33px;
		flex: none;
		border-radius: 3px;
		object-fit: cover;
		background: var(--panel2);
	}
	.thumb.empty {
		display: inline-block;
		border: 1px solid var(--line2);
	}
	.in-batch {
		display: block;
		margin-top: 3px;
		color: var(--muted);
		font-size: 12px;
	}
	.result {
		color: var(--muted);
		overflow-wrap: anywhere;
	}
	.result.bad .text {
		color: var(--bad);
	}
	.dismiss {
		display: inline-block;
		margin-left: 8px;
	}
	.when,
	.dur {
		white-space: nowrap;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.slow {
		display: inline-grid;
		place-items: center;
		margin-left: 4px;
		vertical-align: -1px;
		color: var(--warn-copy);
	}
	tr.note td {
		padding: 6px 8px;
	}
	@media (max-width: 720px) {
		thead {
			display: none;
		}
		table,
		tbody {
			display: block;
		}
		tr {
			display: grid;
			grid-template-columns: auto auto 1fr auto;
			align-items: center;
			gap: 6px 10px;
			padding: 10px 4px;
			border-bottom: 1px solid var(--line);
		}
		tr.day {
			display: block;
			padding: 0;
			border: 0;
		}
		tr.day th {
			display: block;
			border-bottom: 1px solid var(--line);
		}
		tr.child {
			padding-left: 14px;
			background: var(--ink2);
		}
		tr.child td,
		tr.selected td {
			background: none;
		}
		tr.selected {
			background: var(--gold-soft);
		}
		td {
			padding: 0;
			border: 0;
		}
		.chev {
			width: auto;
		}
		.what {
			grid-column: 1 / -1;
			order: 1;
			width: auto;
		}
		.result {
			grid-column: 1 / -1;
			order: 2;
		}
		.result .text:empty {
			display: none;
		}
		.dismiss {
			display: none;
		}
		.when {
			grid-column: 2 / 4;
			order: 3;
			font-size: 12px;
		}
		.dur {
			order: 3;
			font-size: 12px;
			justify-self: end;
		}
		.state {
			justify-self: end;
		}
		tr.note {
			display: block;
		}
		tr.note td {
			display: block;
		}
	}
</style>
