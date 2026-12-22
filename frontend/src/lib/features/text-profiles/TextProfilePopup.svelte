<script lang="ts">
	/** The text profile popup: the profiles on the left (built-in, then custom), the selected
	 *  one's rules on the right, and what can be done with it in the footer. It opens on the
	 *  active profile. A change applies at once, to runs started after it. */
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { ReviewTextProfile, TextProfile, TextProfileList } from '#lib/api/types.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import './popup.css';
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
		sameRules,
		updateOf,
		type Draft
	} from './textProfiles.ts';

	let {
		list,
		onList,
		onClose,
		onApplied
	}: {
		list: TextProfileList;
		/** Called with the list as it stands after any change. */
		onList: (list: TextProfileList) => void;
		onClose: () => void;
		/** Called after the active profile was applied to movies awaiting review. */
		onApplied?: () => void;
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
	/** The question asked once the active profile changed: apply it to the movies awaiting
	 *  review that follow it. Null when not asked (or nothing to apply it to). */
	let applying = $state<ReviewTextProfile | null>(null);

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

	/** After the active profile changed: ask whether to apply it to movies awaiting review,
	 *  when there are any it would change. */
	async function askApply() {
		const result = await call(api.GET('/api/review/text-profile'));
		if (result.ok && result.data.count > 0) applying = result.data;
	}

	async function apply() {
		busy = true;
		if (!(await mayRun())) {
			busy = false;
			applying = null;
			return;
		}
		const result = await call(api.POST('/api/review/text-profile/apply'));
		busy = false;
		applying = null;
		if (!result.ok) {
			toast(`Not applied: ${result.message}`, 'bad');
			return;
		}
		const { resorted, queued } = result.data;
		toast(`Re-sorted: ${resorted} · Queued to run: ${queued}`, 'good');
		onApplied?.();
	}

	async function save() {
		if (!draft) return;
		const problem = checkName(draft, list.profiles);
		if (problem) {
			shownError = problem;
			errorFor = draft.name;
			return;
		}
		// Saving the active profile's rules changes what the active profile means.
		const activeRules =
			!!selected?.active && draft.id !== null && !sameRules(draft.rules, selected.rules);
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
		if (activeRules) await askApply();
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
			await askApply();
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
	<div class="tp-body">
		<nav class="tp-side" aria-label="Profiles">
			<div class="tp-list" data-testid="profile-list">
				<div class="tp-group">
					<h3 class="tp-group-head">Built-in</h3>
					{#each builtin as profile (profile.id)}
						{@render item(profile)}
					{/each}
				</div>
				{#if custom.length > 0 || selectedId === null}
					<div class="tp-group">
						<h3 class="tp-group-head">Custom</h3>
						{#each custom as profile (profile.id)}
							{@render item(profile)}
						{/each}
						{#if selectedId === null && draft}
							<button type="button" class="tp-item on" aria-current="true" data-testid="draft-item">
								<span class="tp-item-name">{draft.name.trim() || 'New profile'}</span>
							</button>
						{/if}
					</div>
				{/if}
			</div>
			<div class="tp-new">
				<button
					type="button"
					class="tp-new-btn"
					onclick={() => leave(() => startNew(newDraft()))}
					data-testid="new-profile"
				>
					<Icon name="plus" size={14} />New profile
				</button>
			</div>
		</nav>

		<div class="tp-detail">
			<ProfileRules profile={selected} bind:draft elements={list.elements} nameError={shownError} />
			{#if failure}
				<div class="tp-failure"><Notice tone="bad" message="Not saved: {failure}" /></div>
			{/if}
		</div>
	</div>

	<footer class="tp-foot">
		<span class="tp-applies">Applies to: New runs</span>
		<span class="tp-buttons">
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
				<Button variant="primary" onclick={save} {busy} data-testid="save-profile">Save</Button>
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
		class="tp-item"
		class:on={profile.id === selectedId}
		aria-current={profile.id === selectedId ? 'true' : undefined}
		onclick={() => profile.id !== selectedId && leave(() => show(profile))}
		data-testid="profile-item-{profile.key}"
	>
		<span class="tp-item-name">{profile.name}</span>
		{#if profile.active}<span class="tp-active" data-testid="active-badge">Active</span>{/if}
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
>
	{#if selected && selected.movies > 0}
		<p class="ask-line" data-testid="delete-overrides">
			Movies overriding with it: {selected.movies}
		</p>
	{/if}
</ConfirmDialog>

<ConfirmDialog
	open={applying !== null}
	title="Apply to movies awaiting review"
	confirmLabel="Apply to {applying?.count ?? 0} movies"
	cancelLabel="New runs only"
	{busy}
	onConfirm={apply}
	onCancel={() => (applying = null)}
>
	{#if applying}
		<div data-testid="apply-ask">
			<p class="ask-line">Active profile: {applying.active.name}</p>
			<p class="ask-line">Movies awaiting review with no override: {applying.count}</p>
			<p class="ask-note">Movies with an override keep their profile.</p>
		</div>
	{/if}
</ConfirmDialog>
