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
	import { LISTING_ERRORS, matching, pickerQuery } from './folders.ts';

	let {
		value = $bindable(''),
		label,
		disabled = false,
		testid,
		start = '/'
	}: {
		value?: string;
		label: string;
		disabled?: boolean;
		testid?: string;
		/** Where the popup opens when the field holds no path. */
		start?: string;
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
		<input
			type="text"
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
			{disabled}
			{value}
			oninput={typed}
			onkeydown={keydown}
			onfocus={() => value.trim() && void suggest(value)}
			onblur={() => setTimeout(() => (open = false), 120)}
			data-testid="folder-input"
		/>
		<button
			type="button"
			class="browse"
			aria-label="Browse folders for {label}"
			title="Browse folders"
			{disabled}
			onclick={startBrowsing}
			data-testid="folder-browse"
		>
			<Icon name="folder" size={16} />
		</button>
	</div>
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
	{#if problem}<p class="problem" data-testid="folder-problem">{problem}</p>{/if}
</div>

{#if browsing}
	<Modal
		label="Choose a folder"
		onClose={() => (browsing = false)}
		maxWidth="560px"
		testid="folder-modal"
	>
		<ModalHead label="Choose a folder" onClose={() => (browsing = false)} />
		<div class="body">
			<div class="where">
				<button
					type="button"
					class="up"
					disabled={!listing?.parent || loading}
					onclick={() => listing?.parent && void browseTo(listing.parent)}
					aria-label="Up one folder"
					data-testid="folder-up"
				>
					<Icon name="folder-up" size={16} />
				</button>
				<code class="path" data-testid="folder-path">{listing?.path ?? '…'}</code>
			</div>
			{#if listing?.error}
				<p class="problem">{LISTING_ERRORS[listing.error]}</p>
			{:else if listing && listing.children.length === 0}
				<p class="empty">No folders here.</p>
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
				{#if listing.truncated}<p class="empty">
						Showing the first {listing.children.length}.
					</p>{/if}
			{/if}
			<div class="actions">
				<Button onclick={() => (browsing = false)}>Cancel</Button>
				<Button
					variant="primary"
					disabled={!listing || !!listing.error || loading}
					onclick={useListed}
					data-testid="folder-use">Use this folder</Button
				>
			</div>
		</div>
	</Modal>
{/if}

<style>
	.picker {
		position: relative;
		min-width: 0;
	}
	.entry {
		display: flex;
		min-width: 0;
	}
	input {
		flex: 1;
		min-width: 0;
		height: 34px;
		padding: 0 10px;
		border-radius: var(--radius-sm) 0 0 var(--radius-sm);
		border: 1px solid var(--line2);
		border-right: 0;
		background: var(--ink);
		color: var(--text);
		font-family: var(--font-mono);
		font-size: 12px;
	}
	input:focus-visible,
	.browse:focus-visible,
	.up:focus-visible,
	.tree button:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	input:disabled {
		opacity: 0.6;
	}
	.browse {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 36px;
		height: 34px;
		border: 1px solid var(--line2);
		border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
		background: var(--panel2);
		color: var(--muted);
		cursor: pointer;
	}
	.browse:hover:not(:disabled) {
		color: var(--gold-copy);
	}
	.options {
		position: absolute;
		z-index: 20;
		left: 0;
		right: 36px;
		top: 36px;
		margin: 0;
		padding: 4px;
		list-style: none;
		background: var(--panel2);
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		max-height: 280px;
		overflow-y: auto;
	}
	.options li {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 8px;
		border-radius: var(--radius-sm);
		font-family: var(--font-mono);
		font-size: 12px;
		color: var(--text);
		cursor: pointer;
	}
	.options li :global(svg),
	.tree :global(svg) {
		color: var(--faint);
		flex: none;
	}
	.options li.active,
	.options li:hover {
		background: var(--gold-soft);
	}
	.problem {
		margin: 6px 0 0;
		font-size: 12px;
		color: var(--bad);
	}
	.body {
		display: flex;
		flex-direction: column;
		min-height: 0;
		padding: 16px 22px 22px;
	}
	.where {
		display: flex;
		align-items: center;
		gap: 10px;
		margin-bottom: 12px;
	}
	.up {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 34px;
		height: 32px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel2);
		color: var(--muted);
		cursor: pointer;
	}
	.up:disabled {
		opacity: 0.4;
		cursor: default;
	}
	.path {
		font-family: var(--font-mono);
		font-size: 12px;
		overflow-wrap: anywhere;
	}
	.tree {
		list-style: none;
		margin: 0;
		padding: 0;
		min-height: 0;
		max-height: 50vh;
		overflow-y: auto;
		border-top: 1px solid var(--line);
	}
	.tree button {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		padding: 8px 6px;
		border: 0;
		border-bottom: 1px solid var(--line);
		background: none;
		color: var(--text);
		font-family: var(--font-mono);
		font-size: 12px;
		text-align: left;
		cursor: pointer;
	}
	.tree button:hover {
		background: var(--gold-soft);
	}
	.empty {
		margin: 10px 0 0;
		font-size: 13px;
		color: var(--muted);
	}
	.actions {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 14px;
	}
</style>
