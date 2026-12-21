<script lang="ts">
	/** The Connections tab's Library folders card: for each root folder Radarr reports, where
	 *  that folder is on the machine Marquee runs on, and what was found there. "Detect"
	 *  proposes folders and saves nothing; Save sends every row at once. When MOVIE_ROOTS in
	 *  the environment sets them, the same rows are shown read-only. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { LibraryFoldersInfo } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import FolderPicker from './FolderPicker.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		checkedAt,
		isDirty,
		pairsToSave,
		rowsOf,
		statusLine,
		summary,
		type FolderRow
	} from './folders.ts';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let info = $state<LibraryFoldersInfo | null>(null);
	let rows = $state<FolderRow[]>([]);
	let removed = $state<Set<string>>(new Set());
	let loadError = $state<string | null>(null);
	let saveError = $state<string | null>(null);
	let saving = $state(false);
	let detecting = $state(false);
	let detected = $state<string | null>(null);

	const fromEnvironment = $derived(info?.source === 'environment');
	const kept = $derived((info?.unreported ?? []).filter((pair) => !removed.has(pair.radarr)));

	$effect(() => {
		dirty = isDirty(rows, removed.size);
	});

	function take(answer: LibraryFoldersInfo) {
		info = answer;
		rows = rowsOf(answer);
		removed = new Set();
	}

	async function load() {
		loadError = null;
		const result = await call(api.GET('/api/library-folders'));
		if (result.ok) take(result.data);
		else loadError = result.message;
	}

	async function save() {
		saving = true;
		saveError = null;
		const result = await call(
			api.PUT('/api/library-folders', { body: { pairs: pairsToSave(rows, kept) } })
		);
		saving = false;
		if (!result.ok) {
			saveError = result.message;
			return;
		}
		take(result.data);
		detected = null;
		toast('Library folders: Saved');
	}

	function revert() {
		if (info) take(info);
		saveError = null;
		detected = null;
	}

	async function detect() {
		detecting = true;
		detected = null;
		const result = await call(api.POST('/api/library-folders/detect'));
		detecting = false;
		if (!result.ok) {
			detected = result.message;
			return;
		}
		const answer = result.data;
		if (answer.note) {
			detected = answer.note;
			return;
		}
		let proposed = 0;
		for (const proposal of answer.proposals) {
			const row = rows.find((one) => one.radarr === proposal.radarr);
			if (row && proposal.local) {
				row.local = proposal.local;
				proposed += 1;
			}
		}
		const missed = answer.proposals.length - proposed;
		if (answer.proposals.length === 0) detected = 'Detect: every folder is already found.';
		else {
			detected =
				`Detect: Proposed: ${proposed}. Not found: ${missed}.` +
				(answer.complete ? '' : ' Stopped at the time limit.') +
				(proposed > 0 ? ' Check them, then save.' : '');
		}
	}

	onMount(() => {
		void load();
	});
</script>

<section class="card" aria-labelledby="folders-title" data-testid="library-folders">
	<header>
		<h2 id="folders-title">Library folders</h2>
		{#if info && summary(info)}
			<span class="summary" data-testid="folders-summary">{summary(info)}</span>
		{/if}
		{#if info && !fromEnvironment}
			<span class="end">
				<Button
					busy={detecting}
					disabled={!info.roots || info.roots.length === 0}
					onclick={detect}
					data-testid="folders-detect">Detect</Button
				>
			</span>
		{/if}
	</header>

	{#if loadError}
		<Notice tone="bad" message="Failed to load: {loadError}">
			{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
		</Notice>
	{:else if !info}
		<Notice tone="loading" message="Loading…" />
	{:else}
		{#if fromEnvironment}
			<p class="note" data-testid="folders-env">Set by MOVIE_ROOTS in the environment.</p>
		{/if}
		{#if info.radarr_note}
			<p class="note" data-testid="folders-radarr-note">{info.radarr_note}</p>
		{/if}
		{#if detected}<p class="note" role="status" data-testid="folders-detected">{detected}</p>{/if}

		{#if rows.length === 0}
			<p class="note">
				{info.roots ? 'Radarr reports no root folders.' : 'No library folders are saved.'}
			</p>
		{:else}
			<div class="grid">
				<div class="row head" aria-hidden="true">
					<span>Folder in Radarr</span>
					<span class="arrow"></span>
					<span>Folder in Marquee</span>
				</div>
				{#each rows as row, index (row.radarr)}
					{@const line = statusLine(row.root, info.in_container)}
					{@const changed = row.local.trim() !== row.saved}
					{@const when = checkedAt(row.root)}
					<div class="row" data-testid="folder-row">
						<code class="radarr" data-testid="folder-radarr">{row.radarr}</code>
						<span class="arrow" aria-hidden="true"><Icon name="arrow-right" size={16} /></span>
						<span class="local">
							{#if fromEnvironment}
								<code data-testid="folder-local">{row.local || 'None'}</code>
							{:else}
								<FolderPicker
									bind:value={rows[index].local}
									label="Folder in Marquee for {row.radarr}"
									disabled={saving}
									testid="folder-picker"
								/>
							{/if}
						</span>
						<p class="status" data-testid="folder-status">
							{#if changed}
								<span class="dot"></span>
								<span class="muted">Changed: save to check it.</span>
							{:else}
								<span class="dot"
									><StatusDot tone={line.tone} inline quiet label={line.text} /></span
								>
								<span class={line.tone}>
									{line.text}
									{#if when}<span class="when">Checked: {formatWhen(when)}</span>{/if}
								</span>
							{/if}
						</p>
					</div>
				{/each}
			</div>
		{/if}

		{#if info.unreported.length > 0}
			<h3>Not reported by Radarr</h3>
			<ul class="unreported" data-testid="folders-unreported">
				{#each info.unreported as pair (pair.radarr)}
					{@const gone = removed.has(pair.radarr)}
					<li class:gone>
						<code>{pair.radarr}</code>
						<Icon name="arrow-right" size={14} />
						<code>{pair.local}</code>
						{#if !fromEnvironment}
							<span class="end">
								{#if gone}
									<Button
										onclick={() =>
											(removed = new Set([...removed].filter((r) => r !== pair.radarr)))}
										>Keep</Button
									>
								{:else}
									<Button
										onclick={() => (removed = new Set([...removed, pair.radarr]))}
										data-testid="folders-remove">Remove</Button
									>
								{/if}
							</span>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if info.example}
			<div class="example" data-testid="folders-example">
				<span class="label">Example</span>
				<code>{info.example.radarr}</code>
				<Icon name="arrow-right" size={14} />
				<code>{info.example.local ?? 'No library folder covers it'}</code>
			</div>
		{/if}

		{#if !fromEnvironment}
			{#if saveError}<p class="save-error" role="alert" data-testid="folders-error">
					{saveError}
				</p>{/if}
			<SaveFooter
				{dirty}
				{saving}
				note="Applies to the next sync, run, and deploy."
				onSave={save}
				onRevert={revert}
			/>
		{/if}
	{/if}
</section>

<style>
	.card {
		grid-column: 1 / -1;
		background: var(--panel);
		border: 1px solid var(--line);
		border-radius: var(--radius);
		padding: 16px 18px 18px;
	}
	header {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 14px;
		margin-bottom: 6px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 650;
	}
	h3 {
		margin: 18px 0 6px;
		font-size: 13px;
		font-weight: 600;
		color: var(--muted);
	}
	.summary {
		font-size: 13px;
		color: var(--muted);
	}
	.end {
		margin-left: auto;
	}
	.note {
		margin: 8px 0 0;
		font-size: 13px;
		color: var(--muted);
	}
	.grid {
		margin-top: 10px;
	}
	.row {
		display: grid;
		grid-template-columns: minmax(160px, 0.7fr) 32px minmax(0, 1.5fr);
		align-items: center;
		column-gap: 10px;
		padding: 10px 0;
		border-top: 1px solid var(--line);
	}
	.row.head {
		padding: 0 0 6px;
		border-top: 0;
		font-size: 12px;
		color: var(--faint);
	}
	code {
		font-family: var(--font-mono);
		font-size: 12px;
		overflow-wrap: anywhere;
	}
	.radarr {
		color: var(--text);
	}
	.arrow {
		display: inline-flex;
		justify-content: center;
		color: var(--gold-copy);
	}
	.local {
		min-width: 0;
	}
	/* The dot keeps to the first line of its text, however the text wraps. */
	.status {
		grid-column: 3;
		display: grid;
		grid-template-columns: 8px minmax(0, 1fr);
		column-gap: 8px;
		margin: 6px 0 0;
		font-size: 12px;
		line-height: 1.5;
	}
	.status .dot {
		display: inline-flex;
		align-items: center;
		height: 18px;
	}
	.status .good {
		color: var(--good);
	}
	.status .bad {
		color: var(--bad);
	}
	.status .muted,
	.when {
		color: var(--faint);
	}
	.when {
		margin-left: 8px;
		white-space: nowrap;
	}
	.unreported {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.unreported li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 10px;
		padding: 8px 0;
		border-top: 1px solid var(--line);
		color: var(--muted);
	}
	.unreported li.gone code {
		text-decoration: line-through;
		color: var(--faint);
	}
	.example {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 10px;
		margin-top: 14px;
		padding-top: 10px;
		border-top: 1px solid var(--line);
		color: var(--muted);
	}
	.example .label {
		font-size: 13px;
		margin-right: 4px;
	}
	.save-error {
		margin: 12px 0 0;
		font-size: 13px;
		color: var(--bad);
	}
	@media (max-width: 640px) {
		.row {
			grid-template-columns: minmax(0, 1fr);
			row-gap: 4px;
		}
		.row.head {
			display: none;
		}
		.arrow {
			justify-content: flex-start;
			transform: rotate(90deg);
			width: 16px;
		}
		.status {
			grid-column: 1;
		}
	}
</style>
