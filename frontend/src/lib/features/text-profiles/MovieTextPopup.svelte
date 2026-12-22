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
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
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
	import { builtIns, customs } from './textProfiles.ts';
	import './popup.css';

	let {
		movieTitle,
		info,
		list,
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
	let failure = $state<string | null>(null);
	let pending = $state<(() => void) | null>(null);
	let editing = $state(false);

	const active = $derived(list.profiles.find((p) => p.active) ?? null);
	const shown = $derived(
		(draft.profileId === null ? active : list.profiles.find((p) => p.id === draft.profileId)) ??
			null
	);
	const dirty = $derived(movieDraftChanged(draft, info));
	const line = $derived(runLine(info.run));

	function choose(profile: TextProfile | null) {
		draft.profileId = profile?.id ?? null;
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
	}

	function removePhrase(index: number) {
		draft.phrases = draft.phrases.filter((_, i) => i !== index);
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
			failure = result.message;
			return;
		}
		const saved: MovieTextSettingsSaved = result.data;
		draft = movieDraftOf(saved);
		// Each profile counts the movies overriding with it.
		const fresh = await call(api.GET('/api/text-profiles'));
		if (fresh.ok) onList(fresh.data);
		onInfo(saved, saved.result === 'resorted');
		toast(
			saved.result === 'resorted' ? `Saved. Run ${saved.run.run_id}: Re-sorted` : 'Saved',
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
			failure = result.message;
			return;
		}
		const fresh = await call(
			api.GET('/api/movies/{movie_id}/text-settings', {
				params: { path: { movie_id: info.movie_id } }
			})
		);
		if (fresh.ok) onInfo(fresh.data, true);
		toast(`Run ${runId}: Re-sorted`, 'good');
	}

	/** Back from "Edit profiles": the list and this movie's settings as they now stand (an
	 *  override whose profile was deleted is gone). */
	async function editClosed() {
		editing = false;
		const [fresh, settings] = await Promise.all([
			call(api.GET('/api/text-profiles')),
			call(
				api.GET('/api/movies/{movie_id}/text-settings', {
					params: { path: { movie_id: info.movie_id } }
				})
			)
		]);
		if (fresh.ok) onList(fresh.data);
		if (settings.ok) {
			draft = movieDraftOf(settings.data);
			onInfo(settings.data, false);
		}
	}
</script>

{#if editing}
	<TextProfilePopup {list} {onList} onClose={() => void editClosed()} />
{:else}
	<Modal
		label="Text profile: {movieTitle}"
		maxWidth="860px"
		onClose={() => leave(onClose)}
		testid="movie-text"
	>
		<ModalHead label="Text profile: {movieTitle}" onClose={() => leave(onClose)} />
		<div class="tp-body">
			<nav class="tp-side" aria-label="Profiles">
				<div class="tp-list" data-testid="profile-list">
					<div class="tp-group">
						<h3 class="tp-group-head">No override</h3>
						<button
							type="button"
							class="tp-item"
							class:on={draft.profileId === null}
							aria-pressed={draft.profileId === null}
							onclick={() => choose(null)}
							data-testid="follow-active"
						>
							<span class="tp-item-name"
								>Active profile <span class="sub">{active?.name ?? ''}</span></span
							>
						</button>
					</div>
					<div class="tp-group">
						<h3 class="tp-group-head">Built-in</h3>
						{#each builtIns(list) as profile (profile.id)}{@render item(profile)}{/each}
					</div>
					{#if customs(list).length > 0}
						<div class="tp-group">
							<h3 class="tp-group-head">Custom</h3>
							{#each customs(list) as profile (profile.id)}{@render item(profile)}{/each}
						</div>
					{/if}
				</div>
				<div class="tp-new">
					<button
						type="button"
						class="tp-new-btn"
						onclick={() => leave(() => (editing = true))}
						data-testid="edit-profiles"
					>
						<Icon name="settings" size={14} />Edit profiles
					</button>
				</div>
			</nav>

			<div class="tp-detail">
				<ProfileRules
					profile={shown}
					elements={list.elements}
					note={draft.profileId === null ? 'Follows the active profile' : 'Override for this movie'}
				/>
			</div>
		</div>

		<section class="extra" aria-labelledby="extra-head">
			<h3 class="extra-head" id="extra-head">Additional allowed text</h3>
			<p class="extra-note">{EXTRA_NOTE}</p>
			{#if draft.phrases.length > 0}
				<ul class="chips" data-testid="phrases">
					{#each draft.phrases as phrase, index (phrase)}
						<li class="chip">
							<span>{phrase}</span>
							<button
								type="button"
								class="remove"
								aria-label="Remove {phrase}"
								onclick={() => removePhrase(index)}
							>
								<Icon name="x" size={13} />
							</button>
						</li>
					{/each}
				</ul>
			{/if}
			<div class="add">
				<input
					class="entry"
					class:invalid={!!inputError}
					type="text"
					aria-label="Text to allow"
					aria-invalid={inputError ? 'true' : undefined}
					aria-describedby={inputError ? 'phrase-error' : undefined}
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
				<p class="err" id="phrase-error" role="alert" data-testid="phrase-error">{inputError}</p>
			{/if}
			{#if failure}
				<div class="failure"><Notice tone="bad" message="Not saved: {failure}" /></div>
			{/if}
		</section>

		<footer class="tp-foot">
			<span class="tp-applies">Applies to: This movie</span>
			{#if line}
				<span class="run-line" data-testid="run-line">{line.text}</span>
				{#if line.resortable}
					<Button onclick={resort} {busy} disabled={dirty} data-testid="resort-run"
						>Re-sort run</Button
					>
				{/if}
			{/if}
			<span class="tp-buttons">
				<Button onclick={() => leave(onClose)} data-testid="cancel">Cancel</Button>
				<Button variant="primary" onclick={save} disabled={!dirty} {busy} data-testid="save"
					>Save</Button
				>
			</span>
		</footer>
	</Modal>
{/if}

{#snippet item(profile: TextProfile)}
	<button
		type="button"
		class="tp-item"
		class:on={profile.id === draft.profileId}
		aria-pressed={profile.id === draft.profileId}
		onclick={() => choose(profile)}
		data-testid="profile-item-{profile.key}"
	>
		<span class="tp-item-name">{profile.name}</span>
		<span class="tp-tags">
			{#if profile.active}<span class="tp-active">Active</span>{/if}
			{#if profile.id === info.profile_id}<span class="tp-override">Override</span>{/if}
		</span>
	</button>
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
		next?.();
	}}
	onCancel={() => (pending = null)}
/>

<style>
	.sub {
		color: var(--muted);
		font-size: 12.5px;
	}
	.extra {
		flex: none;
		padding: 14px 22px;
		border-top: 1px solid var(--line);
	}
	.extra-head {
		margin: 0;
		font-size: 13.5px;
		font-weight: 500;
	}
	.extra-note {
		margin: 2px 0 10px;
		font-size: 12.5px;
		color: var(--muted);
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		margin: 0 0 10px;
		padding: 0;
		list-style: none;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		max-width: 100%;
		padding: 2px 4px 2px 10px;
		border: 1px solid var(--line2);
		border-radius: 999px;
		font-size: 13px;
	}
	.chip span {
		overflow-wrap: anywhere;
	}
	.remove {
		display: grid;
		place-items: center;
		width: 24px;
		height: 24px;
		padding: 0;
		border: 0;
		border-radius: 999px;
		background: none;
		color: var(--muted);
		cursor: pointer;
	}
	.remove:hover {
		color: var(--text);
		background: var(--panel2);
	}
	.remove:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.add {
		display: flex;
		gap: 8px;
	}
	.entry {
		flex: 1;
		min-width: 0;
		height: 34px;
		padding: 0 10px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--ink);
		color: var(--text);
		font: inherit;
		font-size: 13.5px;
	}
	.entry::placeholder {
		color: var(--muted);
	}
	.entry:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.entry.invalid {
		border-color: var(--bad);
	}
	.err {
		margin: 6px 0 0;
		color: var(--bad);
		font-size: 13px;
	}
	.failure {
		margin-top: 10px;
	}
	.run-line {
		font-size: 12.5px;
		color: var(--muted);
	}
	@media (max-width: 640px) {
		.extra {
			padding: 14px 16px;
		}
	}
</style>
