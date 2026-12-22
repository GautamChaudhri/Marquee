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
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import FolderPicker from './FolderPicker.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		detectedLine,
		environmentNote,
		fullText,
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
		heading = 'h2',
		quietSave = false,
		dirty = $bindable(false),
		onSaved
	}: {
		heading?: 'h2' | 'h3';
		/** Another button on the page is the gold one. */
		quietSave?: boolean;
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

	const subheading = $derived(heading === 'h2' ? 'h3' : 'h4');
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
		detected = detectedLine(proposed, missed, answer.complete);
	}

	onMount(() => {
		void load();
	});
</script>

{#snippet detectButton()}
	<Button
		busy={detecting}
		disabled={!info?.roots || info.roots.length === 0}
		onclick={detect}
		data-testid="folders-detect">Detect</Button
	>
{/snippet}

{#snippet savedPairs(pairs: LibraryFoldersInfo['ignored'], testid: string, removeId: string)}
	<ul data-testid={testid}>
		{#each pairs as pair (pair.radarr)}
			{@const gone = removed.has(pair.radarr)}
			<li class:gone>
				<code>{pair.radarr}</code>
				<span class="arrow" aria-hidden="true"><Icon name="arrow-right" size={14} /></span>
				<code>{pair.local}</code>
				<span class="end">
					<Button
						size="sm"
						onclick={() => toggle(pair.radarr)}
						data-testid={gone ? undefined : removeId}>{gone ? 'Keep' : 'Remove'}</Button
					>
				</span>
				{#if !refusedRow && refusal?.radarr === pair.radarr}
					<p class="refusal" role="alert" data-testid="folder-refusal">{refusal.reason}</p>
				{/if}
			</li>
		{/each}
	</ul>
{/snippet}

<Card labelledby="folders-title" testid="library-folders">
	<CardHead
		title="Library folders"
		id="folders-title"
		as={heading}
		actions={info ? detectButton : undefined}
	>
		{#if info && summary(info)}
			<span data-testid="folders-summary">{summary(info)}</span>
		{/if}
	</CardHead>

	{#if loadError}
		<Notice plain tone="bad" message="Failed to load: {loadError}" onRetry={load} />
	{:else if !info}
		<Notice plain tone="loading" message="Loading…" />
	{:else}
		{#if fromEnvironment || info.radarr_note || detected}
			<div class="notes">
				{#if fromEnvironment}
					<Note testid="folders-env">
						Source: MOVIE_ROOTS (environment) · Allowed folders: Inside MOVIE_ROOTS
					</Note>
				{/if}
				{#if info.radarr_note}
					<Note testid="folders-radarr-note">{info.radarr_note}</Note>
				{/if}
				{#if detected}<Note live testid="folders-detected">{detected}</Note>{/if}
			</div>
		{/if}

		{#if rows.length === 0}
			<Notice
				plain
				message={info.roots ? 'Root folders in Radarr: None' : 'Saved library folders: None'}
			/>
		{:else}
			<div class="box">
				<div class="map head" aria-hidden="true">
					<span>Folder in Radarr</span>
					<span></span>
					<span>Folder in Marquee</span>
					<span>Movie folders</span>
				</div>
				{#each rows as row, index (row.radarr)}
					{@const line = statusLine(row.root, info.in_container)}
					{@const changed = row.local.trim() !== row.saved}
					{@const origin = fromEnvironment ? originOf(row) : null}
					{@const refused = refusedRow === row.radarr && refusal !== null}
					{@const envNote = fromEnvironment ? environmentNote(row) : null}
					<div class="map" data-testid="folder-row">
						<code data-testid="folder-radarr">{row.radarr}</code>
						<span class="arrow" aria-hidden="true"><Icon name="arrow-right" size={16} /></span>
						<div class="local">
							<FolderPicker
								bind:value={rows[index].local}
								label="Folder in Marquee for {row.radarr}"
								disabled={saving}
								start={pickerStart}
								refusal={refused ? `folder-refusal-${index}` : undefined}
								testid="folder-picker"
							/>
							{#if origin}
								<div class="origin">
									<Badge tone={origin === 'page' ? 'info' : 'neutral'} testid="folder-origin"
										>{ORIGIN_LABEL[origin]}</Badge
									>
									{#if envNote}<Note testid="folder-environment">{envNote}</Note>{/if}
									{#if origin === 'page'}
										<Button
											size="sm"
											disabled={saving}
											onclick={() => (rows[index].local = resetValue(row))}
											data-testid="folder-reset">Reset</Button
										>
									{/if}
								</div>
							{/if}
							{#if refused}
								<p
									class="refusal"
									id="folder-refusal-{index}"
									role="alert"
									data-testid="folder-refusal"
								>
									{refusal?.reason}
								</p>
							{/if}
						</div>
						<p class="status {changed ? 'muted' : line.tone}" data-testid="folder-status">
							{#if changed}
								Unsaved · Checked on save
							{:else}
								<span class="dot"
									><StatusDot tone={line.tone} inline quiet label={fullText(line)} /></span
								>
								<span>
									{#if line.lead}<span class="lead">{line.lead}</span>{/if}
									{line.text}
								</span>
							{/if}
						</p>
					</div>
				{/each}
			</div>
		{/if}

		{#if info.unreported.length > 0}
			<div class="group"><GroupHeading as={subheading} title="Not reported by Radarr" /></div>
			{@render savedPairs(info.unreported, 'folders-unreported', 'folders-remove')}
		{/if}

		{#if ignored.length > 0}
			<div class="group">
				<GroupHeading as={subheading} title="Not used: Outside MOVIE_ROOTS" />
			</div>
			{@render savedPairs(ignored, 'folders-ignored', 'folders-ignored-remove')}
		{/if}

		{#if info.example}
			<Row label="Example" testid="folders-example">
				<span class="example">
					<code>{info.example.radarr}</code>
					<span class="arrow" aria-hidden="true"><Icon name="arrow-right" size={14} /></span>
					{#if info.example.local}<code>{info.example.local}</code>
					{:else}<span>Not covered by a library folder</span>{/if}
				</span>
			</Row>
		{/if}

		{#if saveError}
			<Notice plain tone="bad" message={saveError} testid="folders-error" />
		{/if}
		<SaveFooter
			{dirty}
			{saving}
			note="Applies to: Next sync, run, and deploy"
			quiet={quietSave}
			onSave={save}
			onRevert={revert}
		/>
	{/if}
</Card>

<style>
	.notes {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		padding-bottom: var(--space-12);
	}
	/* The columns give way by the card's own width: it is narrower on the setup page. */
	.box {
		container: folders / inline-size;
	}
	.map {
		display: grid;
		grid-template-columns: minmax(130px, 1fr) 18px minmax(190px, 1.4fr) minmax(170px, 1.1fr);
		align-items: center;
		gap: var(--space-6) 14px;
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	.map.head {
		min-height: 0;
		padding-top: 0;
		border-top: 0;
		color: var(--faint);
		font-size: var(--fs-label);
	}
	.arrow {
		display: inline-flex;
		color: var(--gold-copy);
	}
	.local {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
		min-width: 0;
	}
	.origin {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-6) var(--space-12);
		min-height: var(--control-h-sm);
	}
	.refusal {
		margin: 0;
		color: var(--bad);
		font-size: var(--fs-note);
	}
	/* The dot keeps to the first line of its text, however the text wraps. */
	.status {
		position: relative;
		display: flex;
		gap: 7px;
		margin: 0;
		font-size: var(--fs-note);
		line-height: 1.5;
	}
	.status .dot {
		display: inline-flex;
		align-items: center;
		height: 1lh;
	}
	.good {
		color: var(--muted);
	}
	.bad {
		color: var(--bad);
	}
	.muted {
		color: var(--faint);
	}
	.group {
		margin: var(--space-12) 0 var(--space-6);
	}
	ul {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-6) var(--space-12);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		color: var(--muted);
	}
	li + li {
		border-top: 1px solid var(--line);
	}
	li .end {
		margin-left: auto;
	}
	li .refusal {
		flex-basis: 100%;
	}
	.gone code {
		color: var(--faint);
		text-decoration: line-through;
	}
	.example {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-12);
		color: var(--muted);
	}
	/* The column's heading says it. The headings are hidden from a screen reader, so there the
	   words stay. */
	@container folders (width > 600px) {
		.lead {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
	}
	@container folders (width <= 600px) {
		.map {
			grid-template-columns: minmax(0, 1fr);
			padding: var(--space-12) 0;
		}
		.map.head {
			display: none;
		}
		.map .arrow {
			width: 16px;
			transform: rotate(90deg);
		}
	}
</style>
