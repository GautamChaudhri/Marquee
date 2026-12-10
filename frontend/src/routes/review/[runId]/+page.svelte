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
	import {
		initialPreview,
		rankedCount,
		sectionsOf,
		tabFrom,
		withTab,
		type Tab
	} from '#lib/features/review/rejected.ts';
	import {
		nextRun,
		rankConfirmation,
		rejectConfirmation,
		replaceConfirmation
	} from '#lib/features/review/review.ts';
	import CandidateGrid from '#lib/features/runs/CandidateGrid.svelte';
	import { blindLabel, runSummary } from '#lib/features/runs/runs.ts';
	import { formatDuration, formatWhen } from '#lib/format.ts';
	import { refreshPendingReviews } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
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
	const unsaved = $derived(!rankingSaved && differsFromEngine(ranking, cards));
	const sections = $derived(run ? sectionsOf(run) : []);
	const rankedTotal = $derived(run ? rankedCount(run) : 0);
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
			return 'This is a masked run of a blind evaluation: the movie was run without its own posters in the taste profile, to measure the picks. It is read-only, and nothing is deployed from it.';
		}
		if (run.state !== 'completed') {
			return `This run is ${run.state}. Only a completed run can be answered.`;
		}
		if (latest !== undefined && latest !== run.id) {
			return latest === null
				? 'The movie has no completed run to answer.'
				: 'This is not the movie’s latest completed run. Feedback goes to that one.';
		}
		if (cards.length === 0) {
			return 'No candidate was ranked in this run, so there is nothing to answer with.';
		}
		return null;
	});

	async function loadRun(id: number) {
		runError = null;
		const result = await call(api.GET('/api/runs/{run_id}', { params: { path: { run_id: id } } }));
		if (id !== runId) return;
		if (!result.ok) {
			runError = result.status === 404 ? 'There is no such run.' : result.message;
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
		if (!Number.isInteger(id) || id < 1) {
			runError = 'There is no such run.';
			return;
		}
		void loadRun(id);
		void loadEvents(id);
	});

	// ── Answers ──────────────────────────────────────────────────────────

	const keys = new AnswerKeys(randomUuid);
	let sending = $state<string | null>(null);
	let answer = $state<{
		result: FeedbackResult;
		status: number;
		asked: string;
		deployAsked: boolean;
		undone: FeedbackResult | null;
	} | null>(null);
	let failure = $state<{ message: string; retry: Answer | null } | null>(null);
	let confirming = $state<{
		title: string;
		message: string;
		label: string;
		tone: 'gold' | 'bad';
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
				deployAsked: next.deploy ?? false,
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
		confirmation: { title: string; message: string; label: string; tone?: 'gold' | 'bad' } | null
	) {
		if (!confirmation) {
			void send(next);
			return;
		}
		confirming = { tone: 'gold', ...confirmation, answer: next };
	}

	/** "Use this poster", from the preview or from a design's popup: the plain choice, or
	 *  with a saved ranking that ranking with the chosen poster first. */
	function useThis(candidateId: number) {
		const used = useAnswer(cards, shown, candidateId, rankingSaved ? ranking : null);
		shown = used.shown;
		previewId = candidateId;
		if (used.answer.action === 'rank') {
			const message = rankConfirmation(
				'The poster you chose',
				used.answer.hated?.length ?? 0,
				true
			);
			ask(used.answer, {
				title: 'Use this poster with your ranking?',
				message: used.moved ? `${message} It goes to the top of your saved order.` : message,
				label: 'Use this poster'
			});
			return;
		}
		const message = replaceConfirmation(
			used.answer.action === 'approval' ? 'the top pick' : 'the poster you chose',
			true,
			movie?.poster_origin
		);
		ask(
			used.answer,
			message ? { title: 'Replace your own poster?', message, label: 'Use this poster' } : null
		);
	}

	function rejectAll() {
		ask(rejectAnswer(cards, shown), {
			title: 'Reject all?',
			message: rejectConfirmation(cards.length),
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
	let nextBusy = $state(false);
	let nextNote = $state<string | null>(null);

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
		historyNote = `Answer ${event.id} was undone. The poster in the folder was not put back.`;
		if (answer?.result.event.id === event.id) answer.undone = result.data;
		void loadEvents(runId);
		void refreshPendingReviews();
	}

	async function goNext() {
		nextBusy = true;
		nextNote = null;
		const result = await call(api.GET('/api/review'));
		nextBusy = false;
		if (!result.ok) {
			nextNote = result.message;
			return;
		}
		const next = nextRun(result.data.items, runId);
		if (next) await goto(`/review/${next.run_id}`);
		else nextNote = 'Nothing else is waiting for a review.';
	}
</script>

<svelte:head>
	<title>{movie ? `Review ${movie.title} · Marquee` : 'Review · Marquee'}</title>
</svelte:head>

<a class="back" href="/review">← Review</a>

{#if runError}
	<Notice tone="bad" message={runError}>
		{#snippet action()}
			<Button onclick={() => loadRun(runId)}>Try again</Button>
		{/snippet}
	</Notice>
{:else if !run}
	<Notice tone="loading" message="Loading the run…" />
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
			Run {run.id} · {formatWhen(run.started_at)} · took {formatDuration(
				run.started_at,
				run.finished_at
			)} · {runSummary(run)}{run.text_profile ? ` · Text profile: ${run.text_profile}` : ''} · {blindLabel(
				run.blind
			)} · {run.reviewed ? 'Reviewed' : 'Not reviewed'}
		</p>
	</section>

	{#if readOnly}
		<div class="readonly">
			<Notice message={readOnly} />
			{#if latest && latest !== run.id}
				<p class="note"><a href="/review/{latest}">Review the latest run ({latest})</a></p>
			{/if}
		</div>
	{/if}

	<div class="preview-box" bind:this={previewBox}>
		<PreviewCard
			runId={run.id}
			candidate={previewed}
			deployed={movie?.poster ?? null}
			onShow={(id) => preview(id, true)}
			onZoom={zoom}
			actions={readOnly ? undefined : actionRow}
		/>
	</div>

	{#if failure}
		<Notice tone="bad" message="Your answer was not recorded. {failure.message}">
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
				deployAsked={answer.deployAsked}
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

	<div class="tabs">
		<Tabs
			tabs={[
				{ key: 'ranked', label: 'Ranked', count: rankedTotal },
				{ key: 'rejected', label: 'Rejected', count: rejectedTotal }
			]}
			active={tab}
			label="The run’s posters"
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
			<Notice tone="bad" message="The earlier answers could not be loaded. {eventsError}" />
		{:else if events && events.length > 0}
			<section class="block">
				<h2>Earlier answers</h2>
				{#if historyNote}
					<p class="note" role="status">
						{historyNote}
						<a href="/movies/{run.movie_id}">Restore it from the movie’s poster history</a>.
					</p>
				{/if}
				<EventHistory {events} busyId={historyBusy} onUndo={undoEvent} />
			</section>
		{/if}

		<section class="block">
			{#if readOnly}
				{#if cards.length > 0}
					<CandidateGrid candidates={run.candidates} onSelect={(id) => preview(id)} />
				{:else}
					<p class="note">Nothing was ranked in this run.</p>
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
			<Notice message="No poster was removed in this run." />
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
				title={answerable(previewed) ? undefined : 'Never downloaded: it cannot be chosen.'}
				onclick={() => useThis(chosenId)}
				data-testid="use-poster">Use this poster</Button
			>
		{/if}
		{#if previewedCard && previewedCard.variants.length > 1}
			{@const key = previewedCard.key}
			<Button onclick={() => (opened = key)} data-testid="see-variants"
				>See its {previewedCard.variants.length} variants</Button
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
		<p class="note" data-testid="ranking-note">
			Your saved ranking is sent with the poster you use.
		</p>
	{:else if unsaved}
		<p class="note" data-testid="ranking-note">
			Your changed order is not saved, so it is not sent. Save it beside “Your order” to send it
			with the poster you use.
		</p>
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
	.back {
		display: inline-block;
		margin-bottom: 14px;
		color: var(--muted);
		font-size: 13px;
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
