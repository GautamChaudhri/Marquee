<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Exemplar, FeedbackResult, TasteStatus } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Chip from '#lib/ui/Chip.svelte';
	import FactList from '#lib/ui/FactList.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import SearchField from '#lib/ui/SearchField.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import PosterTile from './PosterTile.svelte';
	import StopLearning from './StopLearning.svelte';
	import {
		filterCount,
		filterFor,
		filterQuery,
		POSTER_FILTERS,
		type PosterFilter
	} from './posters';
	import { exemplarFacts } from './taste';

	/** Every poster the profile learns from, searched by title and filtered by one chip, in a
	 *  grid that loads more as it scrolls. A poster selected shows a panel beside the grid. It
	 *  opens on "In use", or on a poster (`selected`) and that poster's own chip when it is no
	 *  longer in use; `filter` chooses another chip to open on. */
	let {
		counts,
		filter: startFilter = null,
		selected: startSelected = null,
		onChanged = () => {},
		onClose
	}: {
		counts: TasteStatus['exemplars'];
		filter?: PosterFilter | null;
		selected?: Exemplar | null;
		/** A poster was removed: the page reads its counts and poster row again. */
		onChanged?: () => void;
		onClose: () => void;
	} = $props();

	const PAGE_SIZE = 48;
	const WAIT_MS = 250;

	// svelte-ignore state_referenced_locally
	let filter = $state<PosterFilter>(
		startFilter ?? (startSelected ? filterFor(startSelected.state) : 'active')
	);
	// svelte-ignore state_referenced_locally
	let picked = $state<Exemplar | null>(startSelected);
	let typed = $state('');
	let q = $state('');
	let items = $state<Exemplar[] | null>(null);
	let total = $state(0);
	let pages = $state(0);
	let loading = $state(false);
	let error = $state<string | null>(null);
	let fromAnswers = $state<number | null>(null);
	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	const more = $derived(items !== null && items.length < total);

	function onInput() {
		clearTimeout(timer);
		timer = setTimeout(() => (q = typed.trim()), WAIT_MS);
	}

	async function load(first: boolean) {
		if (!first && loading) return;
		const mine = first ? ++generation : generation;
		const page = first ? 1 : pages + 1;
		loading = true;
		error = null;
		const result = await call(
			api.GET('/api/taste/exemplars', {
				params: {
					query: {
						...filterQuery(filter),
						...(q ? { q } : {}),
						page,
						page_size: PAGE_SIZE
					}
				}
			})
		);
		// An answer for an older search or chip is dropped.
		if (mine !== generation) return;
		loading = false;
		if (!result.ok) {
			error = result.message;
			return;
		}
		pages = page;
		total = result.data.total;
		items = first ? result.data.items : [...(items ?? []), ...result.data.items];
	}

	$effect(() => {
		void filter;
		void q;
		items = null;
		void load(true);
	});

	// The one chip count the status does not have.
	onMount(async () => {
		const result = await call(
			api.GET('/api/taste/exemplars', { params: { query: { source: 'feedback', page_size: 1 } } })
		);
		if (result.ok) fromAnswers = result.data.total;
	});

	function chipCount(key: PosterFilter): number | null {
		return key === 'feedback' ? fromAnswers : filterCount(key, counts);
	}

	/** A chip that counts nothing is hidden, unless it is the one selected. */
	const chips = $derived(
		POSTER_FILTERS.map((chip) => ({ ...chip, n: chipCount(chip.key) })).filter(
			(chip) => chip.n !== 0 || chip.key === filter
		)
	);
	const facts = $derived(picked ? exemplarFacts(picked) : null);

	// The answer a poster came from, found through its movie's answers.
	let answerRun = $state<{ exemplar: number; run: number | null } | null>(null);
	$effect(() => {
		const exemplar = picked;
		if (!exemplar || exemplar.source !== 'feedback' || exemplar.event_id == null) return;
		void (async () => {
			const result = await call(
				api.GET('/api/feedback', {
					params: { query: { movie_id: exemplar.movie_id, page_size: 200 } }
				})
			);
			if (!result.ok || picked?.id !== exemplar.id) return;
			const event = result.data.items.find((item) => item.id === exemplar.event_id);
			answerRun = { exemplar: exemplar.id, run: event?.run_id ?? null };
		})();
	});
	const seeAnswer = $derived(
		picked && answerRun?.exemplar === picked.id && answerRun.run !== null
			? `/review/${answerRun.run}`
			: null
	);

	/** A removal was recorded: the grid shows it, the panel too while it is still on that
	 *  poster, and the page reads again. */
	function removed(result: FeedbackResult) {
		const ended = new Map(result.exemplars.ended.map((row) => [row.id, row]));
		if (picked) picked = ended.get(picked.id) ?? picked;
		items = items?.map((row) => ended.get(row.id) ?? row) ?? null;
		onChanged();
	}

	onDestroy(() => clearTimeout(timer));
</script>

<Modal label="Training posters" {onClose} maxWidth="1120px" flush testid="posters-dialog">
	{#snippet head()}<ModalHead label="Training posters" term="exemplars" {onClose} />{/snippet}
	<div class="tools">
		<div class="search">
			<SearchField
				size="sm"
				label="Search by title"
				maxlength={100}
				bind:value={typed}
				oninput={onInput}
				data-testid="poster-search"
			/>
		</div>
		<div class="chips" role="group" aria-label="Filter">
			{#each chips as chip (chip.key)}
				<Chip
					small
					on={filter === chip.key}
					count={chip.n}
					onclick={() => (filter = chip.key)}
					testid="chip-{chip.key}">{chip.label}</Chip
				>
			{/each}
		</div>
	</div>

	<div class="panes" class:picked={picked !== null}>
		<div class="scroll">
			{#if error && items === null}
				<Notice plain tone="bad" message="Failed to load: {error}" onRetry={() => load(true)} />
			{:else if items === null}
				<Notice plain tone="loading" message="Loading…" />
			{:else if items.length === 0}
				<Notice plain message={q || filter !== 'active' ? 'No matches' : 'No training posters'} />
			{:else}
				<ul class="grid" data-testid="exemplars" aria-busy={loading}>
					{#each items as exemplar (exemplar.id)}
						<li>
							<PosterTile
								{exemplar}
								selected={picked?.id === exemplar.id}
								onclick={() => (picked = picked?.id === exemplar.id ? null : exemplar)}
							/>
						</li>
					{/each}
				</ul>
				{#if error}
					<Notice plain tone="bad" message="Failed to load more: {error}" />
				{/if}
				{#if more}
					<LoadMore busy={loading} paused={error !== null} onMore={() => load(false)} />
				{/if}
			{/if}
		</div>

		{#if picked && facts}
			{#key picked.id}
				<aside class="side" aria-label="Selected poster" data-testid="poster-detail">
					<img
						src="{picked.image_url}?width=320"
						alt="Poster of {picked.title}"
						width="320"
						height="480"
					/>
					<div class="about">
						<div class="name">
							{picked.title}
							{#if picked.year}<span class="year">{picked.year}</span>{/if}
						</div>
						{#if picked.polarity === 'negative'}<span><Badge tone="bad">Disliked</Badge></span>{/if}
						<FactList
							testid="poster-facts"
							facts={[
								{ label: 'Learned from', value: facts.source, testid: 'poster-source' },
								{ label: 'Status', value: facts.status, testid: 'poster-status' }
							]}
						/>
						<div class="links">
							<TextLink href="/movies/{picked.movie_id}">Open movie</TextLink>
							{#if seeAnswer}<TextLink href={seeAnswer}>View in Review</TextLink>{/if}
						</div>
						<details>
							<summary>Details</summary>
							{#snippet hash()}<span title={picked?.sha256}>{picked?.sha256.slice(0, 12)}</span
								>{/snippet}
							<FactList
								facts={[
									{ label: 'Weight', value: picked.weight.toFixed(2) },
									{ label: 'Hash', value: hash, mono: true }
								]}
							/>
						</details>
						<div class="removal">
							<StopLearning
								exemplar={{ id: picked.id, title: picked.title, state: picked.state }}
								onRemoved={removed}
							/>
						</div>
					</div>
				</aside>
			{/key}
		{/if}
	</div>
</Modal>

<style>
	.tools {
		flex: none;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-16);
		padding: var(--space-12) var(--modal-pad);
		border-bottom: 1px solid var(--line);
	}
	.search {
		width: 220px;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8);
	}
	/* One height whatever the search finds, so the popup does not jump as the owner types. */
	.panes {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		min-height: 0;
		height: min(680px, calc(100dvh - 190px));
		flex: 0 1 auto;
	}
	.panes.picked {
		grid-template-columns: minmax(0, 1fr) 260px;
	}
	.scroll {
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
		padding: var(--space-16) var(--modal-pad) var(--space-20);
	}
	.grid {
		list-style: none;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(112px, 1fr));
		gap: var(--space-20) var(--space-16);
		margin: 0;
		padding: var(--space-4);
	}
	li {
		min-width: 0;
	}
	.side {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
		padding: var(--space-16) var(--space-20) var(--space-20);
		border-left: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	.side img {
		flex: none;
		width: 100%;
		height: auto;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.about {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		min-width: 0;
	}
	.name {
		font-size: var(--fs-card);
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.year {
		margin-left: var(--space-4);
		color: var(--muted);
		font-weight: 400;
	}
	.links {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8) var(--space-16);
	}
	summary {
		width: max-content;
		color: var(--gold-copy);
		cursor: pointer;
	}
	details[open] summary {
		margin-bottom: var(--space-8);
	}
	/* What removes stands apart from what opens. */
	.removal {
		padding-top: var(--space-12);
		border-top: 1px solid var(--line);
	}
	@media (max-width: 720px) {
		.panes.picked {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: minmax(0, 1fr) auto;
		}
		.search {
			width: 100%;
		}
		/* Under the grid, the poster is small and its facts stand beside it. */
		.side {
			display: grid;
			grid-template-columns: 96px minmax(0, 1fr);
			align-items: start;
			max-height: 45dvh;
			border-top: 1px solid var(--line);
			border-left: 0;
		}
	}
</style>
