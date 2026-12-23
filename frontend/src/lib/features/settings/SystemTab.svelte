<script lang="ts">
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SystemInfo, WorkerInfo } from '#lib/api/types.ts';
	import { countsLine, TMDB_NOTICE, pathsNote, problems } from '#lib/features/system/system.ts';
	import HealthCard from '#lib/features/system/HealthCard.svelte';
	import { exemplarCounts } from '#lib/features/taste/taste.ts';
	import { formatBytes, formatWhen } from '#lib/format.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Table from '#lib/ui/Table.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';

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

{#snippet folders()}
	{#each system!.settings.movie_roots as root (root)}<code class="path">{root}</code>{:else}Not set{/each}
{/snippet}

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !system}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if found.length > 0}
		<section class="issues" data-testid="problems" aria-label="Issues">
			<h2>Issues</h2>
			<ul>
				{#each found as problem (problem.text + problem.href)}
					<li>
						{problem.text}
						{#if problem.href}
							<TextLink inline href={problem.href}>{problem.linkLabel}</TextLink>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	<HealthCard {system} {worker} clear={found.length === 0} />

	<Card labelledby="installation">
		<CardHead title="Installation" id="installation" />
		<Row label="Version" compact>{system.version}</Row>
		<Row label="Environment" compact>{system.environment}</Row>
		<Row label="Database schema" compact>
			<span class:bad={!system.schema.at_head} data-testid="schema">
				{system.schema.current ?? 'None'} · {system.schema.at_head
					? 'Latest'
					: `Behind, required: ${system.schema.head}`}
			</span>
		</Row>
		<Row label="Worker">
			<span class:bad={worker !== null && !worker.running} data-testid="worker">
				{#if workerError}
					Unknown: {workerError}
				{:else if !worker}
					…
				{:else if worker.running}
					Running{worker.since ? ` · Since: ${formatWhen(worker.since)}` : ''} · Running: {worker.running_jobs}
					· Queued: {worker.queued} · Failed: {worker.failed}
				{:else}
					Stopped · Queued: {worker.queued}
				{/if}
			</span>
		</Row>
	</Card>

	<Card labelledby="folders" testid="settings">
		<CardHead title="Folders" id="folders" />
		<Row label="Library folders{inContainers ? ' (container)' : ''}">{@render folders()}</Row>
		<Row label="Data folder{inContainers ? ' (container)' : ''}">
			<code>{system.settings.data_dir}</code>
		</Row>
		{#if inContainers}
			<CardFoot><Note testid="paths-note">{pathsNote(system.environment)}</Note></CardFoot>
		{/if}
	</Card>

	<Card labelledby="library" testid="library">
		<CardHead title="Library" id="library" />
		<Row label="Posters" compact>{countsLine(system.library.posters)}</Row>
		<Row label="Runs" compact>{countsLine(system.library.runs)}</Row>
		<Row label="Blind runs" compact>
			<span data-testid="masked-runs">{countsLine(system.library.masked_runs)}</span>
		</Row>
		<Row label="Deployments" compact>{system.library.deployments}</Row>
		<Row label="Training posters" compact>{exemplarCounts(system.library.exemplars)}</Row>
		<Row label="Answers" compact>{system.library.preference_events}</Row>
	</Card>

	<Card labelledby="models">
		<CardHead title="Model files" id="models" />
		{#if system.models.manifest !== 'found'}
			<Notice plain tone="bad" message="Unavailable" testid="models-unavailable" />
		{:else}
			<Table label="Model files" testid="models">
				{#snippet head()}<th>File</th><th>For</th><th>Size</th>{/snippet}
				{#each system!.models.files as file (file.path)}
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
			</Table>
		{/if}
	</Card>
{/if}

<Card labelledby="credits" testid="credits" pad="even">
	<CardHead title="Credits" id="credits" />
	<div class="credits">
		<p class="tmdb">
			<img src="/tmdb-logo.svg" alt="TMDB" width="91" height="12" />
			<span>{TMDB_NOTICE} Used for: Movie details and posters</span>
		</p>
		<p data-testid="credits-sources">
			Optional poster sources: <TextLink inline href="https://fanart.tv" rel="noreferrer"
				>fanart.tv</TextLink
			>, <TextLink inline href="https://mediux.io" rel="noreferrer">Mediux</TextLink> · Poster creators:
			Their communities · Mediux posters: Shown with the creator's name
		</p>
		<p data-testid="credits-license">
			License: GNU GPL v3<br />
			Model licenses: Separate, per model<br />
			Default models: Personal, non-commercial use only (docs/third-party.md)
		</p>
	</div>
</Card>

<style>
	/* Tinted, so it stands out from the cards that only state facts. */
	.issues {
		padding: 14px var(--space-20);
		border: 1px solid color-mix(in srgb, var(--bad) var(--tone-border), transparent);
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--bad) var(--tone-fill), var(--panel));
	}
	h2 {
		margin: 0 0 var(--space-8);
		color: var(--bad);
		font-size: var(--fs-card);
		font-weight: 600;
	}
	ul {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
		list-style: none;
		font-size: var(--fs-control);
	}
	.path {
		display: block;
	}
	.path + .path {
		margin-top: var(--space-4);
	}
	.bad {
		color: var(--bad);
	}
	.credits {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
		color: var(--muted);
		font-size: var(--fs-note);
		line-height: 1.6;
	}
	.credits p {
		margin: 0;
	}
	.tmdb {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px;
	}
</style>
