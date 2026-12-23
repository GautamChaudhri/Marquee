<script lang="ts">
	/** The Settings page's Backups and storage tab: the database dumps, retention, and what
	 *  the data folder holds. The two numbers wait for Save; "Back up now",
	 *  "Preview retention", and "Clear" act at once. Restoring a dump stays a command. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings, BackupDump, RetentionPreview, SystemInfo } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import { formatBytes, formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		BACKUP_KEYS,
		boundsLine,
		changes,
		clearedLine,
		DUMP_KINDS,
		DUMPS_SHOWN,
		NUMBER_BOUNDS,
		NUMBER_WIDTH,
		previewSummary,
		validNumber
	} from './settings.ts';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let stored = $state<AppSettings | null>(null);
	let form = $state<AppSettings | null>(null);
	let dumps = $state<BackupDump[] | null>(null);
	let storage = $state<SystemInfo['storage'] | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let showAll = $state(false);
	let preview = $state<RetentionPreview | null>(null);
	let previewError = $state<string | null>(null);
	let previewing = $state(false);
	let clearing = $state(false);

	const update = $derived(stored && form ? changes(stored, form, BACKUP_KEYS) : {});
	const keepValid = $derived(form ? validNumber('db_backup_keep', form.db_backup_keep) : true);
	const daysValid = $derived(form ? validNumber('retention_days', form.retention_days) : true);
	const valid = $derived(form !== null && keepValid && daysValid);
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});
	const shown = $derived(dumps ? (showAll ? dumps : dumps.slice(0, DUMPS_SHOWN)) : []);

	const backup = new JobAction(
		() => call(api.POST('/api/schedules/{name}/run', { params: { path: { name: 'db_backup' } } })),
		'Database backup',
		() => {
			void readDumps();
			void readStorage();
		}
	);

	async function readDumps() {
		const result = await call(api.GET('/api/backups'));
		if (result.ok) dumps = result.data.dumps;
		else error = result.message;
	}

	async function readStorage() {
		const result = await call(api.GET('/api/system'));
		if (result.ok) storage = result.data.storage;
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/settings'));
		if (!result.ok) {
			error = result.message;
			return;
		}
		stored = result.data.values;
		form = { ...result.data.values };
		await Promise.all([readDumps(), readStorage()]);
	}

	async function save() {
		saving = true;
		const result = await call(api.PUT('/api/settings', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		stored = result.data.values;
		form = { ...result.data.values };
		preview = null;
		toast('Saved', 'good');
	}

	function revert() {
		if (stored) form = { ...stored };
	}

	async function runPreview() {
		previewing = true;
		previewError = null;
		const result = await call(api.GET('/api/retention/preview'));
		previewing = false;
		if (result.ok) preview = result.data;
		else {
			preview = null;
			previewError = result.message;
		}
	}

	async function clearThumbnails() {
		clearing = true;
		const result = await call(api.POST('/api/storage/thumbnails/clear'));
		clearing = false;
		if (!result.ok) {
			toast(`Not cleared: ${result.message}`, 'bad');
			return;
		}
		toast(clearedLine(result.data.count, result.data.bytes), 'good');
		await readStorage();
	}

	onMount(() => {
		void load();
	});
	onDestroy(() => backup.stop());

	const summary = $derived(preview ? previewSummary(preview) : null);
	const storageRows = $derived(
		storage
			? [
					{ key: 'runs', label: 'Runs', bytes: storage.runs },
					{ key: 'models', label: 'Models', bytes: storage.models },
					{ key: 'taste', label: 'Taste data', bytes: storage.ml },
					{ key: 'poster-backups', label: 'Poster backups', bytes: storage.poster_backups },
					{
						key: 'deployed-backups',
						label: 'Deployed poster backups',
						bytes: storage.deployed_backups
					},
					{ key: 'dumps', label: 'Database backups', bytes: storage.db_dumps }
				]
			: []
	);
</script>

{#if error && !form}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<Card labelledby="backups-head">
		<CardHead title="Database backups" id="backups-head">
			{#snippet actions()}
				<Button busy={backup.active} onclick={() => backup.start()} data-testid="back-up-now"
					>Back up now</Button
				>
			{/snippet}
		</CardHead>
		{#if backup.note}
			<Notice plain tone="bad" message={backup.note} testid="back-up-note" />
		{/if}
		<Row
			label="Scheduled backups kept"
			for="dumps-kept"
			note="Manual backups: Never deleted"
			error={keepValid ? null : boundsLine('db_backup_keep')}
			errorTestid="dumps-kept-error"
		>
			<TextField
				type="number"
				min={NUMBER_BOUNDS.db_backup_keep.min}
				max={NUMBER_BOUNDS.db_backup_keep.max}
				step="1"
				bind:value={form.db_backup_keep}
				width={NUMBER_WIDTH}
				data-testid="dumps-kept"
			/>
		</Row>
		<Row label="Files" top={shown.length > 1}>
			{#if dumps === null}
				<span class="faint">Loading…</span>
			{:else if dumps.length === 0}
				<span data-testid="dumps-none">None</span>
			{:else}
				<ul class="dumps" data-testid="dumps">
					{#each shown as dump (dump.name)}
						<li>
							<code>{dump.name}</code>
							<span class="faint">
								{DUMP_KINDS[dump.kind]} · {formatBytes(dump.size_bytes)} · {formatWhen(
									dump.made_at
								)}
							</span>
						</li>
					{/each}
				</ul>
				{#if dumps.length > DUMPS_SHOWN}
					<div class="more">
						<Button size="sm" onclick={() => (showAll = !showAll)} data-testid="dumps-show-all"
							>{showAll ? 'Show fewer' : `Show all (${dumps.length})`}</Button
						>
					</div>
				{/if}
			{/if}
		</Row>
		<Row label="Restore">Command line only · Guide: README, Backups and restore</Row>
	</Card>

	<Card labelledby="retention-head">
		<CardHead title="Retention" id="retention-head">
			{#snippet actions()}
				<Button busy={previewing} onclick={runPreview} data-testid="retention-preview"
					>Preview retention</Button
				>
			{/snippet}
		</CardHead>
		<Row
			label="Jobs, blind runs, and caches kept"
			for="retention-days"
			error={daysValid ? null : boundsLine('retention_days')}
			errorTestid="retention-days-error"
		>
			<span class="days">
				<TextField
					type="number"
					min={NUMBER_BOUNDS.retention_days.min}
					max={NUMBER_BOUNDS.retention_days.max}
					step="1"
					bind:value={form.retention_days}
					width={NUMBER_WIDTH}
					data-testid="retention-days"
				/>
				days
			</span>
		</Row>
		<Row label="Never deleted"
			>Poster backups, answers, training posters, deployments, blind evaluations</Row
		>
		{#if previewError}
			<Row label="Next retention">
				<span class="bad" data-testid="preview-error">Failed to load preview: {previewError}</span>
			</Row>
		{:else if summary}
			<Row
				label="Next retention"
				note={summary.rules.length > 0 ? summary.rules.join(', ') : null}
				testid="preview"
			>
				<span data-testid="preview-total">{summary.total}</span>
				{#if dirty}<span class="faint"> · Basis: Saved value</span>{/if}
			</Row>
		{/if}
	</Card>

	<Card labelledby="storage-head">
		<CardHead title="Storage" id="storage-head" />
		{#if !storage}
			<Notice plain tone="loading" message="Loading…" />
		{:else}
			{#each storageRows as row (row.key)}
				<Row label={row.label} compact>
					<span data-testid="storage-{row.key}">{formatBytes(row.bytes)}</span>
				</Row>
			{/each}
			<Row label="Thumbnails" compact>
				<span data-testid="storage-thumbnails">{formatBytes(storage.thumbnails)}</span>
				{#snippet end()}
					<Button busy={clearing} onclick={clearThumbnails} data-testid="clear-thumbnails"
						>Clear</Button
					>
				{/snippet}
			</Row>
			<Row label="Other caches" compact>
				<span data-testid="storage-other-caches"
					>{formatBytes(Math.max(0, storage.cache - storage.thumbnails))}</span
				>
			</Row>
			<Row label="Measured" compact>{formatWhen(storage.measured_at)}</Row>
		{/if}
	</Card>
	<SaveFooter {dirty} {valid} {saving} onSave={save} onRevert={revert} />
{/if}

<style>
	.dumps {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.dumps li {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 2px var(--space-12);
	}
	.more {
		margin-top: var(--space-8);
	}
	.faint {
		color: var(--faint);
		font-size: var(--fs-note);
	}
	.days {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		color: var(--muted);
	}
	.bad {
		color: var(--bad);
	}
</style>
