<script lang="ts">
	import { tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, call } from '#lib/api/client.ts';
	import type {
		FeedbackEvent,
		FeedbackRequest,
		FeedbackResult,
		Movie,
		RunDetail
	} from '#lib/api/types.ts';
	import AnswerResult from '#lib/features/review/AnswerResult.svelte';
	import EventHistory from '#lib/features/review/EventHistory.svelte';
	import Lightbox from '#lib/features/review/Lightbox.svelte';
	import {
		AnswerKeys,
		answerable,
		closeups,
		differsFromEngine,
		groupIntoCards,
		initialRanking,
		initialShown,
		rejectAnswer,
		useAnswer,
		withKey,
		worthRetrying,
		type Answer,
		type Closeup,
		type Ranking,
		type Shown
	} from '#lib/features/review/panel.ts';
	import PreviewCard from '#lib/features/review/PreviewCard.svelte';
	import RankPanel from '#lib/features/review/RankPanel.svelte';
	import RejectedSections from '#lib/features/review/RejectedSections.svelte';
	import MovieTextSettings from '#lib/features/text-profiles/MovieTextSettings.svelte';
	import {
		initialPreview,
		sectionsOf,
		tabFrom,
		withTab,
		type Tab
	} from '#lib/features/review/rejected.ts';
	import {
		nextRun,
		rankConfirmation,
		rejectConfirmation,
		replaceConfirmation,
		runMeta,
		undoneLine
	} from '#lib/features/review/review.ts';
	import CandidateGrid from '#lib/features/runs/CandidateGrid.svelte';
	import { formatDuration, formatWhen } from '#lib/format.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import {
		providerLabel,
		reportLine,
		sourceCounts,
		type ProviderReport
	} from '#lib/features/review/source.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Chip from '#lib/ui/Chip.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import Tabs from '#lib/ui/Tabs.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { randomUuid } from '#lib/uuid.ts';

	const runId = $derived(Number(page.params.runId));

	let run = $state<RunDetail | null>(null);
	let runError = $state<string | null>(null);
	/** There is no such run: trying again would not find one. */
	let notFound = $state(false);
	let movie = $state<Movie | null>(null);
	/** The movie's latest completed run: undefined while it is read. */
	let latest = $state<number | null | undefined>(undefined);
	let events = $state<FeedbackEvent[] | null>(null);
	let eventsError = $state<string | null>(null);

	const cards = $derived(run ? groupIntoCards(run.candidates) : []);
	let shown = $state<Shown>({});
	let ranking = $state<Ranking>({ order: [], hated: [] });
	/** The owner saved their ranking: it is locked, and sent with the poster they use. */
	let rankingSaved = $state(false);
	/** A design of the ranking is picked up: the keys are the drag's. */
	let dragging = $state(false);
	/** The design open in the popup, by its card's key. */
	let opened = $state<string | null>(null);
	/** A poster shown large from the preview. */
	let closeup = $state<{ items: Closeup[]; start: number; title: string } | null>(null);

	// ── The preview and the tabs ─────────────────────────────────────────

	/** The poster the preview shows, by candidate id. */
	let previewId = $state<number | null>(null);
	let previewBox = $state<HTMLDivElement | null>(null);
	let noticesBox = $state<HTMLDivElement | null>(null);
	let afterBox = $state<HTMLDivElement | null>(null);
	const previewed = $derived(run?.candidates.find((c) => c.id === previewId) ?? null);
	const previewedCard = $derived(
		previewId === null ? undefined : cards.find((c) => c.variants.some((v) => v.id === previewId))
	);
	const previewedPosition = $derived.by(() => {
		const card = cards.find((c) => c.variants.some((v) => v.id === previewId));
		const index = card ? ranking.order.indexOf(card.key) : -1;
		return index < 0 ? null : index + 1;
	});
	const unsaved = $derived(!rankingSaved && differsFromEngine(ranking, cards));
	/** The source picked in the filter; null shows every source. */
	let source = $state<string | null>(null);
	const sources = $derived(run ? sourceCounts(run.candidates) : []);
	/** The sources a run left out (not asked, or failed), each with why. */
	const leftOut = $derived(
		Object.entries((run?.providers ?? {}) as Record<string, ProviderReport>)
			.filter(([, report]) => report.state !== 'asked')
			.map(([name, report]) => reportLine(name, report))
	);
	const matches = (c: { provider?: string | null }) => source === null || c.provider === source;
	const allSections = $derived(run ? sectionsOf(run) : []);
	const sections = $derived(
		allSections
			.map((section) => ({ ...section, candidates: section.candidates.filter(matches) }))
			.filter((section) => section.candidates.length > 0)
	);
	/** The Ranked tab's count: its designs, which are its cards (a stack counts once). */
	const rankedTotal = $derived(cards.length);
	const rejectedTotal = $derived(sections.reduce((sum, s) => sum + s.candidates.length, 0));
	const tab = $derived(tabFrom(page.url.searchParams, run === null || rankedTotal > 0));

	async function setTab(next: Tab) {
		if (next === tab) return;
		await goto(withTab(page.url, next), { reset: false });
	}

	/** Preview a poster; a click on a narrow screen brings the preview into view. */
	function preview(candidateId: number, clicked = false) {
		previewId = candidateId;
		if (clicked && window.matchMedia('(max-width: 720px)').matches) bring(previewBox, 'start');
	}

	function bring(box: HTMLElement | null, block: ScrollLogicalPosition) {
		const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		box?.scrollIntoView({ block, behavior: still ? 'auto' : 'smooth' });
	}

	const readOnly = $derived.by(() => {
		if (!run) return null;
		if (run.masked) return 'Read-only: Blind evaluation run';
		if (run.state !== 'completed') return 'Read-only: Run not completed';
		if (latest !== undefined && latest !== run.id) {
			return latest === null
				? 'Read-only: No completed run'
				: 'Read-only: Not the latest completed run';
		}
		if (cards.length === 0) return 'Read-only: No ranked posters';
		return null;
	});

	async function loadRun(id: number) {
		runError = null;
		const result = await call(api.GET('/api/runs/{run_id}', { params: { path: { run_id: id } } }));
		if (id !== runId) return;
		if (!result.ok) {
			if (result.status === 404) notFound = true;
			else runError = result.message;
			return;
		}
		run = result.data;
		previewId = initialPreview(result.data);
		const fresh = groupIntoCards(result.data.candidates);
		shown = initialShown(fresh);
		ranking = initialRanking(fresh);
		rankingSaved = false;
		// An answer that failed was made of what stood here before.
		failure = null;
		opened = null;
		await Promise.all([loadMovie(result.data.movie_id, id), loadLatest(result.data.movie_id, id)]);
	}

	async function loadMovie(movieId: number, id: number) {
		const result = await call(
			api.GET('/api/movies/{movie_id}', { params: { path: { movie_id: movieId } } })
		);
		if (id !== runId) return;
		if (result.ok) movie = result.data;
	}

	async function loadLatest(movieId: number, id: number) {
		const result = await call(
			api.GET('/api/runs', {
				params: { query: { movie_id: movieId, state: 'completed', page_size: 1 } }
			})
		);
		if (id !== runId) return;
		latest = result.ok ? (result.data.items[0]?.id ?? null) : undefined;
	}

	async function loadEvents(id: number) {
		eventsError = null;
		const result = await call(
			api.GET('/api/runs/{run_id}/feedback', { params: { path: { run_id: id } } })
		);
		if (id !== runId) return;
		if (result.ok) events = result.data.items;
		else eventsError = result.message;
	}

	$effect(() => {
		const id = runId;
		run = null;
		runError = null;
		notFound = false;
		dragging = false;
		opened = null;
		closeup = null;
		confirming = null;
		previewId = null;
		movie = null;
		latest = undefined;
		events = null;
		sending = null;
		answer = null;
		failure = null;
		undoBusy = false;
		undoError = null;
		historyBusy = null;
		historyNote = null;
		nextNote = null;
		rerunBusy = false;
		rerunError = null;
		if (!Number.isInteger(id) || id < 1) {
			notFound = true;
			return;
		}
		void loadRun(id);
		void loadEvents(id);
	});

	/** Bring what came of a press into view, once, when it comes: on a phone the preview's
	 *  words stand between the buttons and what is said under them, and a popup or a key can be
	 *  used from anywhere. */
	async function reveal(place: 'after' | 'notices') {
		await tick();
		bring(place === 'after' ? afterBox : noticesBox, 'nearest');
	}

	// ── Rerun ────────────────────────────────────────────────────────────

	let rerunBusy = $state(false);
	let rerunError = $state<string | null>(null);
	/** Whether the movie's text profile popup is open (the shortcuts wait meanwhile). */
	let textOpen = $state(false);

	/** Queue a run of this movie (or find the one already queued or running) and go back to
	 *  the review list, which leaves the movie out until its run finishes. */
	async function rerunThis() {
		if (!run) return;
		// The movie the button was pressed for, whichever run is open by the time it is queued.
		const { id, movie_id } = run;
		rerunBusy = true;
		rerunError = null;
		if (!(await mayRun())) {
			if (id === runId) rerunBusy = false;
			return;
		}
		const result = await call(
			api.POST('/api/movies/{movie_id}/run', { params: { path: { movie_id } } })
		);
		if (id !== runId) return;
		if (!result.ok) {
			rerunBusy = false;
			rerunError = result.message;
			return;
		}
		await goto('/review');
	}

	// ── Answers ──────────────────────────────────────────────────────────

	const keys = new AnswerKeys(randomUuid);
	let sending = $state<string | null>(null);
	let answer = $state<{
		result: FeedbackResult;
		status: number;
		undone: FeedbackResult | null;
	} | null>(null);
	let failure = $state<{ message: string; retry: Answer | null } | null>(null);
	let confirming = $state<{
		title: string;
		message: string;
		label: string;
		tone: 'good' | 'bad';
		answer: Answer;
	} | null>(null);

	/** Send an answer for the run it was made on. The next run may be open when the reply
	 *  comes: what it says is then about a run that is no longer here, and is left out. */
	async function send(next: Answer, retry = false) {
		const id = runId;
		confirming = null;
		failure = null;
		sending = next.action;
		// `deploy` has a default in the API, so the generated type calls it required; "None of
		// these" sends none (decision 2), and the API ignores it for a reject anyway.
		const body = withKey(next, keys.keyFor(next, retry)) as FeedbackRequest;
		const result = await call(
			api.POST('/api/runs/{run_id}/feedback', { params: { path: { run_id: id } }, body })
		);
		if (result.ok) void refreshPendingReviews();
		if (id !== runId) return;
		sending = null;
		if (result.ok) {
			keys.settled();
			rankingSaved = false;
			answer = {
				result: result.data,
				status: result.status,
				undone: null
			};
			// What was said about the answer before this one is over.
			undoError = null;
			historyNote = null;
			nextNote = null;
			void loadEvents(id);
			void reveal('after');
			return;
		}
		const again = worthRetrying(result.status);
		if (!again) keys.settled();
		failure = { message: result.message, retry: again ? next : null };
		void reveal('after');
	}

	/** Send now, or ask first when the decision says to. */
	function ask(
		next: Answer,
		confirmation: { title: string; message: string; label: string; tone: 'good' | 'bad' } | null
	) {
		if (!confirmation) {
			void send(next);
			return;
		}
		confirming = { ...confirmation, answer: next };
	}

	/** "Use this poster", from the preview or from a design's popup: the plain choice, or
	 *  with a saved ranking that ranking with the chosen poster first. */
	function useThis(candidateId: number) {
		const used = useAnswer(cards, shown, candidateId, rankingSaved ? ranking : null);
		shown = used.shown;
		previewId = candidateId;
		if (used.answer.action === 'rank') {
			ask(used.answer, {
				title: 'Use this poster and the saved ranking?',
				message: rankConfirmation({
					// Not known to be missing is there.
					replaces: movie === null || movie.poster !== null,
					disliked: used.answer.hated?.length ?? 0,
					moved: used.moved
				}),
				label: 'Use this poster',
				tone: 'good'
			});
			return;
		}
		// Until the movie is read its poster may be the owner's own, so that is asked about.
		const message = replaceConfirmation(true, movie ? movie.poster_origin : 'library');
		ask(
			used.answer,
			message
				? { title: 'Replace your poster?', message, label: 'Use this poster', tone: 'good' }
				: null
		);
	}

	/** Open the saved ranking again. An answer that failed with it is no longer the one to
	 *  send, so its "Try again" goes too. */
	function editRanking() {
		rankingSaved = false;
		if (failure?.retry?.action === 'rank') failure = null;
	}

	/** Open a design's popup, which belongs to the Ranked tab. That tab is shown first: a popup
	 *  in a hidden panel is not seen and cannot take the focus. */
	async function openDesign(key: string) {
		const id = runId;
		await setTab('ranked');
		await tick();
		if (id === runId) opened = key;
	}

	function dislikeAll() {
		ask(rejectAnswer(cards, shown), {
			title: 'Dislike all designs?',
			message: rejectConfirmation(),
			label: 'Dislike all',
			tone: 'bad'
		});
	}

	/** Where a card stands in the owner's ranking or disliked designs, as its title says it. */
	function designTitle(key: string): string {
		const hatedAt = ranking.hated.indexOf(key);
		return hatedAt >= 0
			? `Disliked design ${hatedAt + 1}`
			: `Design ${ranking.order.indexOf(key) + 1}`;
	}

	/** The magnifier on the preview: the poster's design, or the one removed poster. */
	function zoom(candidateId: number) {
		const card = cards.find((c) => c.variants.some((v) => v.id === candidateId));
		if (card) {
			closeup = { items: closeups(card), start: candidateId, title: designTitle(card.key) };
			return;
		}
		const one = run?.candidates.find((c) => c.id === candidateId);
		const src = one ? (one.large_image_url ?? one.image_url) : null;
		if (!one || !src) return;
		closeup = {
			items: [{ id: one.id, src, score: one.final_score ?? null, place: 1, of: 1 }],
			start: one.id,
			title: 'Rejected poster'
		};
	}

	// ── Undo and Next ────────────────────────────────────────────────────

	let undoBusy = $state(false);
	let undoError = $state<string | null>(null);
	let historyBusy = $state<number | null>(null);
	let historyNote = $state<string | null>(null);
	let historyCanRestore = $state(false);
	let nextBusy = $state(false);
	/** Why the next or previous run was not opened. */
	let nextNote = $state<{ tone: 'info' | 'bad'; message: string } | null>(null);
	let shortcutsOpen = $state(false);

	async function revoke(eventId: number) {
		return call(
			api.POST('/api/feedback/{event_id}/revoke', { params: { path: { event_id: eventId } } })
		);
	}

	async function undoAnswer() {
		if (!answer) return;
		const id = runId;
		const eventId = answer.result.event.id;
		undoBusy = true;
		undoError = null;
		const result = await revoke(eventId);
		if (result.ok) void refreshPendingReviews();
		if (id !== runId) return;
		undoBusy = false;
		// A newer answer may have taken this one's place meanwhile.
		const same = answer?.result.event.id === eventId;
		if (!result.ok) {
			if (same) undoError = result.message;
			return;
		}
		if (answer && same) answer.undone = result.data;
		void loadEvents(id);
	}

	async function undoEvent(event: FeedbackEvent) {
		const id = runId;
		historyBusy = event.id;
		historyNote = null;
		const result = await revoke(event.id);
		if (result.ok) void refreshPendingReviews();
		if (id !== runId) return;
		historyBusy = null;
		if (!result.ok) {
			toast(`Not undone: ${result.message}`, 'bad');
			return;
		}
		historyNote = undoneLine(event.id);
		historyCanRestore = event.action !== 'reject' && event.action !== 'remove';
		if (answer?.result.event.id === event.id) {
			answer.undone = result.data;
			undoError = null;
		}
		void loadEvents(id);
	}

	const NO_OTHERS = { tone: 'info', message: 'No other runs awaiting review' } as const;

	function notStepped(note: { tone: 'info' | 'bad'; message: string }) {
		nextNote = note;
		if (!answer) void reveal('notices');
	}

	async function stepQueue(direction: 1 | -1) {
		const id = runId;
		nextBusy = true;
		nextNote = null;
		const result = await call(api.GET('/api/review'));
		nextBusy = false;
		// Another page was opened meanwhile: it is not left again.
		if (id !== runId) return;
		if (!result.ok) {
			notStepped({ tone: 'bad', message: `Failed to load: ${result.message}` });
			return;
		}
		const items = result.data.items;
		if (direction === 1) {
			const idx = items.findIndex((item) => item.run_id === runId);
			const next = idx >= 0 ? (items[idx + 1] ?? items[0]) : nextRun(items, runId);
			if (next && next.run_id !== runId) await goto(`/review/${next.run_id}`);
			else notStepped(NO_OTHERS);
		} else {
			const idx = items.findIndex((item) => item.run_id === runId);
			const prev =
				idx > 0
					? items[idx - 1]
					: items.length > 1
						? items[items.length - 1]
						: nextRun(items, runId);
			if (prev && prev.run_id !== runId) await goto(`/review/${prev.run_id}`);
			else notStepped(NO_OTHERS);
		}
	}

	async function goNext() {
		await stepQueue(1);
	}

	function stepDesign(delta: -1 | 1) {
		if (!cards.length) return;
		const orderedIds = ranking.order
			.map((key) => cards.find((c) => c.key === key))
			.filter((c): c is (typeof cards)[number] => c !== undefined)
			.map((c) => shown[c.key] ?? c.variants[0]!.id);
		if (!orderedIds.length) return;
		const current = previewId !== null ? orderedIds.indexOf(previewId) : -1;
		const nextIdx = current < 0 ? 0 : (current + delta + orderedIds.length) % orderedIds.length;
		preview(orderedIds[nextIdx]!, false);
	}

	/** Where a key is the reader's own: text they type, a list they choose from, and what
	 *  moves by its own keys (tabs, a group of options, a popup). */
	const OWN_KEYS =
		'input, textarea, select, [contenteditable]:not([contenteditable="false"]), dialog, ' +
		'[role="dialog"], [role="tablist"], [role="radiogroup"], [role="listbox"], [role="menu"]';
	/** What Enter and Space press while it has the focus; every other key passes it by. */
	const PRESSED = 'button, a, summary, [role="button"], [role="switch"]';

	function isTaken(e: KeyboardEvent): boolean {
		if (!(e.target instanceof Element)) return false;
		if (e.target.closest(OWN_KEYS)) return true;
		return (e.key === 'Enter' || e.key === ' ') && e.target.closest(PRESSED) !== null;
	}

	/** One press is one answer: a focused button or link is not pressed again while Enter or
	 *  Space is held down. Heard before the popups, which keep their keys to themselves. */
	function onRepeat(e: KeyboardEvent) {
		if (!e.repeat || (e.key !== 'Enter' && e.key !== ' ')) return;
		if (e.target instanceof Element && e.target.closest(PRESSED)) e.preventDefault();
	}

	function onKeydown(e: KeyboardEvent) {
		// Something on the page has taken the key already.
		if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
		// A key held down counts once, but for the arrows.
		if (e.repeat && !e.key.startsWith('Arrow')) return;
		if (opened !== null || closeup !== null || confirming !== null || textOpen || dragging) return;
		if (isTaken(e)) return;
		if (e.key === '?') {
			e.preventDefault();
			shortcutsOpen = !shortcutsOpen;
			return;
		}
		if (e.key === 'Escape' && shortcutsOpen) {
			shortcutsOpen = false;
			return;
		}
		if (!run) return;
		if (e.key === 'ArrowRight' && tab === 'ranked') {
			e.preventDefault();
			stepDesign(1);
		} else if (e.key === 'ArrowLeft' && tab === 'ranked') {
			e.preventDefault();
			stepDesign(-1);
		} else if (e.key === ' ' && previewed) {
			e.preventDefault();
			zoom(previewed.id);
		} else if (
			e.key === 'Enter' &&
			!readOnly &&
			sending === null &&
			previewed &&
			previewed.group === 'ranked' &&
			answerable(previewed)
		) {
			e.preventDefault();
			useThis(previewed.id);
		} else if (e.key === 'n' && !nextBusy) {
			e.preventDefault();
			void stepQueue(1);
		} else if (e.key === 'p' && !nextBusy) {
			e.preventDefault();
			void stepQueue(-1);
		}
	}
</script>

<svelte:window onkeydowncapture={onRepeat} onkeydown={onKeydown} />

<svelte:head>
	<title>{movie ? `Review ${movie.title} · Marquee` : 'Review · Marquee'}</title>
</svelte:head>

<PageHeader
	title={run ? (movie?.title ?? `Run ${run.id}`) : null}
	href={movie ? `/movies/${movie.id}` : undefined}
	back={{ href: '/review', label: 'Review' }}
>
	{#if run}
		{#if movie?.year}<span>{movie.year}</span>{/if}
		<span data-testid="review-run-meta">
			{runMeta(
				run,
				formatWhen(run.started_at),
				run.finished_at ? formatDuration(run.started_at, run.finished_at) : null
			)}
		</span>
	{/if}
	{#snippet actions()}
		{#if run}
			{#key run.movie_id}
				<MovieTextSettings
					mode="button"
					movieId={run.movie_id}
					movieTitle={movie?.title ?? 'Movie'}
					bind:open={textOpen}
					onResorted={() => {
						void loadRun(runId);
						void loadEvents(runId);
					}}
				/>
			{/key}
			<Button onclick={rerunThis} busy={rerunBusy} data-testid="rerun-movie">
				{#if !rerunBusy}<Icon name="refresh" size={14} />{/if}
				Rerun
			</Button>
			<Button
				icon="keyboard"
				aria-label="Keyboard shortcuts"
				aria-expanded={shortcutsOpen}
				title="Keyboard shortcuts (?)"
				onclick={() => (shortcutsOpen = !shortcutsOpen)}
				data-testid="shortcuts-toggle"
			/>
		{/if}
	{/snippet}
</PageHeader>

{#if notFound}
	<Notice tone="bad" message="Run not found" />
{:else if runError}
	<Notice tone="bad" message="Failed to load: {runError}" onRetry={() => void loadRun(runId)} />
{:else if !run}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#if shortcutsOpen || rerunError || readOnly || (nextNote && !answer)}
		<div class="notices" bind:this={noticesBox}>
			{#if shortcutsOpen}
				<p
					class="shortcuts"
					role="region"
					aria-label="Keyboard shortcuts"
					data-testid="shortcuts-legend"
				>
					<span><kbd>←</kbd>/<kbd>→</kbd> Previous or next design</span>
					<span><kbd>Space</kbd> Zoom</span>
					<span><kbd>Enter</kbd> Use this poster</span>
					<span><kbd>n</kbd>/<kbd>p</kbd> Next or previous run</span>
					<span><kbd>?</kbd> Show or hide shortcuts</span>
				</p>
			{/if}
			{#if rerunError}<Notice tone="bad" message="Not queued: {rerunError}" />{/if}
			{#if readOnly}
				<Notice message={readOnly} testid="read-only">
					{#snippet action()}
						{#if latest && latest !== run?.id}
							<TextLink inline href="/review/{latest}">Latest run: {latest}</TextLink>
						{/if}
					{/snippet}
				</Notice>
			{/if}
			{#if nextNote && !answer}
				<Notice tone={nextNote.tone} message={nextNote.message} testid="next-note" />
			{/if}
		</div>
	{/if}

	<div bind:this={previewBox}>
		<PreviewCard
			runId={run.id}
			candidate={previewed}
			position={previewedPosition}
			deployed={movie?.poster ?? null}
			onShow={(id) => preview(id, true)}
			onZoom={zoom}
			actions={readOnly ? undefined : actionRow}
		/>
	</div>

	{#if failure || answer}
		<div class="after" bind:this={afterBox}>
			{#if failure}
				{@const retry = failure.retry}
				<Notice
					tone="bad"
					message="Not recorded: {failure.message}"
					onRetry={retry ? () => void send(retry, true) : undefined}
				/>
			{/if}
			{#if answer}
				<AnswerResult
					result={answer.result}
					status={answer.status}
					movieId={run.movie_id}
					undone={answer.undone}
					{undoBusy}
					{undoError}
					{nextBusy}
					{nextNote}
					onUndo={undoAnswer}
					onNext={goNext}
					onDeployEnd={() => run && void loadMovie(run.movie_id, run.id)}
				/>
			{/if}
		</div>
	{/if}

	<div class="bar">
		{#if sources.length > 1 || leftOut.length > 0}
			<div class="sources" data-testid="source-filter">
				{#if sources.length > 1}
					<div class="chips" role="group" aria-label="Source">
						<Chip on={source === null} onclick={() => (source = null)} testid="source-all"
							>All sources</Chip
						>
						{#each sources as item (item.provider)}
							<Chip
								on={source === item.provider}
								count={item.count}
								onclick={() => (source = source === item.provider ? null : item.provider)}
								testid="source-{item.provider}">{providerLabel(item.provider)}</Chip
							>
						{/each}
					</div>
				{/if}
				{#if leftOut.length > 0}
					<Note testid="source-left-out">{leftOut.join(' · ')}</Note>
				{/if}
			</div>
		{/if}
		<Tabs
			tabs={[
				{ key: 'ranked', label: 'Ranked', count: rankedTotal },
				{ key: 'rejected', label: 'Rejected', count: rejectedTotal }
			]}
			active={tab}
			label="Run posters"
			idPrefix="run-tabs"
			onChange={(next) => void setTab(next)}
		/>
	</div>

	<div
		role="tabpanel"
		id="run-tabs-panel-ranked"
		aria-labelledby="run-tabs-tab-ranked"
		hidden={tab !== 'ranked'}
		data-testid="ranked-panel"
	>
		{#if !readOnly}
			<RankPanel
				runId={run.id}
				{cards}
				bind:shown
				bind:ranking
				bind:opened
				bind:dragging
				disabled={sending !== null}
				saved={rankingSaved}
				answered={answer !== null}
				previewed={previewId}
				{source}
				onUse={useThis}
				onPreview={(id) => preview(id, true)}
				onSave={() => (rankingSaved = true)}
				onEdit={editRanking}
			/>
		{:else if cards.length > 0}
			<CandidateGrid
				candidates={run.candidates.filter(matches)}
				selected={previewId}
				onSelect={(id) => preview(id, true)}
			/>
		{/if}
	</div>

	<div
		role="tabpanel"
		id="run-tabs-panel-rejected"
		aria-labelledby="run-tabs-tab-rejected"
		hidden={tab !== 'rejected'}
		data-testid="rejected-panel"
	>
		{#if sections.length > 0}
			<RejectedSections
				{sections}
				selected={previewId}
				onSelect={(id, clicked) => preview(id, clicked)}
			/>
		{:else}
			<Notice
				message={source === null
					? 'No rejected posters'
					: `No rejected posters from ${providerLabel(source)}`}
			/>
		{/if}
	</div>

	<!-- Below both panels: the answers are the run's, whichever tab is open. -->
	{#if eventsError}
		<div class="history">
			<Notice tone="bad" message="Failed to load answers: {eventsError}" />
		</div>
	{:else if events && events.length > 0}
		<div class="history">
			<Card labelledby="previous-answers">
				<CardHead id="previous-answers" title="Previous answers" />
				{#if historyNote}
					<p class="note" role="status">
						{historyNote}
						{#if historyCanRestore}
							<TextLink inline href="/movies/{run.movie_id}">View poster history</TextLink>
						{/if}
					</p>
				{/if}
				<EventHistory {events} busyId={historyBusy} onUndo={undoEvent} />
			</Card>
		</div>
	{/if}
{/if}

{#snippet actionRow()}
	{@const canUse = previewed?.group === 'ranked'}
	<div class="act">
		{#if previewed && canUse}
			{@const chosenId = previewed.id}
			<Button
				variant="good"
				busy={sending !== null && sending !== 'reject'}
				disabled={sending !== null || !answerable(previewed)}
				title={answerable(previewed) ? undefined : 'File not downloaded'}
				onclick={() => useThis(chosenId)}
				data-testid="use-poster">Use this poster</Button
			>
		{/if}
		{#if previewedCard && previewedCard.variants.length > 1}
			{@const key = previewedCard.key}
			<Button onclick={() => void openDesign(key)} data-testid="see-variants"
				>View variants ({previewedCard.variants.length})</Button
			>
		{/if}
		<span class="end">
			<Button
				variant="danger"
				busy={sending === 'reject'}
				disabled={sending !== null || cards.length === 0}
				onclick={dislikeAll}>Dislike all</Button
			>
		</span>
	</div>
	{#if unsaved}
		<div class="unsaved">
			<Note testid="ranking-note">Unsaved ranking changes are not sent.</Note>
		</div>
	{/if}
{/snippet}

{#if closeup}
	<Lightbox
		items={closeup.items}
		start={closeup.start}
		title={closeup.title}
		onClose={() => (closeup = null)}
	/>
{/if}

<ConfirmDialog
	open={confirming !== null}
	title={confirming?.title ?? ''}
	message={confirming?.message ?? ''}
	confirmLabel={confirming?.label ?? 'Confirm'}
	tone={confirming?.tone ?? 'gold'}
	onConfirm={() => confirming && send(confirming.answer)}
	onCancel={() => (confirming = null)}
/>

<style>
	.notices,
	.after {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		scroll-margin: calc(var(--header-h) + var(--space-12)) 0 var(--space-12);
	}
	.notices {
		margin-bottom: var(--space-16);
	}
	.after {
		margin-top: var(--space-16);
	}
	.shortcuts {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6) var(--space-16);
		margin: 0;
		padding: var(--space-12) 14px;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel);
		color: var(--muted);
		font-size: var(--fs-note);
	}
	kbd {
		padding: 1px 5px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-xs);
		background: var(--panel2);
		color: var(--text);
		font-family: var(--font-mono);
		font-size: var(--fs-label);
	}
	/* The posters below: which source, and which of the two lists. */
	.bar {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-16);
		margin: var(--space-24) 0 var(--space-16);
	}
	.sources {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8);
	}
	[role='tabpanel'] {
		min-width: 0;
	}
	.history {
		margin-top: var(--space-24);
	}
	.note {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.act {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8);
	}
	/* Far from "Use this poster", so neither is pressed for the other. */
	.act .end {
		margin-left: auto;
	}
	.unsaved {
		margin-top: var(--space-8);
	}
</style>
