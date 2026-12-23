<script lang="ts">
	/** A movie's text settings and the popup that changes them, shown two ways: `button`, the
	 *  Review page's "Text profile: {name}" button with its tags; `rows`, two facts ("Text
	 *  profile" with "Change", and "Additional allowed text"), handed to `children` for the list
	 *  they stand in.
	 *  A failed load leaves the button without a name; opening it tries again. */
	import { onMount, type Snippet } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { MovieTextSettings, TextProfileList } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import type { Fact } from '#lib/ui/FactList.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import MovieTextPopup from './MovieTextPopup.svelte';
	import { movieTags } from './movieText.ts';
	import PopupLoading from './PopupLoading.svelte';

	let {
		movieId,
		movieTitle,
		mode,
		open = $bindable(false),
		named = $bindable(undefined),
		onResorted,
		children
	}: {
		movieId: number;
		movieTitle: string;
		mode: 'button' | 'rows';
		/** Whether the popup is open (the Review page quiets its shortcuts meanwhile). */
		open?: boolean;
		/** The profile the button names: undefined while it loads, null when that failed. */
		named?: string | null;
		/** Called after the movie's run awaiting review was re-sorted. */
		onResorted?: () => void;
		/** Draws the two facts, in `rows`. */
		children?: Snippet<[Fact[]]>;
	} = $props();

	let info = $state<MovieTextSettings | null>(null);
	let list = $state<TextProfileList | null>(null);
	let error = $state<string | null>(null);

	$effect.pre(() => {
		named = info ? info.effective.name : error ? null : undefined;
	});

	const tags = $derived(info ? movieTags(info) : []);
	const label = $derived(`Text settings: ${movieTitle}`);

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
				<Badge tone="purple" testid="movie-text-tag">{tag}</Badge>
			{/each}
			<Icon name="chevron-down" size={14} />
		</Button>
	</span>
{:else}
	{@render children?.([
		{ label: 'Text profile', value: profile, testid: 'movie-text-profile' },
		{ label: 'Additional allowed text', value: extra, testid: 'movie-text-extra' }
	])}
{/if}

{#snippet profile()}
	{#if info}
		<span class="row">
			<span>{info.effective.name}</span>
			{#if info.profile_id !== null}
				<Badge tone="purple">Override</Badge>
			{:else}
				<span class="muted">Active profile</span>
			{/if}
			<TextLink
				inline
				aria-haspopup="dialog"
				aria-label="Change text settings"
				onclick={openPopup}
				data-testid="movie-text-change">Change</TextLink
			>
		</span>
	{:else}
		{@render waiting()}
	{/if}
{/snippet}

{#snippet extra()}
	{#if info}
		{info.extra_allowed.length > 0 ? info.extra_allowed.join(', ') : 'None'}
	{:else}
		{@render waiting()}
	{/if}
{/snippet}

{#snippet waiting()}<span class="muted">{error ? 'Not loaded' : 'Loading…'}</span>{/snippet}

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
		<PopupLoading {label} {error} onRetry={() => void load()} onClose={() => (open = false)} />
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
</style>
