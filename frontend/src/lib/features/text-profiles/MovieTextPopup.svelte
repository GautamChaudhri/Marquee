<script lang="ts">
	/** One movie's text settings: which profile its runs use (the active one, or one it
	 *  overrides with) and its additional allowed text. The profiles' rules show read-only;
	 *  they are made and changed in the profile popup ("Edit profiles"). Save stores both
	 *  and re-sorts the movie's run awaiting review when it can. */
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type {
		MovieTextSettings,
		MovieTextSettingsSaved,
		TextProfile,
		TextProfileList
	} from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import ListButton from '#lib/ui/ListButton.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Tag from '#lib/ui/Tag.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import ProfilePopup from './ProfilePopup.svelte';
	import ProfileRules from './ProfileRules.svelte';
	import TextProfilePopup from './TextProfilePopup.svelte';
	import {
		EXTRA_NOTE,
		movieDraftChanged,
		movieDraftOf,
		PHRASE_MAX,
		PHRASE_PLACEHOLDER,
		phraseError,
		runLine,
		type MovieDraft
	} from './movieText.ts';
	import { builtIns, customs, withOverride } from './textProfiles.ts';

	let {
		movieTitle,
		info,
		list: profiles,
		onInfo,
		onList,
		onClose
	}: {
		movieTitle: string;
		info: MovieTextSettings;
		list: TextProfileList;
		/** Called with the settings as they stand after a save or a re-sort, and whether the
		 *  run was re-sorted. */
		onInfo: (info: MovieTextSettings, resorted: boolean) => void;
		onList: (list: TextProfileList) => void;
		onClose: () => void;
	} = $props();

	let draft = $state<MovieDraft>(untrack(() => movieDraftOf(info)));
	let input = $state('');
	let inputError = $state<string | null>(null);
	let busy = $state(false);
	/** What failed, and why, as the popup says it. */
	let failure = $state<string | null>(null);
	/** This movie's settings are being read again, and why the last read of them failed. */
	let reading = $state(false);
	let unread = $state<string | null>(null);
	let pending = $state<(() => void) | null>(null);
	let editing = $state(false);

	const active = $derived(profiles.profiles.find((p) => p.active) ?? null);
	const shown = $derived(
		(draft.profileId === null ? active : profiles.profiles.find((p) => p.id === draft.profileId)) ??
			null
	);
	const dirty = $derived(movieDraftChanged(draft, info));
	const line = $derived(runLine(info.run));

	function choose(profile: TextProfile | null) {
		draft.profileId = profile?.id ?? null;
		edited();
	}

	/** What failed is over once nothing is unsaved. */
	function edited() {
		if (!movieDraftChanged(draft, info)) failure = null;
	}

	function addPhrase() {
		const problem = phraseError(input, draft.phrases);
		if (problem) {
			inputError = problem;
			return;
		}
		draft.phrases = [...draft.phrases, input.trim()];
		input = '';
		inputError = null;
		edited();
	}

	function removePhrase(index: number) {
		draft.phrases = draft.phrases.filter((_, i) => i !== index);
		edited();
	}

	function leave(next: () => void) {
		if (dirty) pending = next;
		else next();
	}

	async function save() {
		busy = true;
		failure = null;
		const result = await call(
			api.PUT('/api/movies/{movie_id}/text-settings', {
				params: { path: { movie_id: info.movie_id } },
				body: { profile_id: draft.profileId, extra_allowed: [...draft.phrases] }
			})
		);
		busy = false;
		if (!result.ok) {
			failure = `Not saved: ${result.message}`;
			return;
		}
		const saved: MovieTextSettingsSaved = result.data;
		draft = movieDraftOf(saved);
		unread = null;
		// Each profile counts the movies overriding with it.
		onList(withOverride(profiles, info.profile_id, saved.profile_id));
		onInfo(saved, saved.result === 'resorted');
		toast(
			saved.result === 'resorted' ? `Saved · Run ${saved.run.run_id}: Re-sorted` : 'Saved',
			'good'
		);
	}

	async function resort() {
		const runId = info.run.run_id;
		if (runId === null || runId === undefined) return;
		busy = true;
		failure = null;
		const result = await call(
			api.POST('/api/runs/{run_id}/resort', { params: { path: { run_id: runId } } })
		);
		busy = false;
		if (!result.ok) {
			failure = `Not re-sorted: ${result.message}`;
			return;
		}
		// The run is sorted with the movie's own settings now: nothing more to read.
		const run = { run_id: runId, state: 'current', sorted_with: info.effective.name } as const;
		onInfo({ ...info, run }, true);
		toast(`Run ${runId}: Re-sorted`, 'good');
	}

	/** This movie's settings as they now stand: after "Edit profiles" the active profile may be
	 *  another, and an override whose profile was deleted is gone. The list is up to date: the
	 *  profile popup passes every change on. */
	async function read() {
		reading = true;
		unread = null;
		const settings = await call(
			api.GET('/api/movies/{movie_id}/text-settings', {
				params: { path: { movie_id: info.movie_id } }
			})
		);
		reading = false;
		if (!settings.ok) {
			unread = `Failed to load: ${settings.message}`;
			return;
		}
		draft = movieDraftOf(settings.data);
		onInfo(settings.data, false);
	}

	function editClosed() {
		editing = false;
		failure = null;
		void read();
	}

	/** An error under the field may start out of sight where the popup scrolls as one. */
	function intoView(node: HTMLElement) {
		node.scrollIntoView({ block: 'nearest' });
	}
</script>

{#if editing}
	<TextProfilePopup list={profiles} {onList} onClose={editClosed} />
{:else}
	<ProfilePopup
		label="Text settings: {movieTitle}"
		onClose={() => leave(onClose)}
		testid="movie-text"
		add={{
			label: 'Edit profiles',
			icon: 'settings',
			onclick: () => leave(() => (editing = true)),
			testid: 'edit-profiles'
		}}
		failure={failure ?? unread}
		onRetry={failure === null && unread !== null ? () => void read() : undefined}
		busy={busy || reading}
	>
		{#snippet list()}
			<div class="group">
				<h3>No override</h3>
				<ListButton
					on={draft.profileId === null}
					aria-pressed={draft.profileId === null}
					onclick={() => choose(null)}
					data-testid="follow-active">Active profile: {active?.name ?? ''}</ListButton
				>
			</div>
			<div class="group">
				<h3>Built-in</h3>
				{#each builtIns(profiles) as profile (profile.id)}{@render item(profile)}{/each}
			</div>
			{#if customs(profiles).length > 0}
				<div class="group">
					<h3>Custom</h3>
					{#each customs(profiles) as profile (profile.id)}{@render item(profile)}{/each}
				</div>
			{/if}
		{/snippet}

		<ProfileRules
			profile={shown}
			elements={profiles.elements}
			note={draft.profileId === null ? null : 'Override'}
		/>

		{#snippet below()}
			<section class="extra" aria-labelledby="extra-head">
				<h3 id="extra-head">Additional allowed text</h3>
				<Note id="extra-note">{EXTRA_NOTE}</Note>
				{#if draft.phrases.length > 0}
					<ul class="phrases" data-testid="phrases">
						{#each draft.phrases as phrase, index (phrase)}
							<li><Tag label={phrase} onRemove={() => removePhrase(index)} /></li>
						{/each}
					</ul>
				{/if}
				<div class="add">
					<TextField
						invalid={!!inputError}
						aria-label="Additional allowed text"
						aria-describedby={inputError ? 'extra-note phrase-error' : 'extra-note'}
						maxlength={PHRASE_MAX + 20}
						placeholder={PHRASE_PLACEHOLDER}
						bind:value={input}
						oninput={() => (inputError = null)}
						onkeydown={(e) => {
							if (e.key === 'Enter') {
								e.preventDefault();
								addPhrase();
							}
						}}
						data-testid="phrase-input"
					/>
					<Button onclick={addPhrase} data-testid="phrase-add">Add</Button>
				</div>
				{#if inputError}
					<p
						class="err"
						id="phrase-error"
						{@attach intoView}
						role="alert"
						data-testid="phrase-error"
					>
						{inputError}
					</p>
				{/if}
			</section>
		{/snippet}

		{#snippet footStart()}
			{#if line}
				<span data-testid="run-line">{line.text}</span>
				{#if line.resortable}
					<Button onclick={resort} {busy} disabled={dirty || reading} data-testid="resort-run"
						>Re-sort run</Button
					>
				{/if}
			{/if}
		{/snippet}
		{#snippet foot()}
			<Button onclick={() => leave(onClose)} data-testid="cancel">Cancel</Button>
			<Button variant="primary" onclick={save} disabled={!dirty} {busy} data-testid="save"
				>Save</Button
			>
		{/snippet}
	</ProfilePopup>
{/if}

{#snippet item(profile: TextProfile)}
	<ListButton
		on={profile.id === draft.profileId}
		aria-pressed={profile.id === draft.profileId}
		onclick={() => choose(profile)}
		data-testid="profile-item-{profile.key}"
	>
		{profile.name}
		{#snippet end()}
			{#if profile.active}<Badge tone="gold">Active</Badge>{/if}
			{#if profile.id === info.profile_id}<Badge tone="purple">Override</Badge>{/if}
		{/snippet}
	</ListButton>
{/snippet}

<ConfirmDialog
	open={pending !== null}
	title="Discard changes"
	confirmLabel="Discard"
	tone="bad"
	onConfirm={() => {
		const next = pending;
		pending = null;
		draft = movieDraftOf(info);
		failure = null;
		next?.();
	}}
	onCancel={() => (pending = null)}
/>

<style>
	.extra {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	h3 {
		margin: 0;
		font-size: var(--fs-control);
		font-weight: 600;
	}
	.phrases {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.phrases li {
		display: flex;
		min-width: 0;
		max-width: 100%;
	}
	.add {
		display: flex;
		gap: var(--space-8);
	}
	.err {
		margin: 0;
		color: var(--bad);
		font-size: var(--fs-note);
	}
</style>
