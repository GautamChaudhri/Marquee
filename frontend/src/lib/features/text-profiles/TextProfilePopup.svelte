<script lang="ts">
	/** The text profile popup: the profiles on the left (built-in, then custom), the selected
	 *  one's rules on the right, and what can be done with it in the footer. It opens on the
	 *  active profile. A change applies at once, to runs started after it. */
	import { tick, untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { ReviewTextProfile, TextProfile, TextProfileList } from '#lib/api/types.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import ListButton from '#lib/ui/ListButton.svelte';
	import ProfilePopup from './ProfilePopup.svelte';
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
		withoutProfile,
		withSaved,
		type Draft
	} from './textProfiles.ts';

	let {
		list: profiles,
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
	const opening = untrack(() => activeOf(profiles) ?? profiles.profiles[0]);
	const firstId = opening?.id ?? null;
	/** The profile shown: a saved one by its id, or null with a new draft. */
	let selectedId = $state<number | null>(firstId);
	let draft = $state<Draft | null>(null);
	/** The name's error, shown once Save was pressed (and until the name changes). */
	let shownError = $state<string | null>(null);
	let busy = $state(false);
	let rules = $state<ProfileRules | null>(null);
	/** What failed, and why, as the popup says it; `retry` where it can be asked for again. */
	let failure = $state<{ message: string; retry?: () => void } | null>(null);
	/** What to do once unsaved changes are discarded. */
	let pending = $state<(() => void) | null>(null);
	let deleting = $state(false);
	/** The question asked once the active profile changed: apply it to the movies awaiting
	 *  review that follow it. Null when not asked (or nothing to apply it to). */
	let applying = $state<ReviewTextProfile | null>(null);

	const selected = $derived(profiles.profiles.find((p) => p.id === selectedId) ?? null);
	const dirty = $derived(!!draft && changed(draft, selected));
	const actions = $derived(footerActions(draft?.id === null ? null : selected, draft, dirty));
	/** The one main action: Save for a custom profile (once something changed), unless it can
	 *  be set active instead. A built-in has nothing to save. */
	const saves = $derived(!!draft && !actions.activate);
	/** Something is not saved yet, a new profile included. */
	const unsaved = $derived(dirty || draft?.id === null);
	const builtin = $derived(builtIns(profiles));
	const custom = $derived(customs(profiles));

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

	/** After the active profile changed: ask whether to apply it to movies awaiting review,
	 *  when there are any it would change. The change itself is made: only the count may fail. */
	async function askApply() {
		busy = true;
		failure = null;
		const result = await call(api.GET('/api/review/text-profile'));
		busy = false;
		if (!result.ok) {
			failure = {
				message: `Failed to load movies awaiting review: ${result.message}`,
				retry: () => void askApply()
			};
		} else if (result.data.count > 0) applying = result.data;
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
		toast(`Re-sorted: ${resorted} · Runs queued: ${queued}`, 'good');
		onApplied?.();
	}

	/** Say what is wrong with the name, at the field: it may be scrolled out of sight. */
	function refuseName(problem: string) {
		shownError = problem;
		errorFor = draft?.name ?? '';
		rules?.focusName();
	}

	async function save() {
		if (!draft) return;
		const problem = checkName(draft, profiles.profiles);
		if (problem) {
			refuseName(problem);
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
		if (!result?.ok) {
			busy = false;
			if (!result) return;
			if (result.status === 409) {
				// The field can be reached again only once the popup is not busy.
				await tick();
				refuseName('Name: Already in use');
			} else {
				failure = { message: `Not saved: ${result.message}` };
			}
			return;
		}
		// The answer is the profile as saved: nothing more to read, and nothing left to fail.
		onList(withSaved(profiles, result.data));
		show(result.data);
		toast('Saved', 'good');
		if (activeRules) await askApply();
		else busy = false;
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
		if (!result.ok) {
			busy = false;
			failure = { message: `Not activated: ${result.message}` };
			return;
		}
		onList(result.data);
		const now = activeOf(result.data);
		if (now) {
			show(now);
			toast(`Active text profile: ${now.name}`, 'good');
		}
		await askApply();
	}

	async function remove() {
		if (!selected) return;
		const { id } = selected;
		busy = true;
		// A 204 has no body, which call() would read as a failure: the status says it all.
		const result = await call(
			api
				.DELETE('/api/text-profiles/{profile_id}', {
					params: { path: { profile_id: id } }
				})
				.then((answer) => ({ ...answer, data: answer.response.ok ? true : undefined }))
		);
		busy = false;
		deleting = false;
		if (!result.ok) {
			failure = { message: `Not deleted: ${result.message}` };
			return;
		}
		const left = withoutProfile(profiles, id);
		onList(left);
		const next = activeOf(left);
		if (next) show(next);
	}
</script>

<ProfilePopup
	label="Text profiles"
	onClose={() => leave(onClose)}
	testid="text-profiles"
	add={{
		label: 'New profile',
		icon: 'plus',
		dashed: true,
		onclick: () => leave(() => startNew(newDraft())),
		testid: 'new-profile'
	}}
	failure={failure?.message}
	onRetry={failure?.retry}
	{busy}
>
	{#snippet list()}
		<div class="group">
			<h3>Built-in</h3>
			{#each builtin as profile (profile.id)}{@render item(profile)}{/each}
		</div>
		{#if custom.length > 0 || selectedId === null}
			<div class="group">
				<h3>Custom</h3>
				{#each custom as profile (profile.id)}{@render item(profile)}{/each}
				{#if selectedId === null && draft}
					<ListButton on aria-current="true" data-testid="draft-item"
						>{draft.name.trim() || 'New profile'}</ListButton
					>
				{/if}
			</div>
		{/if}
	{/snippet}

	<ProfileRules
		bind:this={rules}
		profile={selected}
		bind:draft
		elements={profiles.elements}
		nameError={shownError}
	/>

	{#snippet footStart()}
		{#if actions.delete}
			<Button
				variant="danger"
				onclick={() => (deleting = true)}
				disabled={busy}
				data-testid="delete-profile"
			>
				<Icon name="trash" size={14} />Delete
			</Button>
		{/if}
		<span>Applies to: New runs</span>
	{/snippet}
	{#snippet foot()}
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
		<Button onclick={() => leave(onClose)} data-testid="cancel-profiles"
			>{unsaved ? 'Cancel' : 'Close'}</Button
		>
		{#if saves}
			<Button
				variant="primary"
				onclick={save}
				disabled={!actions.save}
				{busy}
				data-testid="save-profile">Save</Button
			>
		{/if}
		{#if actions.activate}
			<Button variant="primary" onclick={activate} {busy} data-testid="activate-profile"
				>Set as active</Button
			>
		{/if}
	{/snippet}
</ProfilePopup>

{#snippet item(profile: TextProfile)}
	<ListButton
		on={profile.id === selectedId}
		aria-current={profile.id === selectedId ? 'true' : undefined}
		onclick={() => profile.id !== selectedId && leave(() => show(profile))}
		data-testid="profile-item-{profile.key}"
	>
		{profile.name}
		{#snippet end()}
			{#if profile.active}<Badge tone="gold" testid="active-badge">Active</Badge>{/if}
		{/snippet}
	</ListButton>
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
	message="Profile: {selected?.name ?? ''}"
	confirmLabel="Delete"
	tone="bad"
	{busy}
	onConfirm={remove}
	onCancel={() => (deleting = false)}
>
	{#if selected && selected.movies > 0}
		<p class="fact" data-testid="delete-overrides">
			Movies reverting to the active profile: {selected.movies}
		</p>
	{/if}
</ConfirmDialog>

<ConfirmDialog
	open={applying !== null}
	title="Apply to movies awaiting review"
	confirmLabel="Apply"
	cancelLabel="New runs only"
	{busy}
	onConfirm={apply}
	onCancel={() => (applying = null)}
>
	{#if applying}
		<div data-testid="apply-ask">
			<p class="fact">Active profile: {applying.active.name}</p>
			<p class="fact">Movies without an override: {applying.count}</p>
		</div>
	{/if}
</ConfirmDialog>

<style>
	/* A fact in a confirmation, as its own sentence is written. */
	.fact {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
		line-height: 1.5;
	}
</style>
