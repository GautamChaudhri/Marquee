<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SystemInfo, WorkerInfo } from '#lib/api/types.ts';
	import { countsLine, TMDB_NOTICE, pathsNote, problems } from '#lib/features/system/system.ts';
	import HealthCard from '#lib/features/system/HealthCard.svelte';
	import { exemplarCounts } from '#lib/features/taste/taste.ts';
	import { formatBytes, formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	/** The Settings page's System tab: what this installation is. Read-only. Each fact is on
	 *  one tab only: Radarr's (the last sync, the movie counts) on Connections; the deploy
	 *  policy, the schedules, and their last jobs on Automation; the dumps, retention, and
	 *  storage on Backups and storage. */
	let system = $state<SystemInfo | null>(null);
	let worker = $state<WorkerInfo | null>(null);
	let error = $state<string | null>(null);
	let workerError = $state<string | null>(null);

	async function load() {
		error = null;
		workerError = null;
		const [summary, workerResult] = await Promise.all([
			call(api.GET('/api/system')),
			call(api.GET('/api/worker'))
		]);
		if (summary.ok) system = summary.data;
		else error = summary.message;
		if (workerResult.ok) worker = workerResult.data;
		else workerError = workerResult.message;
	}

	onMount(() => {
		void load();
	});

	const found = $derived(system ? problems(system, worker) : []);
	const inContainers = $derived(system ? pathsNote(system.environment) !== null : false);
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !system}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if found.length > 0}
		<section class="problems" data-testid="problems" aria-label="Problems">
			<h2>Needs attention</h2>
			<ul>
				{#each found as problem (problem.text)}
					<li>
						{problem.text}{#if problem.href}
							<a href={problem.href}>{problem.linkLabel}</a>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{:else}
		<p class="ok" data-testid="no-problems">No issues.</p>
	{/if}

	<HealthCard {system} {worker} />

	<div class="tables">
		<section>
			<h2>Installation</h2>
			<table>
				<tbody>
					<tr><th>Version</th><td>{system.version}</td></tr>
					<tr><th>Environment</th><td>{system.environment}</td></tr>
					<tr>
						<th>Database schema</th>
						<td data-testid="schema" class:bad={!system.schema.at_head}>
							{system.schema.current ?? 'None'}
							{system.schema.at_head ? '(latest)' : `(behind; needs ${system.schema.head})`}
						</td>
					</tr>
					<tr>
						<th>Worker</th>
						<td data-testid="worker" class:bad={worker !== null && !worker.running}>
							{#if workerError}
								Unknown: {workerError}
							{:else if !worker}
								…
							{:else if worker.running}
								Running{worker.since ? ` · Since: ${formatWhen(worker.since)}` : ''} · Active: {worker.running_jobs}
								· Queued: {worker.queued} · Failed: {worker.failed}
							{:else}
								Stopped · Queued: {worker.queued}
							{/if}
						</td>
					</tr>
				</tbody>
			</table>
		</section>

		<section>
			<h2>Folders</h2>
			<table data-testid="settings">
				<tbody>
					<tr>
						<th>Library folders{inContainers ? ' (container)' : ''}</th>
						<td>
							{#each system.settings.movie_roots as root (root)}<code>{root}</code><br />{:else}Not
								set{/each}
						</td>
					</tr>
					<tr>
						<th>Data directory{inContainers ? ' (container)' : ''}</th>
						<td><code>{system.settings.data_dir}</code></td>
					</tr>
					{#if pathsNote(system.environment)}
						<tr>
							<td colspan="2" class="note" data-testid="paths-note">
								{pathsNote(system.environment)}
							</td>
						</tr>
					{/if}
				</tbody>
			</table>
		</section>

		<section>
			<h2>Library</h2>
			<table data-testid="library">
				<tbody>
					<tr><th>Posters</th><td>{countsLine(system.library.posters)}</td></tr>
					<tr><th>Runs</th><td>{countsLine(system.library.runs)}</td></tr>
					<tr>
						<th>Blind runs</th>
						<td data-testid="masked-runs">{countsLine(system.library.masked_runs)}</td>
					</tr>
					<tr><th>Deployments</th><td>{system.library.deployments}</td></tr>
					<tr><th>Exemplars</th><td>{exemplarCounts(system.library.exemplars)}</td></tr>
					<tr><th>Answers</th><td>{system.library.preference_events}</td></tr>
				</tbody>
			</table>
		</section>
	</div>

	<section class="models">
		<h2>Model files</h2>
		{#if system.models.manifest !== 'found'}
			<Notice
				tone="bad"
				message={system.models.manifest === 'missing'
					? 'Model manifest missing.'
					: 'Model manifest unreadable.'}
			/>
		{:else}
			<table data-testid="models" class="wide">
				<thead>
					<tr><th>File</th><th>For</th><th>Size</th></tr>
				</thead>
				<tbody>
					{#each system.models.files as file (file.path)}
						<tr class:bad={!file.present}>
							<td><code>{file.path}</code></td>
							<td>{file.item}</td>
							<td>
								{#if !file.present}
									Missing ({formatBytes(file.expected_size_bytes)} expected)
								{:else if file.size_bytes !== file.expected_size_bytes}
									{formatBytes(file.size_bytes)} ({formatBytes(file.expected_size_bytes)} expected)
								{:else}
									{formatBytes(file.size_bytes)}
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	</section>
{/if}

<section class="credits" data-testid="credits">
	<h2>Credits</h2>
	<p class="tmdb">
		<img src="/tmdb-logo.svg" alt="TMDB" width="91" height="12" />
		<span>{TMDB_NOTICE} Movie details and posters come from TMDB.</span>
	</p>
	<p data-testid="credits-sources">
		Posters also come from <a href="https://fanart.tv" rel="noreferrer">fanart.tv</a> and
		<a href="https://mediux.io" rel="noreferrer">Mediux</a>, when they are switched on under
		Connections. Their posters are made by their communities; a Mediux poster is shown with its
		creator's name.
	</p>
	<p>
		Marquee is free software under the GNU GPL v3. The models it downloads come under their own
		licenses; with the default models an installation is for personal, non-commercial use (see
		docs/third-party.md in the source).
	</p>
</section>

<style>
	.problems {
		margin-bottom: 18px;
		padding: 12px 16px;
		border-radius: var(--radius);
		border: 1px solid color-mix(in srgb, var(--bad) 45%, transparent);
		background: color-mix(in srgb, var(--bad) 8%, var(--panel));
	}
	.problems h2 {
		color: var(--bad);
	}
	.problems ul {
		margin: 0;
		padding-left: 18px;
		font-size: 13px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.problems a {
		color: var(--gold-copy);
		margin-left: 6px;
	}
	.ok {
		margin: 0 0 18px;
		font-size: 13px;
		color: var(--good);
	}
	.tables {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 18px 24px;
	}
	h2 {
		margin: 0 0 8px;
		font-size: 15px;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 13px;
	}
	th,
	td {
		padding: 6px 8px;
		border-bottom: 1px solid var(--line);
		text-align: left;
		vertical-align: top;
		overflow-wrap: anywhere;
	}
	tbody th {
		width: 38%;
		font-weight: 500;
		color: var(--muted);
	}
	thead th {
		font-weight: 550;
		font-size: 12px;
		color: var(--muted);
	}
	td.bad,
	tr.bad td {
		color: var(--bad);
	}
	code {
		font-family: var(--font-mono);
		font-size: 12px;
	}
	td.note {
		color: var(--muted);
		font-size: 12px;
	}
	.models {
		margin-top: 22px;
	}
	.credits {
		margin-top: 22px;
		font-size: 12px;
		color: var(--muted);
	}
	.credits p {
		margin: 0 0 6px;
	}
	.tmdb {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
	}
	@media (max-width: 900px) {
		.tables {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
