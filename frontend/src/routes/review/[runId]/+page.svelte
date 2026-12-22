<script lang="ts">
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
		runMeta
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
	import Chip from '#lib/ui/Chip.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Tabs from '#lib/ui/Tabs.svelte';
	import { randomUuid } from '#lib/uuid.ts';

	const runId = $derived(Number(page.params.runId));

	let run = $state<RunDetail | null>(null);
	let runError = $state<string | null>(null);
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
	/** The design open in the popup, by its card's key. */
	let opened = $state<string | null>(null);
	/** A poster shown large from the preview. */
	let closeup = $state<{ items: Closeup[]; start: number; title: string } | null>(null);

	// ── The preview and the tabs ─────────────────────────────────────────

	/** The poster the preview shows, by candidate id. */
	let previewId = $state<number | null>(null);
	let previewBox = $state<HTMLDivElement | null>(null);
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

	function setTab(next: Tab) {
		if (next === tab) return;
		void goto(withTab(page.url, next), { reset: false });
	}

	/** Preview a poster; a click on a narrow screen brings the preview into view. */
	function preview(candidateId: number, clicked = false) {
		previewId = candidateId;
		if (clicked && previewBox && window.matchMedia('(max-width: 720px)').matches) {
			const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
			previewBox.scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' });
		}
	}

	const readOnly = $derived.by(() => {
		if (!run) return null;
		if (run.masked) {
			return 'Blind evaluation run: read-only.';
		}
		if (run.state !== 'completed') {
			return `Run state: ${run.state.charAt(0).toUpperCase()}${run.state.slice(1)}. Only completed runs can be answered.`;
		}
		if (latest !== undefined && latest !== run.id) {
			return latest === null ? 'No completed run to review.' : 'Not the latest completed run.';
		}
		if (cards.length === 0) {
			return 'No ranked posters.';
		}
		return null;
	});

	async function loadRun(id: number) {
		runError = null;
		const result = await call(api.GET('/api/runs/{run_id}', { params: { path: { run_id: id } } }));
		if (id !== runId) return;
		if (!result.ok) {
			runError = result.status === 404 ? 'Run not found.' : result.message;
			return;
		}
		run = result.data;
		previewId = initialPreview(result.data);
		const fresh = groupIntoCards(result.data.candidates);
		shown = initialShown(fresh);
		ranking = initialRanking(fresh);
		rankingSaved = false;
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
		previewId = null;
		movie = null;
		latest = undefined;
		events = null;
		answer = null;
		failure = null;
		historyNote = null;
		nextNote = null;
		rerunBusy = false;
		rerunError = null;
		if (!Number.isInteger(id) || id < 1) {
			runError = 'Run not found.';
			return;
		}
		void loadRun(id);
		void loadEvents(id);
	});

	// ── Rerun this movie ─────────────────────────────────────────────────

	let rerunBusy = $state(false);
	let rerunError = $state<string | null>(null);
	/** Whether the movie's text profile popup is open (the shortcuts wait meanwhile). */
	let textOpen = $state(false);

	/** Queue a run of this movie (or find the one already queued or running) and go back to
	 *  the review list, which leaves the movie out until its run finishes. */
	async function rerunThis() {
		if (!run) return;
		rerunBusy = true;
		rerunError = null;
		if (!(await mayRun())) {
			rerunBusy = false;
			return;
		}
		const result = await call(
			api.POST('/api/movies/{movie_id}/run', { params: { path: { movie_id: run.movie_id } } })
		);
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
		asked: string;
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

	async function send(next: Answer, retry = false) {
		confirming = null;
		failure = null;
		sending = next.action;
		// `deploy` has a default in the API, so the generated type calls it required; "None of
		// these" sends none (decision 2), and the API ignores it for a reject anyway.
		const body = withKey(next, keys.keyFor(next, retry)) as FeedbackRequest;
		const result = await call(
			api.POST('/api/runs/{run_id}/feedback', { params: { path: { run_id: runId } }, body })
		);
		sending = null;
		if (result.ok) {
			keys.settled();
			rankingSaved = false;
			answer = {
				result: result.data,
				status: result.status,
				asked: next.action,
				undone: null
			};
			void loadEvents(runId);
			void refreshPendingReviews();
			return;
		}
		if (worthRetrying(result.status)) {
			failure = { message: result.message, retry: next };
			return;
		}
		keys.settled();
		failure = { message: result.message, retry: null };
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
			const message = rankConfirmation(
				'the poster you chose',
				used.answer.hated?.length ?? 0,
				true
			);
			ask(used.answer, {
				title: 'Use this poster with your ranking?',
				message: used.moved ? `${message} It moves to the top of your saved order.` : message,
				label: 'Use this poster',
				tone: 'good'
			});
			return;
		}
		const message = replaceConfirmation(true, movie?.poster_origin);
		ask(
			used.answer,
			message
				? { title: 'Replace your poster?', message, label: 'Use this poster', tone: 'good' }
				: null
		);
	}

	function rejectAll() {
		ask(rejectAnswer(cards, shown), {
			title: 'Reject all?',
			message: rejectConfirmation(),
			label: 'Reject all',
			tone: 'bad'
		});
	}

	/** Where a card stands in the owner's order or hate pile, as its title says it. */
	function designTitle(key: string): string {
		const hatedAt = ranking.hated.indexOf(key);
		return hatedAt >= 0
			? `Hated design ${hatedAt + 1}`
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
	let nextNote = $state<string | null>(null);
	let shortcutsOpen = $state(false);

	async function revoke(eventId: number) {
		return call(
			api.POST('/api/feedback/{event_id}/revoke', { params: { path: { event_id: eventId } } })
		);
	}

	async function undoAnswer() {
		if (!answer) return;
		undoBusy = true;
		undoError = null;
		const result = await revoke(answer.result.event.id);
		undoBusy = false;
		if (!result.ok) {
			undoError = result.message;
			return;
		}
		answer.undone = result.data;
		void loadEvents(runId);
		void refreshPendingReviews();
	}

	async function undoEvent(event: FeedbackEvent) {
		historyBusy = event.id;
		historyNote = null;
		const result = await revoke(event.id);
		historyBusy = null;
		if (!result.ok) {
			toast(result.message, 'bad');
			return;
		}
		historyNote = `Answer ${event.id} undone. Folder poster unchanged.`;
		historyCanRestore = event.action !== 'reject' && event.action !== 'remove';
		if (answer?.result.event.id === event.id) answer.undone = result.data;
		void loadEvents(runId);
		void refreshPendingReviews();
	}

	async function stepQueue(direction: 1 | -1) {
		nextBusy = true;
		nextNote = null;
		const result = await call(api.GET('/api/review'));
		nextBusy = false;
		if (!result.ok) {
			nextNote = result.message;
			return;
		}
		const items = result.data.items;
		if (direction === 1) {
			const idx = items.findIndex((item) => item.run_id === runId);
			const next = idx >= 0 ? (items[idx + 1] ?? items[0]) : nextRun(items, runId);
			if (next && next.run_id !== runId) await goto(`/review/${next.run_id}`);
			else nextNote = 'No other runs to review.';
		} else {
			const idx = items.findIndex((item) => item.run_id === runId);
			const prev =
				idx > 0
					? items[idx - 1]
					: items.length > 1
						? items[items.length - 1]
						: nextRun(items, runId);
			if (prev && prev.run_id !== runId) await goto(`/review/${prev.run_id}`);
			else nextNote = 'No other runs to review.';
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

	function isInteractiveTarget(target: EventTarget | null): boolean {
		if (!(target instanceof HTMLElement)) return false;
		const tag = target.tagName;
		if (
			tag === 'INPUT' ||
			tag === 'TEXTAREA' ||
			tag === 'SELECT' ||
			tag === 'BUTTON' ||
			tag === 'A'
		) {
			return true;
		}
		if (target.isContentEditable) return true;
		return Boolean(target.closest('button, a, [role="button"], [role="tab"], dialog'));
	}

	function onKeydown(e: KeyboardEvent) {
		if (e.metaKey || e.ctrlKey || e.altKey) return;
		if (opened !== null || closeup !== null || confirming !== null || textOpen) return;
		if (isInteractiveTarget(e.target)) return;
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

<svelte:window onkeydown={onKeydown} />

<svelte:head>
	<title>{movie ? `Review ${movie.title} · Marquee` : 'Review · Marquee'}</title>
</svelte:head>

<div class="top">
	<a class="back" href="/review">← Review</a>
	{#if run}
		<div class="top-actions">
			<Button
				onclick={() => (shortcutsOpen = !shortcutsOpen)}
				aria-expanded={shortcutsOpen}
				title="Keyboard shortcuts (?)"
				data-testid="shortcuts-toggle">?</Button
			>
			<span class="text-entry">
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
			</span>
			<Button onclick={rerunThis} busy={rerunBusy} data-testid="rerun-movie">
				{#if !rerunBusy}<Icon name="refresh" size={14} />{/if}
				Rerun this movie
			</Button>
		</div>
	{/if}
</div>
{#if shortcutsOpen}
	<p class="shortcuts" role="region" aria-label="Keyboard shortcuts" data-testid="shortcuts-legend">
		<span><kbd>←</kbd>/<kbd>→</kbd> Design</span>
		<span><kbd>Space</kbd> Zoom</span>
		<span><kbd>Enter</kbd> Use poster</span>
		<span><kbd>n</kbd>/<kbd>p</kbd> Next/prev run</span>
		<span><kbd>?</kbd> Toggle help</span>
	</p>
{/if}
{#if rerunError}
	<div class="rerun-failed">
		<Notice tone="bad" message="Rerun failed: {rerunError}" />
	</div>
{/if}

{#if runError}
	<Notice tone="bad" message={runError}>
		{#snippet action()}
			<Button onclick={() => loadRun(runId)}>Try again</Button>
		{/snippet}
	</Notice>
{:else if !run}
	<Notice tone="loading" message="Loading…" />
{:else}
	<section class="head">
		<h1>
			{#if movie}
				<a href="/movies/{movie.id}">{movie.title}</a>
				<span class="year">{movie.year ?? ''}</span>
			{:else}
				Run {run.id}
			{/if}
		</h1>
		<p class="run-meta" data-testid="review-run-meta">
			{runMeta(
				run,
				formatWhen(run.started_at),
				run.finished_at ? formatDuration(run.started_at, run.finished_at) : null
			)}
		</p>
	</section>

	{#if readOnly}
		<div class="readonly">
			<Notice message={readOnly} />
			{#if latest && latest !== run.id}
				<p class="note"><a href="/review/{latest}">Latest run: {latest}</a></p>
			{/if}
		</div>
	{/if}

	<div class="preview-box" bind:this={previewBox}>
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

	{#if failure}
		<Notice tone="bad" message="Answer not recorded: {failure.message}">
			{#snippet action()}
				{#if failure?.retry}
					{@const retry = failure.retry}
					<Button onclick={() => send(retry, true)}>Try again</Button>
				{/if}
			{/snippet}
		</Notice>
	{/if}
	{#if answer}
		<div class="answered">
			<AnswerResult
				result={answer.result}
				status={answer.status}
				asked={answer.asked}
				movieId={run.movie_id}
				undone={answer.undone}
				{undoBusy}
				{undoError}
				{nextBusy}
				{nextNote}
				onUndo={undoAnswer}
				onNext={goNext}
			/>
		</div>
	{/if}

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
			{#each leftOut as line (line)}
				<p class="note" data-testid="source-left-out">{line}</p>
			{/each}
		</div>
	{/if}

	<div class="tabs">
		<Tabs
			tabs={[
				{ key: 'ranked', label: 'Ranked', count: rankedTotal },
				{ key: 'rejected', label: 'Rejected', count: rejectedTotal }
			]}
			active={tab}
			label="Run posters"
			idPrefix="run-tabs"
			onChange={setTab}
		/>
	</div>

	<div
		role="tabpanel"
		id="run-tabs-panel-ranked"
		aria-labelledby="run-tabs-tab-ranked"
		hidden={tab !== 'ranked'}
		data-testid="ranked-panel"
	>
		{#if eventsError}
			<Notice tone="bad" message="Failed to load answers: {eventsError}" />
		{:else if events && events.length > 0}
			<section class="block">
				<h2>Earlier answers</h2>
				{#if historyNote}
					<p class="note" role="status">
						{historyNote}
						{#if historyCanRestore}
							<a href="/movies/{run.movie_id}">Restore from poster history</a>
						{/if}
					</p>
				{/if}
				<EventHistory {events} busyId={historyBusy} onUndo={undoEvent} />
			</section>
		{/if}

		<section class="block">
			{#if readOnly}
				{#if cards.length > 0}
					<CandidateGrid
						candidates={run.candidates.filter(matches)}
						onSelect={(id) => preview(id)}
					/>
				{:else}
					<p class="note">No ranked posters.</p>
				{/if}
			{:else}
				<RankPanel
					runId={run.id}
					{cards}
					bind:shown
					bind:ranking
					bind:opened
					disabled={sending !== null}
					saved={rankingSaved}
					previewed={previewId}
					{source}
					onUse={useThis}
					onPreview={(id) => preview(id, true)}
					onSave={() => (rankingSaved = true)}
					onEdit={() => (rankingSaved = false)}
				/>
			{/if}
		</section>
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
					? 'No rejected posters.'
					: `No rejected posters from ${providerLabel(source)}.`}
			/>
		{/if}
	</div>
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
			<Button onclick={() => (opened = key)} data-testid="see-variants"
				>View variants ({previewedCard.variants.length})</Button
			>
		{/if}
		<span class="end">
			<Button
				variant="danger"
				busy={sending === 'reject'}
				disabled={sending !== null || cards.length === 0}
				onclick={rejectAll}>Reject all</Button
			>
		</span>
	</div>
	{#if rankingSaved}
		<p class="note" data-testid="ranking-note">Saved ranking included.</p>
	{:else if unsaved}
		<p class="note" data-testid="ranking-note">Order changes not saved; they will not be sent.</p>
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
	/* The page's first row: the way back, and the page's own action at its right. */
	.top {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 14px;
		margin-bottom: 14px;
	}
	.top :global(.btn) {
		flex: none;
	}
	/* On a narrow screen the buttons wrap; "Rerun this movie" keeps the top right and the
	   others move to a line below it. */
	.top-actions {
		display: flex;
		flex-wrap: wrap-reverse;
		justify-content: flex-end;
		align-items: center;
		gap: 8px;
		min-width: 0;
	}
	.text-entry {
		display: inline-flex;
		min-width: 0;
		max-width: 100%;
	}
	/* Narrow: the text profile button takes a line of its own, the page's full width, below
	   "← Review", "?", and "Rerun this movie". */
	@media (max-width: 640px) {
		.top {
			flex-wrap: wrap;
			row-gap: 8px;
		}
		.top-actions {
			display: contents;
		}
		.back {
			margin-right: auto;
		}
		.text-entry {
			order: 1;
			flex-basis: 100%;
			justify-content: flex-end;
		}
	}
	.shortcuts {
		display: flex;
		flex-wrap: wrap;
		gap: 6px 14px;
		margin: 0 0 14px;
		padding: 8px 12px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line);
		background: var(--panel);
		font-size: 12px;
		color: var(--muted);
	}
	.shortcuts kbd {
		padding: 1px 5px;
		border-radius: 4px;
		border: 1px solid var(--line2);
		background: var(--panel2);
		color: var(--text);
		font-family: var(--font-mono);
		font-size: 11px;
	}
	.back {
		display: inline-block;
		white-space: nowrap;
		color: var(--muted);
		font-size: 13px;
	}
	.rerun-failed {
		margin-bottom: 14px;
	}
	.head {
		margin-bottom: 16px;
	}
	.readonly {
		display: flex;
		flex-direction: column;
		gap: 8px;
		margin-bottom: 16px;
	}
	.sources {
		display: flex;
		flex-direction: column;
		gap: 8px;
		margin-top: 22px;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.tabs {
		margin: 22px 0 6px;
	}
	[role='tabpanel'] {
		min-width: 0;
	}
	h1 {
		margin: 0 0 6px;
		font-size: 21px;
	}
	h1 a {
		color: var(--text);
	}
	.year {
		color: var(--muted);
		font-weight: 400;
	}
	.run-meta {
		margin: 0;
		font-size: 12.5px;
		color: var(--muted);
	}
	.block {
		margin-top: 22px;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
	}
	.act {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
	}
	.act .end {
		margin-left: auto;
	}
	.act + .note {
		margin-top: 8px;
	}
	.answered {
		margin-top: 14px;
	}
	.note {
		margin: 0;
		font-size: 12.5px;
		color: var(--muted);
	}
	.note a {
		color: var(--gold-copy);
	}
</style>
