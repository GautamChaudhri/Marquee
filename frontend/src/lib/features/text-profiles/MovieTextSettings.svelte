<script lang="ts">
	/** A movie's text settings and the popup that changes them, shown two ways: `button`, the
	 *  Review page's "Text profile: {name}" button with its tags; `rows`, the movie page's two
	 *  facts ("Text profile" with "Change", and "Additional text"), to sit inside its `<dl>`.
	 *  A failed load leaves the button without a name; opening it tries again. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { MovieTextSettings, TextProfileList } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import MovieTextPopup from './MovieTextPopup.svelte';
	import { movieTags } from './movieText.ts';
	import './popup.css';

	let {
		movieId,
		movieTitle,
		mode,
		open = $bindable(false),
		onResorted
	}: {
		movieId: number;
		movieTitle: string;
		mode: 'button' | 'rows';
		/** Whether the popup is open (the Review page quiets its shortcuts meanwhile). */
		open?: boolean;
		/** Called after the movie's run awaiting review was re-sorted. */
		onResorted?: () => void;
	} = $props();

	let info = $state<MovieTextSettings | null>(null);
	let list = $state<TextProfileList | null>(null);
	let error = $state<string | null>(null);

	const tags = $derived(info ? movieTags(info) : []);
	const label = $derived(`Text profile: ${movieTitle}`);

	async function load() {
		error = null;
		const [settings, profiles] = await Promise.all([
			call(
				api.GET('/api/movies/{movie_id}/text-settings', {
					params: { path: { movie_id: movieId } }
				})
			),
			call(api.GET('/api/text-profiles'))
		]);
		if (settings.ok) info = settings.data;
		if (profiles.ok) list = profiles.data;
		if (!settings.ok) error = settings.message;
		else if (!profiles.ok) error = profiles.message;
	}

	function openPopup() {
		open = true;
		if (!info || !list) void load();
	}

	function changed(next: MovieTextSettings, resorted: boolean) {
		info = next;
		if (resorted) onResorted?.();
	}

	onMount(() => void load());
</script>

{#if mode === 'button'}
	<span class="entry">
		<Button onclick={openPopup} aria-haspopup="dialog" data-testid="movie-text-button">
			<span class="label">Text profile{info ? ':' : ''}</span>
			{#if info}<span class="name" data-testid="movie-text-name">{info.effective.name}</span>{/if}
			{#each tags as tag (tag)}
				<span class="tp-override" data-testid="movie-text-tag">{tag}</span>
			{/each}
			<Icon name="chevron-down" size={14} />
		</Button>
	</span>
{:else}
	<dt>Text profile</dt>
	<dd data-testid="movie-text-profile">
		{#if info}
			<span class="row">
				<span>{info.effective.name}</span>
				{#if info.profile_id !== null}
					<span class="tp-override">Override</span>
				{:else}
					<span class="muted">Active profile</span>
				{/if}
				<button
					type="button"
					class="change"
					aria-haspopup="dialog"
					aria-label="Change text profile"
					onclick={openPopup}
					data-testid="movie-text-change">Change</button
				>
			</span>
		{:else if error}
			<span class="muted">Not loaded</span>
		{:else}
			<span class="muted">Loading…</span>
		{/if}
	</dd>
	<dt>Additional text</dt>
	<dd data-testid="movie-text-extra">
		{#if info}
			{info.extra_allowed.length > 0 ? info.extra_allowed.join(', ') : 'None'}
		{:else}
			<span class="muted">{error ? 'Not loaded' : 'Loading…'}</span>
		{/if}
	</dd>
{/if}

{#if open}
	{#if info && list}
		<MovieTextPopup
			{movieTitle}
			{info}
			{list}
			onInfo={changed}
			onList={(next) => (list = next)}
			onClose={() => (open = false)}
		/>
	{:else}
		<Modal {label} maxWidth="860px" onClose={() => (open = false)}>
			<ModalHead {label} onClose={() => (open = false)} />
			<div class="state">
				{#if error}
					<Notice tone="bad" message="Failed to load: {error}">
						{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
					</Notice>
				{:else}
					<Notice tone="loading" message="Loading…" />
				{/if}
			</div>
		</Modal>
	{/if}
{/if}

<style>
	.label {
		color: var(--muted);
	}
	/* A long profile name is cut short rather than pushing the page sideways. */
	.entry {
		display: inline-flex;
		min-width: 0;
		max-width: 100%;
	}
	.entry :global(.btn) {
		max-width: 100%;
	}
	.name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-weight: 500;
	}
	.row {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 4px 8px;
	}
	.muted {
		color: var(--muted);
	}
	.change {
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font: inherit;
		text-decoration: underline;
		text-underline-offset: 2px;
		cursor: pointer;
	}
	.change:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 2px;
		border-radius: 2px;
	}
	.state {
		padding: 22px;
	}
</style>
