<script lang="ts">
	/** The System tab's health check: `marquee doctor` in the browser. Opening the tab shows
	 *  the last result and starts nothing; "Run health check" starts one and follows it to its
	 *  end. Problems first; passed rows behind "Show all". A problem a live fact on this tab
	 *  already names is left out here. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { HealthCheck, SystemInfo, WorkerInfo } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import { countLine, coveredByLive, headLine, rowLink, shownRows, STATE_WORDS } from './health.ts';

	let { system, worker }: { system: SystemInfo; worker: WorkerInfo | null } = $props();

	let check = $state<HealthCheck | null>(null);
	let loaded = $state(false);
	let error = $state<string | null>(null);
	let starting = $state(false);
	let all = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;

	const covered = $derived(coveredByLive(system, worker));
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

<section class="health" aria-labelledby="health-title" data-testid="health">
	<div class="head">
		<h2 id="health-title">Health</h2>
		<span class="when" data-testid="health-when">{loaded ? headLine(check) : ''}</span>
		<Button
			busy={starting || check?.running}
			disabled={check?.running}
			onclick={run}
			data-testid="health-run">Run health check</Button
		>
	</div>
	{#if error}
		<p class="line bad" data-testid="health-error">{error}</p>
	{/if}
	{#if check}
		{#if rows.length > 0}
			<ul class="rows" data-testid="health-rows">
				{#each rows as row (row.check)}
					{@const link = rowLink(row)}
					<li class="row" data-testid="health-row">
						<div class="what">
							<span class="name">{row.name}</span>
							{#if row.line || link}
								<span class="line">
									{row.line && link ? `${row.line} ` : (row.line ?? '')}{#if link}
										<a href={link.href}>{link.label}</a>
									{/if}
								</span>
							{/if}
						</div>
						<span class="state {row.state}">{STATE_WORDS[row.state]}</span>
					</li>
				{/each}
			</ul>
		{/if}
		<div class="foot">
			<span class="line" data-testid="health-count">{countLine(check)}</span>
			<Button onclick={() => (all = !all)} data-testid="health-all"
				>{all ? 'Show problems only' : 'Show all'}</Button
			>
		</div>
	{:else if loaded && !error}
		<p class="line" data-testid="health-none">Runs every check of the installation (~20 s).</p>
	{/if}
</section>

<style>
	.health {
		margin-bottom: 18px;
		padding: 14px 16px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
	}
	.head h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 650;
	}
	.when {
		flex: 1;
		font-size: 12.5px;
		color: var(--faint);
	}
	.rows {
		margin: 10px 0 0;
		padding: 0;
		list-style: none;
	}
	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 9px 0;
		border-top: 1px solid var(--line);
	}
	.what {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.name {
		font-size: 13.5px;
	}
	.line {
		font-size: 12.5px;
		color: var(--faint);
	}
	.line a {
		color: var(--gold-copy);
	}
	.state {
		flex: none;
		font-size: 12.5px;
		font-weight: 600;
	}
	.state.passed {
		color: var(--good);
	}
	.state.warning {
		color: var(--gold-copy);
	}
	.state.failed,
	.bad {
		color: var(--bad);
	}
	.state.not_checked,
	.state.waiting {
		color: var(--muted);
	}
	.foot {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding-top: 10px;
		border-top: 1px solid var(--line);
		margin-top: 2px;
	}
</style>
