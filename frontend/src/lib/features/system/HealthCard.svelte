<script lang="ts">
	/** The System tab's health check: `marquee doctor` in the browser. Opening the tab shows
	 *  the last result and starts nothing; "Run health check" starts one and follows it to its
	 *  end. Problems first; passed rows behind "Show all". A problem a live fact on this tab
	 *  already names is left out here. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { HealthCheck, SystemInfo, WorkerInfo } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Status from '#lib/ui/Status.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { countLine, coveredByLive, headLine, rowLink, shownRows, STATE_WORDS } from './health.ts';

	let {
		system,
		worker,
		clear = false
	}: {
		system: SystemInfo;
		worker: WorkerInfo | null;
		/** Nothing on the tab needs attention. */
		clear?: boolean;
	} = $props();

	const TONES = {
		passed: 'good',
		warning: 'warn',
		failed: 'bad',
		not_checked: 'muted',
		waiting: 'muted'
	} as const;

	let check = $state<HealthCheck | null>(null);
	let loaded = $state(false);
	let error = $state<string | null>(null);
	let starting = $state(false);
	let all = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;

	const covered = $derived(coveredByLive(system, worker));
	/** Said only when the last check found nothing either: its rows are right below. */
	const noIssues = $derived(
		clear && !(check?.rows ?? []).some((row) => row.state === 'failed' || row.state === 'warning')
	);
	const rows = $derived(check ? shownRows(check.rows, covered, all) : []);

	async function read() {
		const result = await call(api.GET('/api/health/check'));
		loaded = true;
		if (!result.ok) {
			error = result.message;
			return;
		}
		error = null;
		check = result.data.check ?? null;
		follow();
	}

	function follow() {
		clearTimeout(timer);
		if (check?.running) timer = setTimeout(() => void read(), 2000);
	}

	async function run() {
		starting = true;
		const result = await call(api.POST('/api/health/check'));
		starting = false;
		if (!result.ok) {
			error = result.message;
			return;
		}
		check = result.data;
		follow();
	}

	onMount(() => {
		void read();
	});
	onDestroy(() => clearTimeout(timer));
</script>

<Card labelledby="health-title" testid="health">
	<CardHead title="Health" id="health-title">
		{#if loaded && noIssues}
			<Status tone="good" label="Issues: None" testid="no-problems" />
		{/if}
		{#if loaded}<Note testid="health-when">{headLine(check)}</Note>{/if}
		{#snippet actions()}
			<Button
				busy={starting || check?.running}
				disabled={check?.running}
				onclick={run}
				data-testid="health-run">Run health check</Button
			>
		{/snippet}
	</CardHead>
	{#if error}
		<Notice plain tone="bad" message={error} testid="health-error" />
	{/if}
	{#if check}
		{#if rows.length > 0}
			<ul data-testid="health-rows">
				{#each rows as row (row.check)}
					{@const link = rowLink(row)}
					<li data-testid="health-row">
						<div class="what">
							<span>{row.name}</span>
							{#if row.line || link}
								<Note>
									{row.line && link ? `${row.line} ` : (row.line ?? '')}{#if link}
										<TextLink inline href={link.href}>{link.label}</TextLink>
									{/if}
								</Note>
							{/if}
						</div>
						<Status tone={TONES[row.state]} label={STATE_WORDS[row.state]} />
					</li>
				{/each}
			</ul>
		{/if}
		<CardFoot>
			<span data-testid="health-count">{countLine(check)}</span>
			{#snippet actions()}
				<Button size="sm" onclick={() => (all = !all)} data-testid="health-all"
					>{all ? 'Show issues only' : 'Show all'}</Button
				>
			{/snippet}
		</CardFoot>
	{:else if loaded && !error}
		<CardFoot><span data-testid="health-none">Estimated time: 20 s</span></CardFoot>
	{/if}
</Card>

<style>
	ul {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-12);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
</style>
