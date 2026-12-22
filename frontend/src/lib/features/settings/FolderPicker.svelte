<script lang="ts">
	/** A path field that helps find a folder on the machine Marquee runs on: typing lists
	 *  the matching folders in the folder typed so far, choosing one descends into it, and
	 *  the folder button opens the same listing in a popup. What is typed is kept as typed. */
	import { api, call } from '#lib/api/client.ts';
	import type { FilesystemListing } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import { LISTING_ERRORS, matching, pickerQuery } from './folders.ts';

	let {
		value = $bindable(''),
		label,
		disabled = false,
		testid,
		start = '/',
		refusal
	}: {
		value?: string;
		label: string;
		disabled?: boolean;
		testid?: string;
		/** Where the popup opens when the field holds no path. */
		start?: string;
		/** The id of the page's own error about the path, while it shows one. */
		refusal?: string;
	} = $props();

	const uid = $props.id();
	const id = `folder-picker-${uid}`;
	const MAX_SHOWN = 12;

	type Child = FilesystemListing['children'][number];

	let options = $state<Child[]>([]);
	let open = $state(false);
	let active = $state(-1);
	let problem = $state<string | null>(null);
	let asked = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	let browsing = $state(false);
	let listing = $state<FilesystemListing | null>(null);
	let loading = $state(false);

	async function list(path: string): Promise<FilesystemListing | null> {
		const result = await call(api.GET('/api/filesystem', { params: { query: { path } } }));
		return result.ok ? result.data : null;
	}

	/** List the folder being typed in, and keep the names that start as typed. */
	async function suggest(typed: string) {
		const query = pickerQuery(typed);
		const mine = ++asked;
		if (!query) {
			options = [];
			open = false;
			problem = typed.trim() ? LISTING_ERRORS.not_absolute : null;
			return;
		}
		const found = await list(query.folder);
		if (mine !== asked) return;
		if (!found || found.error) {
			options = [];
			open = false;
			problem = found?.error ? LISTING_ERRORS[found.error] : null;
			return;
		}
		problem = null;
		options = matching(found.children, query.prefix).slice(0, MAX_SHOWN);
		active = -1;
		open = options.length > 0;
	}

	function typed(event: Event) {
		value = (event.currentTarget as HTMLInputElement).value;
		clearTimeout(timer);
		timer = setTimeout(() => void suggest(value), 150);
	}

	function choose(child: Child) {
		value = child.path;
		void suggest(`${child.path}/`);
	}

	function keydown(event: KeyboardEvent) {
		if (event.key === 'ArrowDown' && options.length > 0) {
			event.preventDefault();
			open = true;
			active = (active + 1) % options.length;
		} else if (event.key === 'ArrowUp' && options.length > 0) {
			event.preventDefault();
			open = true;
			active = active <= 0 ? options.length - 1 : active - 1;
		} else if (event.key === 'Enter' && open && active >= 0) {
			event.preventDefault();
			choose(options[active]);
		} else if (event.key === 'Escape' && open) {
			event.preventDefault();
			event.stopPropagation();
			open = false;
		}
	}

	async function browseTo(path: string) {
		loading = true;
		listing = await list(path);
		loading = false;
	}

	function startBrowsing() {
		open = false;
		browsing = true;
		void browseTo(value.trim().startsWith('/') ? value.trim() : start);
	}

	function useListed() {
		if (listing && !listing.error) value = listing.path;
		browsing = false;
		open = false;
	}
</script>

<div class="picker" data-testid={testid}>
	<div class="entry">
		<div class="field">
			<TextField
				mono
				{id}
				role="combobox"
				aria-label={label}
				aria-autocomplete="list"
				aria-expanded={open}
				aria-controls="{id}-list"
				aria-activedescendant={open && active >= 0 ? `${id}-${active}` : undefined}
				autocomplete="off"
				spellcheck="false"
				placeholder="/path/to/movies"
				width="100%"
				invalid={problem !== null || refusal !== undefined}
				aria-describedby={[problem ? `${id}-problem` : null, refusal].filter(Boolean).join(' ') ||
					undefined}
				{disabled}
				{value}
				oninput={typed}
				onkeydown={keydown}
				onfocus={() => value.trim() && void suggest(value)}
				onblur={() => setTimeout(() => (open = false), 120)}
				data-testid="folder-input"
			/>
			{#if open}
				<ul class="options" id="{id}-list" role="listbox" aria-label="Folders">
					{#each options as option, index (option.path)}
						<li
							id="{id}-{index}"
							role="option"
							aria-selected={index === active}
							class:active={index === active}
							onmousedown={(event) => {
								event.preventDefault();
								choose(option);
							}}
							data-testid="folder-option"
						>
							<Icon name="folder" size={14} />
							<span>{option.name}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
		<Button
			icon="folder"
			aria-label="Browse: {label}"
			title="Browse folders"
			{disabled}
			onclick={startBrowsing}
			data-testid="folder-browse"
		/>
	</div>
	{#if problem}<p class="problem" id="{id}-problem" data-testid="folder-problem">{problem}</p>{/if}
</div>

{#if browsing}
	<Modal
		label="Select folder"
		onClose={() => (browsing = false)}
		maxWidth="560px"
		testid="folder-modal"
	>
		{#snippet head()}
			<ModalHead label="Select folder" onClose={() => (browsing = false)} />
		{/snippet}
		<div class="where">
			<Button
				icon="folder-up"
				aria-label="Up one folder"
				disabled={!listing?.parent || loading}
				onclick={() => listing?.parent && void browseTo(listing.parent)}
				data-testid="folder-up"
			/>
			<code data-testid="folder-path">{listing?.path ?? '…'}</code>
		</div>
		{#if listing?.error}
			<Notice plain tone="bad" message={LISTING_ERRORS[listing.error]} />
		{:else if listing && listing.children.length === 0}
			<Notice plain message="Folders: None" />
		{:else if listing}
			<ul class="tree" aria-label="Folders in {listing.path}">
				{#each listing.children as child (child.path)}
					<li>
						<button
							type="button"
							onclick={() => void browseTo(child.path)}
							data-testid="folder-child"
						>
							<Icon name="folder" size={14} />
							<span>{child.name}</span>
						</button>
					</li>
				{/each}
			</ul>
			{#if listing.truncated}
				<Notice plain message="Shown: First {listing.children.length}" />
			{/if}
		{/if}
		{#snippet foot()}
			<Button onclick={() => (browsing = false)}>Cancel</Button>
			<Button
				variant="primary"
				disabled={!listing || !!listing.error || loading}
				onclick={useListed}
				data-testid="folder-use">Select folder</Button
			>
		{/snippet}
	</Modal>
{/if}

<style>
	.picker {
		min-width: 0;
	}
	.entry {
		display: flex;
		gap: var(--space-8);
		min-width: 0;
	}
	.field {
		position: relative;
		flex: 1;
		min-width: 0;
	}
	.options {
		position: absolute;
		z-index: var(--z-tip);
		inset: calc(100% + var(--space-4)) 0 auto;
		max-height: 280px;
		margin: 0;
		padding: var(--space-4);
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel);
		box-shadow: var(--shadow-pop);
		list-style: none;
		overflow-y: auto;
	}
	.options li {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		padding: var(--space-6) var(--space-8);
		border-radius: var(--radius-xs);
		color: var(--text);
		font-family: var(--font-mono);
		font-size: var(--fs-note);
		cursor: pointer;
	}
	.options li :global(svg),
	.tree :global(svg) {
		flex: none;
		color: var(--faint);
	}
	.options li:hover {
		background: var(--panel2);
	}
	.options li.active {
		background: var(--switched-bg);
	}
	.problem {
		margin: var(--space-6) 0 0;
		color: var(--bad);
		font-size: var(--fs-note);
	}
	.where {
		display: flex;
		align-items: center;
		gap: var(--space-12);
		margin-bottom: var(--space-12);
	}
	.tree {
		margin: 0;
		padding: 0;
		border-top: 1px solid var(--line);
		list-style: none;
	}
	.tree button {
		display: flex;
		align-items: center;
		gap: var(--space-8);
		width: 100%;
		min-height: var(--control-h);
		padding: var(--space-6);
		border: 0;
		border-bottom: 1px solid var(--line);
		background: none;
		color: var(--text);
		font-family: var(--font-mono);
		font-size: var(--fs-note);
		text-align: left;
		cursor: pointer;
	}
	.tree button:hover {
		background: var(--panel2);
	}
	.tree button:focus-visible {
		outline-offset: -2px;
	}
</style>
