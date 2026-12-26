<script lang="ts">
	import { onDestroy, tick } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, call } from '#lib/api/client.ts';
	import type {
		Candidate,
		FeedbackEvent,
		FeedbackRequest,
		FeedbackResult,
		Movie,
		PendingList,
		RunDetail
	} from '#lib/api/types.ts';
	import { reachedTarget } from '#lib/features/jump-start/jumpStart.ts';
	import AnswerResult from '#lib/features/review/AnswerResult.svelte';
	import DesignGrid from '#lib/features/review/DesignGrid.svelte';
	import EventHistory from '#lib/features/review/EventHistory.svelte';
	import Lightbox from '#lib/features/review/Lightbox.svelte';
	import {
		AnswerKeys,
		answerable,
		closeups,
		differsFromEngine,
		dismissAnswer,
		groupIntoCards,
		initialRanking,
		initialShown,
		isUnranked,
		rejectAnswer,
		selectAnswer,
		useAnswer,
		withKey,
		worthRetrying,
		type Answer,
		type Ranking,
		type Shown
	} from '#lib/features/review/panel.ts';
	import {
		answered,
		comesNext,
		IN_SIGHT_MS,
		isInPass,
		NEW_PASS,
		nextFrom,
		opensLine,
		pass,
		PASS_HREF,
		PASS_TEXT,
		passRunHref,
		placeIn,
		rerun,
		skipped,
		titleOf,
		undone,
		withoutPass,
		type PreviousAnswer
	} from '#lib/features/review/pass.ts';
	import PassBar from '#lib/features/review/PassBar.svelte';
	import PreviewCard from '#lib/features/review/PreviewCard.svelte';
	import PreviousNotice from '#lib/features/review/PreviousNotice.svelte';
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
		DISMISS_CONFIRMATION,
		nextRun,
		rankConfirmation,
		rejectConfirmation,
		replaceConfirmation,
		runMeta,
		undoneLine
	} from '#lib/features/review/review.ts';
	import UnrankedBadge from '#lib/features/runs/UnrankedBadge.svelte';
	import { formatDuration, formatWhen } from '#lib/format.ts';
	import { PRESSED, pressOnce } from '#lib/heldKey.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import { jumpStart, refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { followReviewList, readReviewList, refreshPendingReviews } from '#lib/stores/review.ts';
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
	/** Nothing was checked or ranked: the page is one grid to choose a poster from. */
	const unranked = $derived(run?.run_type === 'unranked');
	let shown = $state<Shown>({});
	let ranking = $state<Ranking>({ order: [], hated: [] });
	/** The owner saved their ranking: it is locked, and sent with the poster they use. */
	let rankingSaved = $state(false);
	/** A design of the ranking is picked up: the keys are the drag's. */
	let dragging = $state(false);
	/** The design open in the popup, by its card's key. */
	let opened = $state<string | null>(null);
	/** The poster opened large, by candidate id. Its variants come from the run as it stands, so
	 *  a large copy that arrives while it is open takes the small one's place. */
	let closeup = $state<number | null>(null);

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
	const sources = $derived(
		run ? sourceCounts(unranked ? run.candidates.filter(isUnranked) : run.candidates) : []
	);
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
	/** The designs are in sight: an unranked run has no other list. */
	const designsOpen = $derived(unranked || tab === 'ranked');

	async function setTab(next: Tab) {
		if (next === tab) return;
		await goto(withTab(page.url, next), { reset: false });
	}

	/** Preview a poster; a click on a narrow screen brings the preview into view. */
	function preview(candidateId: number, clicked = false) {
		previewId = candidateId;
		void fetchLarge(candidateId);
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
		if (cards.length === 0 && !unranked) return 'Read-only: No ranked posters';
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
		if (!run) shownAt = performance.now();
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
		largeAsked = {};
		largeProblems = {};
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
		skipBusy = false;
		skipError = null;
		if (!Number.isInteger(id) || id < 1) {
			notFound = true;
			return;
		}
		void loadRun(id);
		void loadEvents(id);
	});

	// ── Large copies of an unranked run ──────────────────────────────────

	/** The posters whose large copy was asked for: one request each, unless it failed. */
	let largeAsked: Record<number, boolean> = {};
	/** Why a copy could not be had, by candidate id. */
	let largeProblems = $state<Record<number, string>>({});

	/** An unranked run keeps its 500 px files alone. A poster's large copy is fetched the first
	 *  time it is looked at (previewed or opened large), and the small file stands in meanwhile. */
	async function fetchLarge(candidateId: number) {
		const id = runId;
		const candidate = run?.candidates.find((c) => c.id === candidateId);
		if (!candidate || !isUnranked(candidate) || candidate.large_image_url) return;
		if (largeAsked[candidateId]) return;
		largeAsked[candidateId] = true;
		delete largeProblems[candidateId];
		const result = await call(
			api.POST('/api/runs/{run_id}/candidates/{candidate_id}/large', {
				params: { path: { run_id: id, candidate_id: candidateId } }
			})
		);
		if (id !== runId) return;
		if (result.ok) {
			const now = run?.candidates.find((c) => c.id === candidateId);
			if (now) now.large_image_url = result.data.large_image_url;
			return;
		}
		largeAsked[candidateId] = false;
		largeProblems[candidateId] = /^Large copy\b/.test(result.message)
			? result.message
			: `Large copy not fetched: ${result.message}`;
	}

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
	/** The profile the movie's button names: undefined while it loads, null when that failed. */
	let buttonProfile = $state<string | null>();
	/** Whether that button says the run's profile, or is about to. A run sorted with another
	 *  profile than the movie's own names it itself. */
	const profileBeside = $derived(
		buttonProfile === undefined || buttonProfile === run?.text_profile
	);

	/** Queue a run of this movie (or find the one already queued or running) and go back to
	 *  the review list, which leaves the movie out until its run finishes. */
	async function rerunThis() {
		if (!run || unseen()) return;
		// The movie the button was pressed for, whichever run is open by the time it is queued.
		const { id, movie_id } = run;
		const wanted = stillWanted();
		rerunBusy = true;
		rerunError = null;
		if (!(await mayRun())) {
			if (id === runId) rerunBusy = false;
			return;
		}
		const result = await call(
			api.POST('/api/movies/{movie_id}/run', { params: { path: { movie_id } } })
		);
		if (!wanted()) return;
		if (!result.ok) {
			rerunBusy = false;
			rerunError = result.message;
			return;
		}
		if (inPass) {
			const title = titleOf({ id, movie_id }, movie, queue);
			pass.update((now) => now && rerun(now, { id, movie_id }, title));
			await openNext();
			return;
		}
		await goto('/review');
	}

	// ── "Review all" ─────────────────────────────────────────────────────

	/** The page was opened by a "Review all" pass, which goes on to the next run by itself. The
	 *  flag alone starts none: the browser's Back can lead here once the pass is over. */
	const flagged = $derived(isInPass(page.url.searchParams));
	const inPass = $derived(flagged && $pass !== null);
	/** The Review list as last read, for the pass's bar. */
	let queue = $state<PendingList | null>(null);
	let queueAsked = 0;
	let queueUsed = 0;
	let skipBusy = $state(false);
	let skipError = $state<string | null>(null);
	/** When the open run was first in sight. */
	let shownAt = 0;

	let gone = false;
	onDestroy(() => (gone = true));

	/** Whether what is asked now may still act on the page when its reply comes. The run's id
	 *  does not tell: a page that was left keeps its last one. */
	function stillWanted(): () => boolean {
		const here = stillHere();
		return () => !gone && here();
	}

	/** In a pass, the run has only just opened: a press now was meant for the one before. */
	function unseen(): boolean {
		return inPass && performance.now() - shownAt < IN_SIGHT_MS;
	}

	$effect(() => {
		if (flagged && !inPass) void goto(withoutPass(page.url), { replace: true, reset: false });
	});

	/** The open run, once its page or the list says whose it is. */
	const open = $derived.by(() => {
		const movie_id =
			run?.movie_id ?? queue?.items.find((item) => item.run_id === runId)?.movie_id ?? null;
		return movie_id === null ? null : { id: runId, movie_id };
	});
	/** What the pass did last. An undo is said on the page of its own movie alone. */
	const previous = $derived.by(() => {
		const last = inPass ? $pass?.previous : null;
		return last?.kind === 'undone' && last.runId !== runId ? null : last;
	});
	const inQueue = $derived(
		queue && open
			? {
					at: placeIn($pass ?? NEW_PASS, queue, open),
					next: nextFrom($pass ?? NEW_PASS, queue, open)
				}
			: null
	);

	/** What the bar reads out: said once for each run that opens, however its place changes. */
	let said = $state('');
	let saidOf: number | null = null;
	$effect(() => {
		const known = movie ?? queue?.items.find((item) => item.run_id === runId);
		if (!inPass || !inQueue || !known || saidOf === runId) return;
		saidOf = runId;
		said = opensLine(inQueue.at, known);
	});

	async function readQueue() {
		const seq = ++queueAsked;
		const result = await readReviewList();
		if (result.ok && seq > queueUsed) {
			queueUsed = seq;
			queue = result.data;
		}
		return result;
	}

	// The bar follows the list as the list's own page does, and tries again after a failed read.
	$effect(() => {
		if (!inPass) return;
		const list = followReviewList(readQueue);
		void list.now();
		return list.stop;
	});

	/** Open what the pass comes to next, by the list as it is now. With no run left, or a list
	 *  that could not be read, the pass's own page says so. */
	async function openNext() {
		const wanted = stillWanted();
		const list = await readQueue();
		if (wanted()) await openFrom(list.ok ? list.data : null);
	}

	async function openFrom(list: PendingList | null) {
		const step = list && comesNext(get(pass) ?? NEW_PASS, list);
		await goto(step?.kind === 'run' ? passRunHref(step.run.run_id) : PASS_HREF);
	}

	/** Leave the movie in the list and go on; the pass does not come to it again. */
	async function skip() {
		if (skipBusy || sending !== null || rerunBusy) return;
		const wanted = stillWanted();
		skipBusy = true;
		skipError = null;
		const list = await readQueue();
		if (!wanted()) return;
		if (!list.ok) {
			skipBusy = false;
			skipError = list.message;
			return;
		}
		// Read now, too, when the run itself could not be. A run that is not listed is not met.
		const skippedRun = open;
		if (skippedRun) pass.update((now) => now && skipped(now, skippedRun));
		await openFrom(list.data);
		skipBusy = false;
	}

	/** The previous movie's answer was undone: its page is open again. */
	async function afterPreviousUndo(answer: PreviousAnswer, wrote: boolean, here: boolean) {
		pass.update((now) => now && undone(now, answer, wrote));
		if (!here) return;
		if (answer.runId === runId) void loadEvents(runId);
		else await goto(passRunHref(answer.runId));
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
		tone: 'good' | 'bad' | 'gold';
		answer: Answer;
	} | null>(null);

	/** Send an answer for the run it was made on. The next run may be open when the reply
	 *  comes: what it says is then about a run that is no longer here, and is left out. */
	async function send(next: Answer, retry = false) {
		// "Skip" was pressed first: the next movie is opening.
		if (skipBusy) return;
		const id = runId;
		const of = run;
		const wanted = stillWanted();
		confirming = null;
		failure = null;
		sending = next.action;
		// `deploy` has a default in the API, so the generated type calls it required; "None of
		// these" sends none (decision 2), and the API ignores it for a reject anyway.
		const body = withKey(next, keys.keyFor(next, retry)) as FeedbackRequest;
		const before = get(jumpStart);
		const result = await call(
			api.POST('/api/runs/{run_id}/feedback', { params: { path: { run_id: id } }, body })
		);
		if (result.ok) void refreshPendingReviews();
		const standing = result.ok ? refreshJumpStart() : null;
		if (!wanted()) return;
		if (result.ok && inPass && of) {
			keys.settled();
			// The poster that completes jump start ends the pass.
			if (before?.state === 'active') await standing;
			if (!wanted()) return;
			const now = get(jumpStart);
			const complete = reachedTarget(before, now) ? now : null;
			// The next page says what was recorded. This one stays as it is until that opens.
			const title = titleOf(of, movie, queue);
			pass.update((last) => last && answered(last, of, title, result.data, complete));
			await openNext();
			return;
		}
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
	function ask(next: Answer, confirmation: Omit<NonNullable<typeof confirming>, 'answer'> | null) {
		if (unseen()) return;
		if (!confirmation) {
			void send(next);
			return;
		}
		confirming = { ...confirmation, answer: next };
	}

	/** "Use this poster", from the preview or from a design's popup: the plain choice, or
	 *  with a saved ranking that ranking with the chosen poster first. */
	function useThis(candidateId: number) {
		const used = unranked
			? { answer: selectAnswer(candidateId), shown, moved: false }
			: useAnswer(cards, shown, candidateId, rankingSaved ? ranking : null);
		shown = used.shown;
		preview(candidateId);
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
		const message = replaceConfirmation(
			true,
			movie ? movie.poster_origin : 'library',
			$jumpStart?.hand_picked
		);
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

	/** Open a design's popup, which belongs to the Ranked tab where the run has tabs. That tab is
	 *  shown first: a popup in a hidden panel is not seen and cannot take the focus. */
	async function openDesign(key: string) {
		const id = runId;
		if (!unranked) await setTab('ranked');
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

	function dismiss() {
		ask(dismissAnswer(), { ...DISMISS_CONFIRMATION, tone: 'gold' });
	}

	/** Where a card stands in the owner's ranking or disliked designs, as its title says it. */
	function designTitle(key: string): string {
		const hatedAt = ranking.hated.indexOf(key);
		return hatedAt >= 0
			? `Disliked design ${hatedAt + 1}`
			: `Design ${ranking.order.indexOf(key) + 1}`;
	}

	/** What a magnifier opened: the poster's design, or the one removed poster. */
	const large = $derived.by(() => {
		if (closeup === null) return null;
		const id = closeup;
		const card = cards.find((c) => c.variants.some((v) => v.id === id));
		if (card) return { items: closeups(card), title: designTitle(card.key) };
		const one = run?.candidates.find((c) => c.id === id);
		const src = one ? (one.large_image_url ?? one.image_url) : null;
		if (!one || !src) return null;
		return {
			items: [{ id: one.id, src, score: one.final_score ?? null, place: 1, of: 1 }],
			title: 'Rejected poster'
		};
	});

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

	/** An answer was undone: the counts of the menu and of jump start are other ones. */
	function changed() {
		void refreshPendingReviews();
		void refreshJumpStart();
	}

	async function undoAnswer() {
		if (!answer) return;
		const id = runId;
		const eventId = answer.result.event.id;
		undoBusy = true;
		undoError = null;
		const result = await revoke(eventId);
		if (result.ok) changed();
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
		if (result.ok) changed();
		if (id !== runId) return;
		historyBusy = null;
		if (!result.ok) {
			toast(`Not undone: ${result.message}`, 'bad');
			return;
		}
		historyNote = undoneLine(event.id);
		historyCanRestore = !['reject', 'remove', 'dismiss'].includes(event.action);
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

	/** Whether a poster can be chosen where it stands: a ranked one, or any of an unranked run. */
	function usable(candidate: Candidate): boolean {
		return candidate.group === 'ranked' || isUnranked(candidate);
	}

	function isTaken(e: KeyboardEvent): boolean {
		if (!(e.target instanceof Element)) return false;
		if (e.target.closest(OWN_KEYS)) return true;
		return (e.key === 'Enter' || e.key === ' ') && e.target.closest(PRESSED) !== null;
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
		if (e.key === 'ArrowRight' && designsOpen) {
			e.preventDefault();
			stepDesign(1);
		} else if (e.key === 'ArrowLeft' && designsOpen) {
			e.preventDefault();
			stepDesign(-1);
		} else if (e.key === ' ' && previewed) {
			e.preventDefault();
			closeup = previewed.id;
		} else if (
			e.key === 'Enter' &&
			!readOnly &&
			sending === null &&
			previewed &&
			usable(previewed) &&
			answerable(previewed)
		) {
			e.preventDefault();
			useThis(previewed.id);
		} else if (inPass) {
			// A pass goes one way: "n" is its "Skip".
			if (e.key !== 'n') return;
			e.preventDefault();
			void skip();
		} else if (e.key === 'n' && !nextBusy) {
			e.preventDefault();
			void stepQueue(1);
		} else if (e.key === 'p' && !nextBusy) {
			e.preventDefault();
			void stepQueue(-1);
		}
	}
</script>

<svelte:window onkeydowncapture={pressOnce} onkeydown={onKeydown} />

<svelte:head>
	<title>{movie ? `Review ${movie.title} · Marquee` : 'Review · Marquee'}</title>
</svelte:head>

{#if inPass}
	<PassBar
		at={inQueue?.at}
		{said}
		next={inQueue?.next}
		busy={skipBusy}
		disabled={sending !== null || rerunBusy}
		onSkip={() => void skip()}
	/>
	{#if skipError}
		<div class="skipped">
			<Notice tone="bad" message="Failed to load: {skipError}" onRetry={() => void skip()} />
		</div>
	{/if}
	{#if previous}
		<PreviousNotice
			{previous}
			runHref={previous.runId === runId ? null : passRunHref(previous.runId)}
			onUndone={afterPreviousUndo}
		/>
	{/if}
{/if}

<PageHeader
	title={run ? (movie?.title ?? `Run ${run.id}`) : null}
	href={movie ? `/movies/${movie.id}` : undefined}
	back={inPass ? null : { href: '/review', label: 'Review' }}
>
	{#if run}
		{#if movie?.year}<span>{movie.year}</span>{/if}
		<span data-testid="review-run-meta">
			{runMeta(
				run,
				formatWhen(run.started_at),
				run.finished_at ? formatDuration(run.started_at, run.finished_at) : null,
				profileBeside
			)}
		</span>
		{#if unranked}<UnrankedBadge />{/if}
	{/if}
	{#snippet actions()}
		{#if run}
			{#if !unranked}
				{#key run.movie_id}
					<MovieTextSettings
						mode="button"
						movieId={run.movie_id}
						movieTitle={movie?.title ?? 'Movie'}
						bind:open={textOpen}
						bind:named={buttonProfile}
						onResorted={() => {
							void loadRun(runId);
							void loadEvents(runId);
						}}
					/>
				{/key}
			{/if}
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
					{#if inPass}
						<span><kbd>n</kbd> {PASS_TEXT.skip}</span>
					{:else}
						<span><kbd>n</kbd>/<kbd>p</kbd> Next or previous run</span>
					{/if}
					<span><kbd>?</kbd> Show or hide shortcuts</span>
				</p>
			{/if}
			{#if rerunError}<Notice tone="bad" message="Not queued: {rerunError}" />{/if}
			{#if readOnly}
				<Notice message={readOnly} testid="read-only">
					{#snippet action()}
						{#if latest && latest !== run?.id}
							<TextLink inline href={inPass ? passRunHref(latest) : `/review/${latest}`}
								>Latest run: {latest}</TextLink
							>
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
			problem={previewId === null ? null : (largeProblems[previewId] ?? null)}
			onRetry={() => previewId !== null && void fetchLarge(previewId)}
			onShow={(id) => preview(id, true)}
			onZoom={(id) => (closeup = id)}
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
		{#if !unranked}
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
		{/if}
	</div>

	{#if unranked}
		<section aria-label="Posters" data-testid="unranked-panel">
			{#if cards.length > 0}
				<DesignGrid
					runId={run.id}
					{cards}
					bind:shown
					bind:opened
					previewed={previewId}
					{source}
					disabled={sending !== null}
					onPreview={(id) => preview(id, true)}
					onZoom={(id) => (closeup = id)}
					onUse={readOnly ? undefined : useThis}
				/>
			{:else}
				<Notice message="No posters" />
			{/if}
		</section>
	{:else}
		{@render rankedAndRejected(run)}
	{/if}

	<!-- Below the posters: the answers are the run's, whichever tab is open. -->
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

{#snippet rankedAndRejected(run: RunDetail)}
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
			<DesignGrid
				runId={run.id}
				{cards}
				bind:shown
				bind:opened
				previewed={previewId}
				{source}
				onPreview={(id) => preview(id, true)}
				onZoom={(id) => (closeup = id)}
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
{/snippet}

{#snippet actionRow()}
	{@const canUse = previewed !== null && usable(previewed)}
	<div class="act">
		{#if previewed && canUse}
			{@const chosenId = previewed.id}
			<Button
				variant="good"
				busy={sending !== null && sending !== 'reject' && sending !== 'dismiss'}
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
			{#if unranked}
				<Button
					busy={sending === 'dismiss'}
					disabled={sending !== null}
					onclick={dismiss}
					data-testid="dismiss-run">Dismiss</Button
				>
			{:else}
				<Button
					variant="danger"
					busy={sending === 'reject'}
					disabled={sending !== null || cards.length === 0}
					onclick={dislikeAll}>Dislike all</Button
				>
			{/if}
		</span>
	</div>
	{#if unsaved}
		<div class="unsaved">
			<Note testid="ranking-note">Unsaved ranking changes are not sent.</Note>
		</div>
	{/if}
{/snippet}

{#if large && closeup !== null}
	<Lightbox
		items={large.items}
		start={closeup}
		title={large.title}
		problems={largeProblems}
		onLook={(id) => void fetchLarge(id)}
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
	.notices,
	.skipped {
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
