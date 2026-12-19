<script lang="ts">
	/** The text profile popup: the profiles on the left (built-in, then custom), the selected
	 *  one's rules on the right, and what can be done with it in the footer. It opens on the
	 *  active profile. A change applies at once, to runs started after it. */
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { TextProfile, TextProfileList } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProfileRules from './ProfileRules.svelte';
	import {
		activeOf,
		builtIns,
		changed,
		customs,
		draftOf,
		duplicateDraft,
		footerActions,
		nameError as checkName,
		newDraft,
		updateOf,
		type Draft
	} from './textProfiles.ts';

	let {
		list,
		onList,
		onClose
	}: {
		list: TextProfileList;
		/** Called with the list as it stands after any change. */
		onList: (list: TextProfileList) => void;
		onClose: () => void;
	} = $props();

	// It opens on the active profile, as the list stood when it opened.
	const opening = untrack(() => activeOf(list) ?? list.profiles[0]);
	const firstId = opening?.id ?? null;
	/** The profile shown: a saved one by its id, or null with a new draft. */
	let selectedId = $state<number | null>(firstId);
	let draft = $state<Draft | null>(null);
	/** The name's error, shown once Save was pressed (and until the name changes). */
	let shownError = $state<string | null>(null);
	let busy = $state(false);
	let failure = $state<string | null>(null);
	/** What to do once unsaved changes are discarded. */
	let pending = $state<(() => void) | null>(null);
	let deleting = $state(false);

	const selected = $derived(list.profiles.find((p) => p.id === selectedId) ?? null);
	const dirty = $derived(!!draft && changed(draft, selected));
	const actions = $derived(footerActions(draft?.id === null ? null : selected, draft, dirty));
	const builtin = $derived(builtIns(list));
	const custom = $derived(customs(list));

	function show(profile: TextProfile) {
		selectedId = profile.id;
		draft = profile.builtin ? null : draftOf(profile);
		shownError = null;
		failure = null;
	}
	if (opening) show(opening);

	/** Run `next` now, or once unsaved changes are discarded. */
	function leave(next: () => void) {
		if (dirty) pending = next;
		else next();
	}

	function discard() {
		const next = pending;
		pending = null;
		draft = selected && !selected.builtin ? draftOf(selected) : null;
		next?.();
	}

	function startNew(from: Draft) {
		selectedId = null;
		draft = from;
		shownError = null;
		failure = null;
	}

	// A name changed after an error clears it until the next Save.
	let errorFor = '';
	$effect(() => {
		const name = draft?.name ?? '';
		if (shownError && name !== errorFor) shownError = null;
	});

	async function reload(select: number | null) {
		const result = await call(api.GET('/api/text-profiles'));
		if (!result.ok) {
			failure = result.message;
			return;
		}
		onList(result.data);
		const next = result.data.profiles.find((p) => p.id === select) ?? activeOf(result.data);
		if (next) show(next);
	}

	async function save() {
		if (!draft) return;
		const problem = checkName(draft, list.profiles);
		if (problem) {
			shownError = problem;
			errorFor = draft.name;
			return;
		}
		busy = true;
		failure = null;
		const result =
			draft.id === null
				? await call(
						api.POST('/api/text-profiles', {
							body: { name: draft.name.trim(), rules: { ...draft.rules } }
						})
					)
				: selected
					? await call(
							api.PUT('/api/text-profiles/{profile_id}', {
								params: { path: { profile_id: draft.id } },
								body: updateOf(draft, selected)
							})
						)
					: null;
		busy = false;
		if (!result) return;
		if (!result.ok) {
			if (result.status === 409) {
				shownError = 'Name already in use';
				errorFor = draft.name;
			} else {
				failure = result.message;
			}
			return;
		}
		await reload(result.data.id);
		toast('Saved', 'good');
	}

	async function activate() {
		if (!selected) return;
		busy = true;
		failure = null;
		const result = await call(
			api.POST('/api/text-profiles/{profile_id}/activate', {
				params: { path: { profile_id: selected.id } }
			})
		);
		busy = false;
		if (!result.ok) {
			failure = result.message;
			return;
		}
		onList(result.data);
		const now = activeOf(result.data);
		if (now) {
			show(now);
			toast(`Active text profile: ${now.name}`, 'good');
		}
	}

	async function remove() {
		if (!selected) return;
		busy = true;
		// A 204 has no body, which call() would read as a failure: the status says it all.
		const result = await call(
			api
				.DELETE('/api/text-profiles/{profile_id}', {
					params: { path: { profile_id: selected.id } }
				})
				.then((answer) => ({ ...answer, data: answer.response.ok ? true : undefined }))
		);
		busy = false;
		deleting = false;
		if (!result.ok) {
			failure = result.message;
			return;
		}
		await reload(null);
	}
</script>

<Modal label="Text profile" maxWidth="860px" onClose={() => leave(onClose)} testid="text-profiles">
	<ModalHead label="Text profile" onClose={() => leave(onClose)} />
	<div class="body">
		<nav class="side" aria-label="Profiles">
			<div class="list" data-testid="profile-list">
				<div class="group">
					<h3 class="group-head">Built-in</h3>
					{#each builtin as profile (profile.id)}
						{@render item(profile)}
					{/each}
				</div>
				{#if custom.length > 0 || selectedId === null}
					<div class="group">
						<h3 class="group-head">Custom</h3>
						{#each custom as profile (profile.id)}
							{@render item(profile)}
						{/each}
						{#if selectedId === null && draft}
							<button type="button" class="item on" aria-current="true" data-testid="draft-item">
								<span class="item-name">{draft.name.trim() || 'New profile'}</span>
							</button>
						{/if}
					</div>
				{/if}
			</div>
			<div class="new">
				<button
					type="button"
					class="new-btn"
					onclick={() => leave(() => startNew(newDraft()))}
					data-testid="new-profile"
				>
					<Icon name="plus" size={14} />New profile
				</button>
			</div>
		</nav>

		<div class="detail">
			<ProfileRules profile={selected} bind:draft elements={list.elements} nameError={shownError} />
			{#if failure}
				<div class="failure"><Notice tone="bad" message="Not saved: {failure}" /></div>
			{/if}
		</div>
	</div>

	<footer class="foot">
		<span class="applies">Applies to: new runs</span>
		<span class="buttons">
			{#if actions.delete}
				<Button onclick={() => (deleting = true)} disabled={busy} data-testid="delete-profile">
					<Icon name="trash" size={14} />Delete
				</Button>
			{/if}
			{#if actions.duplicate && selected}
				{@const from = selected}
				<Button
					onclick={() => leave(() => startNew(duplicateDraft(from)))}
					disabled={busy}
					data-testid="duplicate-profile"
				>
					<Icon name="copy" size={14} />Duplicate
				</Button>
			{/if}
			{#if actions.save}
				<Button
					variant={draft?.id === null ? 'primary' : 'secondary'}
					onclick={save}
					{busy}
					data-testid="save-profile">Save</Button
				>
			{/if}
			{#if actions.activate}
				<Button variant="primary" onclick={activate} {busy} data-testid="activate-profile"
					>Set as active</Button
				>
			{/if}
		</span>
	</footer>
</Modal>

{#snippet item(profile: TextProfile)}
	<button
		type="button"
		class="item"
		class:on={profile.id === selectedId}
		aria-current={profile.id === selectedId ? 'true' : undefined}
		onclick={() => profile.id !== selectedId && leave(() => show(profile))}
		data-testid="profile-item-{profile.key}"
	>
		<span class="item-name">{profile.name}</span>
		{#if profile.active}<span class="active" data-testid="active-badge">Active</span>{/if}
	</button>
{/snippet}

<ConfirmDialog
	open={pending !== null}
	title="Discard changes"
	confirmLabel="Discard"
	tone="bad"
	onConfirm={discard}
	onCancel={() => (pending = null)}
/>

<ConfirmDialog
	open={deleting}
	title="Delete profile"
	message={selected?.name ?? ''}
	confirmLabel="Delete"
	tone="bad"
	{busy}
	onConfirm={remove}
	onCancel={() => (deleting = false)}
/>

<style>
	.body {
		flex: 1;
		min-height: 0;
		display: grid;
		grid-template-columns: 196px minmax(0, 1fr);
	}
	.side {
		min-height: 0;
		display: flex;
		flex-direction: column;
		border-right: 1px solid var(--line);
		background: var(--ink);
	}
	.list {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		padding: 6px 10px 10px;
	}
	.group-head {
		margin: 0;
		padding: 12px 10px 5px;
		font-size: 12px;
		font-weight: 500;
		color: var(--muted);
	}
	.item {
		width: 100%;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		min-height: 34px;
		padding: 0 10px;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--muted);
		font: inherit;
		font-size: 13.5px;
		text-align: left;
		cursor: pointer;
	}
	.item:hover {
		color: var(--text);
	}
	.item.on {
		background: var(--panel2);
		color: var(--text);
	}
	.item:focus-visible,
	.new-btn:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
	.item-name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.active {
		flex: none;
		padding: 1px 8px;
		border-radius: 999px;
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-size: 11.5px;
	}
	.new {
		flex: none;
		padding: 10px;
		border-top: 1px solid var(--line);
	}
	.new-btn {
		width: 100%;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 6px;
		min-height: 32px;
		border: 1px dashed var(--line2);
		border-radius: var(--radius-sm);
		background: none;
		color: var(--text);
		font: inherit;
		font-size: 13px;
		cursor: pointer;
	}
	.new-btn:hover {
		border-color: var(--muted);
	}
	.detail {
		min-height: 0;
		overflow-y: auto;
		padding: 18px 22px;
	}
	.failure {
		margin-top: 12px;
	}
	.foot {
		flex: none;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px;
		padding: 12px 22px;
		border-top: 1px solid var(--line);
	}
	.applies {
		font-size: 12.5px;
		color: var(--muted);
	}
	.buttons {
		margin-left: auto;
		display: inline-flex;
		flex-wrap: wrap;
		gap: 8px;
	}

	/* A phone: the profiles become one row above the rules, scrolled sideways. */
	@media (max-width: 640px) {
		.body {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: auto minmax(0, 1fr);
		}
		.side {
			flex-direction: row;
			align-items: center;
			border-right: 0;
			border-bottom: 1px solid var(--line);
		}
		.list {
			display: flex;
			gap: 4px;
			overflow-x: auto;
			overflow-y: hidden;
			padding: 8px 10px;
		}
		.group {
			display: flex;
			gap: 4px;
		}
		.group-head {
			display: none;
		}
		.item {
			width: auto;
			flex: none;
		}
		.new {
			border-top: 0;
			border-left: 1px solid var(--line);
			padding: 8px 10px;
		}
		.new-btn {
			width: 34px;
			padding: 0;
			font-size: 0;
		}
		.detail {
			padding: 16px;
		}
		.foot {
			padding: 12px 16px;
		}
	}
</style>
