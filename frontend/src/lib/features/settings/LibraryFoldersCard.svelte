<script lang="ts">
	/** The Connections tab's Library folders card: for each root folder Radarr reports, where
	 *  that folder is on the machine Marquee runs on, and what was found there. "Detect"
	 *  proposes folders and saves nothing; Save sends every row at once. When MOVIE_ROOTS in
	 *  the environment sets them, the same rows save mappings inside it on top of the
	 *  environment's pairs: each row is tagged with where its folder comes from, and Reset
	 *  puts the environment's folder back. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { LibraryFoldersInfo } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import FolderPicker from './FolderPicker.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		checkedAt,
		environmentNote,
		isDirty,
		ORIGIN_LABEL,
		originOf,
		pairsToSave,
		refusalOf,
		resetValue,
		rowsOf,
		statusLine,
		summary,
		type FolderRow
	} from './folders.ts';

	let {
		dirty = $bindable(false),
		onSaved
	}: {
		dirty?: boolean;
		/** After a save the server accepted (the setup page reads what setup still needs). */
		onSaved?: () => void;
	} = $props();

	let info = $state<LibraryFoldersInfo | null>(null);
	let rows = $state<FolderRow[]>([]);
	let removed = $state<Set<string>>(new Set());
	let loadError = $state<string | null>(null);
	let saveError = $state<string | null>(null);
	let refusal = $state<{ radarr: string; reason: string } | null>(null);
	let saving = $state(false);
	let detecting = $state(false);
	let detected = $state<string | null>(null);

	const fromEnvironment = $derived(info?.source === 'environment');
	const ignored = $derived(fromEnvironment ? (info?.ignored ?? []) : []);
	const kept = $derived(
		[...(info?.unreported ?? []), ...ignored].filter((pair) => !removed.has(pair.radarr))
	);
	const pickerStart = $derived(fromEnvironment ? info?.movie_roots[0] : undefined);
	const refusedRow = $derived(
		refusal && rows.some((row) => row.radarr === refusal?.radarr) ? refusal.radarr : null
	);

	$effect(() => {
		dirty = isDirty(rows, removed.size);
	});

	function take(answer: LibraryFoldersInfo) {
		info = answer;
		rows = rowsOf(answer);
		removed = new Set();
		refusal = null;
	}

	function toggle(radarr: string) {
		removed = removed.has(radarr)
			? new Set([...removed].filter((one) => one !== radarr))
			: new Set([...removed, radarr]);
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
		refusal = null;
		const sent = pairsToSave(rows, kept, fromEnvironment);
		const result = await call(api.PUT('/api/library-folders', { body: { pairs: sent } }));
		saving = false;
		if (!result.ok) {
			// Under the environment a row's number in the message is not its place on the
			// card, so the reason is shown on the row or mapping it names.
			refusal = fromEnvironment ? refusalOf(result.message, sent) : null;
			if (!refusal) saveError = result.message;
			return;
		}
		take(result.data);
		detected = null;
		toast('Library folders: Saved');
		onSaved?.();
	}

	function revert() {
		if (info) take(info);
		saveError = null;
		refusal = null;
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
		{#if info}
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
			<p class="note" data-testid="folders-env">
				Location: set by MOVIE_ROOTS in the environment. Mappings: editable inside it.
			</p>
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
					{@const origin = fromEnvironment ? originOf(row) : null}
					{@const envNote = fromEnvironment ? environmentNote(row) : null}
					<div class="row" data-testid="folder-row">
						<code class="radarr" data-testid="folder-radarr">{row.radarr}</code>
						<span class="arrow" aria-hidden="true"><Icon name="arrow-right" size={16} /></span>
						<span class="local">
							<span class="field">
								<FolderPicker
									bind:value={rows[index].local}
									label="Folder in Marquee for {row.radarr}"
									disabled={saving}
									start={pickerStart}
									testid="folder-picker"
								/>
							</span>
							{#if fromEnvironment}
								<!-- Always there under the environment, so every field ends at one line. -->
								<span class="origin" class:empty={!origin}>
									{#if origin}
										<Badge tone={origin === 'page' ? 'info' : 'neutral'} testid="folder-origin"
											>{ORIGIN_LABEL[origin]}</Badge
										>
										{#if origin === 'page'}
											<Button
												disabled={saving}
												onclick={() => (rows[index].local = resetValue(row))}
												data-testid="folder-reset">Reset</Button
											>
										{/if}
									{/if}
								</span>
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
						{#if envNote}
							<p class="aside" data-testid="folder-environment">{envNote}</p>
						{/if}
						{#if refusedRow === row.radarr && refusal}
							<p class="refusal" role="alert" data-testid="folder-refusal">{refusal.reason}</p>
						{/if}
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
						<span class="end">
							{#if gone}
								<Button onclick={() => toggle(pair.radarr)}>Keep</Button>
							{:else}
								<Button onclick={() => toggle(pair.radarr)} data-testid="folders-remove"
									>Remove</Button
								>
							{/if}
						</span>
						{#if !refusedRow && refusal?.radarr === pair.radarr}
							<p class="refusal" role="alert" data-testid="folder-refusal">{refusal.reason}</p>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#if ignored.length > 0}
			<h3>Not used: outside MOVIE_ROOTS</h3>
			<ul class="unreported" data-testid="folders-ignored">
				{#each ignored as pair (pair.radarr)}
					{@const gone = removed.has(pair.radarr)}
					<li class:gone>
						<code>{pair.radarr}</code>
						<Icon name="arrow-right" size={14} />
						<code>{pair.local}</code>
						<span class="end">
							{#if gone}
								<Button onclick={() => toggle(pair.radarr)}>Keep</Button>
							{:else}
								<Button onclick={() => toggle(pair.radarr)} data-testid="folders-ignored-remove"
									>Remove</Button
								>
							{/if}
						</span>
						{#if !refusedRow && refusal?.radarr === pair.radarr}
							<p class="refusal" role="alert" data-testid="folder-refusal">{refusal.reason}</p>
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
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 10px;
		min-width: 0;
	}
	.field {
		flex: 1 1 240px;
		min-width: 0;
	}
	.origin {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		min-width: 148px;
	}
	.aside,
	.refusal {
		grid-column: 3;
		margin: 2px 0 0 16px;
		font-size: 12px;
		line-height: 1.5;
	}
	.aside {
		color: var(--faint);
		overflow-wrap: anywhere;
	}
	.refusal {
		color: var(--bad);
	}
	.unreported .refusal {
		flex-basis: 100%;
		margin: 0;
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
		.origin {
			min-width: 0;
		}
		.origin.empty {
			display: none;
		}
		.arrow {
			justify-content: flex-start;
			transform: rotate(90deg);
			width: 16px;
		}
		.status,
		.aside,
		.refusal {
			grid-column: 1;
		}
	}
</style>
