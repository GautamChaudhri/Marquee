<script lang="ts">
	/** The Settings page's Backups and storage tab: the database dumps, retention, and what
	 *  the data folder holds. The two numbers wait for Save; "Back up now", "Preview next
	 *  pass", and "Clear" act at once. Restoring a dump stays a command. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings, BackupDump, RetentionPreview, SystemInfo } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import { formatBytes, formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		BACKUP_KEYS,
		changes,
		clearedLine,
		DUMP_KINDS,
		DUMPS_SHOWN,
		NUMBER_BOUNDS,
		previewSummary,
		validNumber
	} from './settings.ts';
	import './settings-rows.css';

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
	const valid = $derived(
		form !== null &&
			validNumber('db_backup_keep', form.db_backup_keep) &&
			validNumber('retention_days', form.retention_days)
	);
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});
	const shown = $derived(dumps ? (showAll ? dumps : dumps.slice(0, DUMPS_SHOWN)) : []);

	const backup = new JobAction(
		() => call(api.POST('/api/schedules/{name}/run', { params: { path: { name: 'db_backup' } } })),
		'Back up',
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
					{ key: 'deployed-backups', label: 'Deployed backups', bytes: storage.deployed_backups },
					{ key: 'dumps', label: 'Database dumps', bytes: storage.db_dumps }
				]
			: []
	);
</script>

{#if error && !form}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="st-cards">
		<section class="st-card" aria-labelledby="backups-head">
			<div class="st-head">
				<h2 id="backups-head">Database backups</h2>
				<span class="st-end">
					<Button busy={backup.active} onclick={() => backup.start()} data-testid="back-up-now"
						>Back up now</Button
					>
				</span>
			</div>
			<div class="st-row">
				<label class="st-label" for="dumps-kept">Scheduled dumps kept</label>
				<span class="st-value">
					<input
						id="dumps-kept"
						class="control st-number"
						type="number"
						min={NUMBER_BOUNDS.db_backup_keep.min}
						max={NUMBER_BOUNDS.db_backup_keep.max}
						step="1"
						bind:value={form.db_backup_keep}
						aria-invalid={!validNumber('db_backup_keep', form.db_backup_keep)}
						data-testid="dumps-kept"
					/>
				</span>
				<span class="st-note">Manual dumps: never deleted</span>
			</div>
			<div class="st-row dumps-row">
				<span class="st-label">Dumps</span>
				<div class="st-value">
					{#if dumps === null}
						<span class="st-note">Loading…</span>
					{:else if dumps.length === 0}
						<span data-testid="dumps-none">None</span>
					{:else}
						<ul class="dumps" data-testid="dumps">
							{#each shown as dump (dump.name)}
								<li>
									<span class="st-mono name">{dump.name}</span>
									<span class="st-note">
										{DUMP_KINDS[dump.kind]} · {formatBytes(dump.size_bytes)} · {formatWhen(
											dump.made_at
										)}
									</span>
								</li>
							{/each}
						</ul>
					{/if}
				</div>
				<span class="st-end">
					{#if dumps && dumps.length > DUMPS_SHOWN}
						<Button onclick={() => (showAll = !showAll)} data-testid="dumps-show-all"
							>{showAll ? 'Show fewer' : `Show all (${dumps.length})`}</Button
						>
					{/if}
				</span>
			</div>
			<div class="st-row">
				<span class="st-label">Restore</span>
				<span class="st-value">
					Command line only: <code class="st-mono">marquee db restore</code>
				</span>
				<span></span>
			</div>
		</section>

		<section class="st-card" aria-labelledby="retention-head">
			<div class="st-head">
				<h2 id="retention-head">Retention</h2>
				<span class="st-end">
					<Button busy={previewing} onclick={runPreview} data-testid="retention-preview"
						>Preview next pass</Button
					>
				</span>
			</div>
			<div class="st-row">
				<label class="st-label" for="retention-days">Keep jobs, blind runs, and caches</label>
				<span class="st-value days">
					<input
						id="retention-days"
						class="control st-number"
						type="number"
						min={NUMBER_BOUNDS.retention_days.min}
						max={NUMBER_BOUNDS.retention_days.max}
						step="1"
						bind:value={form.retention_days}
						aria-invalid={!validNumber('retention_days', form.retention_days)}
						data-testid="retention-days"
					/>
					days
				</span>
				<span></span>
			</div>
			<div class="st-row">
				<span class="st-label">Never deleted</span>
				<span class="st-value st-note"
					>Poster backups, answers, exemplars, deployments, evaluations</span
				>
				<span></span>
			</div>
			{#if previewError}
				<div class="st-row">
					<span class="st-label">Next pass</span>
					<span class="st-value bad" data-testid="preview-error"
						>Preview failed: {previewError}</span
					>
					<span></span>
				</div>
			{:else if summary}
				<div class="st-row" data-testid="preview">
					<span class="st-label">Next pass</span>
					<span class="st-value">
						<span data-testid="preview-total">{summary.total}</span>
						{#if summary.rules.length > 0}
							<span class="st-note rules">{summary.rules.join(', ')}</span>
						{/if}
						{#if dirty}
							<span class="st-note">Based on saved value.</span>
						{/if}
					</span>
					<span></span>
				</div>
			{/if}
		</section>

		<section class="st-card" aria-labelledby="storage-head">
			<div class="st-head"><h2 id="storage-head">Storage</h2></div>
			{#if !storage}
				<div class="st-row"><span class="st-note">Loading…</span></div>
			{:else}
				{#each storageRows as row (row.key)}
					<div class="st-row st-compact">
						<span class="st-label">{row.label}</span>
						<span class="st-value" data-testid="storage-{row.key}">{formatBytes(row.bytes)}</span>
						<span></span>
					</div>
				{/each}
				<div class="st-row st-compact">
					<span class="st-label">Thumbnails</span>
					<span class="st-value" data-testid="storage-thumbnails"
						>{formatBytes(storage.thumbnails)}</span
					>
					<span class="st-end">
						<Button busy={clearing} onclick={clearThumbnails} data-testid="clear-thumbnails"
							>Clear</Button
						>
					</span>
				</div>
				<div class="st-row st-compact">
					<span class="st-label">Other caches</span>
					<span class="st-value" data-testid="storage-other-caches"
						>{formatBytes(Math.max(0, storage.cache - storage.thumbnails))}</span
					>
					<span></span>
				</div>
				<div class="st-row st-compact">
					<span class="st-label">Measured</span>
					<span class="st-value st-note">{formatWhen(storage.measured_at)}</span>
					<span></span>
				</div>
			{/if}
		</section>
	</div>
	<SaveFooter {dirty} {valid} {saving} onSave={save} onRevert={revert} />
{/if}

<style>
	.dumps {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.dumps li {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 2px 12px;
	}
	.name {
		overflow-wrap: anywhere;
	}
	.dumps-row {
		align-items: start;
	}
	.days {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.rules {
		display: block;
		margin-top: 2px;
	}
	.bad {
		color: var(--bad);
	}
	code {
		color: var(--text);
	}
</style>
