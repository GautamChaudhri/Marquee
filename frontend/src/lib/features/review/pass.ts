/** "Review all": a pass through the Review list, one run after another.
 *
 *  A run page opened in a pass carries `?pass=1`; without it the page knows nothing of any of
 *  this. `/review/all` starts a pass and stands where it has no run to show: while it waits
 *  for runs, and at its end. The pass itself is kept in the tab's session storage, so a
 *  reload goes on with it; any page outside it ends it. */
import { browser } from '$app/env';
import { writable } from 'svelte/store';
import type {
	FeedbackResult,
	Job,
	JumpStart,
	PendingList,
	PendingReview,
	RunDetail
} from '#lib/api/types.ts';
import { chosenOf, JUMP_TEXT } from '#lib/features/jump-start/jumpStart.ts';
import { isFinal, skipReason, STATE_WORDS } from '#lib/features/jobs/jobs.ts';
import { phrase } from '#lib/format.ts';
import { eventLine, movieLabel } from './review.ts';

export const PASS_TEXT = {
	name: 'Review all',
	back: 'Back to Review',
	next: 'Next',
	skip: 'Skip',
	skipNote: 'Opens the next movie. This one stays in the Review list.',
	openRun: 'Open run',
	waiting: 'Waiting for runs',
	complete: 'Reviews complete'
} as const;

/** How long the end screen stands before the list opens. */
export const END_MS = 1_500;

/** How long a run of the pass has been in sight before it can be answered. The next movie's
 *  buttons stand where the last one's stood, so a second press would answer it unseen. */
export const IN_SIGHT_MS = 600;

const HOW = ['reviewed', 'skipped', 'rerun'] as const;
export type How = (typeof HOW)[number];

/** A run, by what a pass goes by. */
type RunOf = Pick<RunDetail, 'id' | 'movie_id'>;

/** The movie the pass last did something to, for the line about it on the next page. */
export type Previous =
	| {
			kind: 'answer';
			runId: number;
			movieId: number;
			/** "Die Hard (1988)" */
			title: string;
			eventId: number;
			/** What was recorded: "Poster chosen". */
			said: string;
			deployJob: number | null;
			/** Why no deploy was queued, when one was wanted. */
			refused: string | null;
	  }
	| { kind: 'rerun'; runId: number; title: string }
	/** The answer was undone, and its movie's page is open again. `wrote`: its poster had been
	 *  written, so the folder still holds it. */
	| { kind: 'undone'; runId: number; movieId: number; eventId: number; wrote: boolean };

export type PreviousAnswer = Extract<Previous, { kind: 'answer' }>;

export interface Pass {
	/** The runs this pass is through with, in the order it met them. */
	done: { movie: number; run: number; how: How }[];
	previous: Previous | null;
	/** An answer of this pass gave jump start the last poster it needs: the pass is over. */
	complete: Chosen | null;
}

type Chosen = Pick<JumpStart, 'liked' | 'target'>;

/** The two numbers alone: they are kept, and what else is known of jump start goes stale. */
const chosen = ({ liked, target }: Chosen): Chosen => ({ liked, target });

export const NEW_PASS: Pass = { done: [], previous: null, complete: null };

// ── The pass as it is kept ───────────────────────────────────────────────

const KEY = 'marquee:review-pass';

/** The pass a stored text holds, or none: an older version of the app may have written it. */
export function asPass(raw: string | null): Pass | null {
	try {
		const value = JSON.parse(raw ?? 'null') as Pass | null;
		const known = (d: Pass['done'][number]) =>
			Number.isInteger(d.movie) && Number.isInteger(d.run) && HOW.includes(d.how);
		if (!Array.isArray(value?.done) || !value.done.every(known)) return null;
		const { complete: end } = value;
		const whole = Number.isInteger(end?.liked) && Number.isInteger(end?.target);
		const complete = end && whole ? chosen(end) : null;
		return { done: value.done, previous: asPrevious(value.previous), complete };
	} catch {
		return null;
	}
}

/** What was said last, or nothing: the pass goes on without a line it cannot read. */
function asPrevious(value: Previous | null | undefined): Previous | null {
	const ids = (...all: unknown[]) => all.every(Number.isInteger);
	const texts = (...all: unknown[]) => all.every((text) => typeof text === 'string');
	switch (value?.kind) {
		case 'answer':
			return ids(value.runId, value.movieId, value.eventId) && texts(value.title, value.said)
				? { ...value, deployJob: value.deployJob ?? null, refused: value.refused ?? null }
				: null;
		case 'rerun':
			return ids(value.runId) && texts(value.title) ? value : null;
		case 'undone':
			return ids(value.runId, value.movieId, value.eventId) ? value : null;
		default:
			return null;
	}
}

/** The pass under way in this tab; null when there is none. */
export const pass = writable<Pass | null>(browser ? asPass(sessionStorage.getItem(KEY)) : null);
if (browser)
	pass.subscribe((now) => {
		if (now) sessionStorage.setItem(KEY, JSON.stringify(now));
		else sessionStorage.removeItem(KEY);
	});

// ── Addresses ────────────────────────────────────────────────────────────

export const PASS_HREF = '/review/all';

/** A run's page, in the pass. */
export function passRunHref(runId: number): string {
	return `/review/${runId}?pass=1`;
}

export function isInPass(params: Pick<URLSearchParams, 'get'>): boolean {
	return params.get('pass') === '1';
}

/** The same page outside a pass. */
export function withoutPass(url: Pick<URL, 'pathname' | 'search'>): string {
	const params = new URLSearchParams(url.search);
	params.delete('pass');
	return url.pathname + (params.size > 0 ? `?${params}` : '');
}

/** Whether a page belongs to a pass: any other ends it. */
export function isPassPage(url: {
	pathname: string;
	searchParams: Pick<URLSearchParams, 'get'>;
}): boolean {
	if (url.pathname === PASS_HREF) return true;
	return /^\/review\/\d+$/.test(url.pathname) && isInPass(url.searchParams);
}

// ── What happens in a pass ───────────────────────────────────────────────

/** Where in the pass's steps this run was dealt with; -1 while it is still to come. A movie
 *  answered or skipped is dealt with, whatever run of it is listed later. One that was rerun is
 *  so for the run that was rerun alone: its new run is reviewed in the same pass. */
function stepOf(pass: Pass, run: RunOf): number {
	const same = pass.done.findIndex((d) => d.run === run.id);
	if (same >= 0) return same;
	const last = pass.done.findLastIndex((d) => d.movie === run.movie_id);
	return last >= 0 && pass.done[last]!.how !== 'rerun' ? last : -1;
}

/** The pass is through with a run. One met again (the browser's Back) keeps its place; a skip
 *  does not take back what was done to it before. */
function through(pass: Pass, run: RunOf, how: How): Pass['done'] {
	const step = { movie: run.movie_id, run: run.id, how };
	const at = stepOf(pass, run);
	if (at < 0) return [...pass.done, step];
	return how === 'skipped' ? pass.done : pass.done.with(at, step);
}

/** Skipped: nothing is sent, so the last answer keeps its line, and its Undo with it. */
export function skipped(pass: Pass, run: RunOf): Pass {
	const { previous } = pass;
	return {
		...pass,
		done: through(pass, run, 'skipped'),
		previous: previous?.kind === 'undone' ? null : previous
	};
}

/** `complete`: jump start, when this answer gave it the last poster it needs. */
export function answered(
	pass: Pass,
	run: RunOf,
	title: string,
	result: Pick<FeedbackResult, 'event' | 'jobs' | 'deploy_note'>,
	complete: Chosen | null = null
): Pass {
	return {
		complete: complete ? chosen(complete) : pass.complete,
		done: through(pass, run, 'reviewed'),
		previous: {
			kind: 'answer',
			runId: run.id,
			movieId: run.movie_id,
			title,
			eventId: result.event.id,
			said: eventLine(result.event),
			deployJob: result.jobs.deploy ?? null,
			refused: result.deploy_note ?? null
		}
	};
}

export function rerun(pass: Pass, run: RunOf, title: string): Pass {
	return {
		...pass,
		done: through(pass, run, 'rerun'),
		previous: { kind: 'rerun', runId: run.id, title }
	};
}

/** An answer was undone: its movie is to be reviewed again, so the pass is not over. Another
 *  answer may have been given meanwhile, which then keeps its line. */
export function undone(pass: Pass, answer: PreviousAnswer, wrote: boolean): Pass {
	const { runId, movieId, eventId } = answer;
	const standing = pass.previous?.kind === 'answer' && pass.previous.eventId === eventId;
	return {
		complete: null,
		done: pass.done.filter((d) => d.run !== runId),
		previous: standing ? { kind: 'undone', runId, movieId, eventId, wrote } : pass.previous
	};
}

// ── What comes next ──────────────────────────────────────────────────────

export type Step = { kind: 'run'; run: PendingReview } | { kind: 'wait' } | { kind: 'end' };

function open(pass: Pass, items: PendingReview[]): PendingReview[] {
	return items.filter((item) => stepOf(pass, { id: item.run_id, movie_id: item.movie_id }) < 0);
}

/** What a pass opens next, by the Review list as it is now: its first run the pass is not
 *  through with. The list ends with the run that finished last, so runs that finish during the
 *  pass, a rerun's among them, are reached after the ones listed before them. */
export function comesNext(pass: Pass, list: PendingList): Step {
	if (pass.complete) return { kind: 'end' };
	const [run] = open(pass, list.items);
	if (run) return { kind: 'run', run };
	return { kind: list.running + list.queued > 0 ? 'wait' : 'end' };
}

/** The run a page in the pass goes on to, by the list it holds; null when none is listed. */
export function nextFrom(pass: Pass, list: PendingList, run: RunOf): PendingReview | null {
	const step = comesNext(skipped(pass, run), list);
	return step.kind === 'run' ? step.run : null;
}

export interface Place {
	place: number;
	of: number;
}

/** Where the open run stands, as in "3 of 12": the runs the pass was through with before it,
 *  and beside those the ones still to come. */
export function placeIn(pass: Pass, list: PendingList, run: RunOf): Place {
	const before = stepOf(pass, run);
	const ahead = open(pass, list.items);
	const counted = before >= 0 || ahead.some((item) => item.run_id === run.id);
	return {
		place: (before >= 0 ? before : pass.done.length) + 1,
		of: pass.done.length + ahead.length + (counted ? 0 : 1)
	};
}

// ── What is said ─────────────────────────────────────────────────────────

/** "3 of 12" */
export function placeLine({ place, of }: Place): string {
	return `${place} of ${of}`;
}

/** What is read out when a run opens in the pass: "Review all · 3 of 12 · Die Hard (1988)". */
export function opensLine(at: Place, movie: { title: string; year?: number | null }): string {
	const { title, year = null } = movie;
	return [PASS_TEXT.name, placeLine(at), movieLabel({ title, year })].join(' · ');
}

/** The line about the previous movie. `job` is its deploy as last read. `wrote`: its poster is
 *  in the folder. */
export function previousLine(
	previous: Exclude<Previous, { kind: 'undone' }>,
	job: Pick<Job, 'state' | 'error' | 'result'> | null
): { message: string; bad: boolean; wrote: boolean } {
	const line = (...parts: string[]) => [`Previous: ${previous.title}`, ...parts].join(' · ');
	if (previous.kind === 'rerun') return { message: line('Rerun queued'), bad: false, wrote: false };
	const { said, refused } = previous;
	const failure = refused ?? (job ? notWritten(job) : null);
	if (failure !== null)
		return { message: line(`Not deployed: ${failure}`), bad: true, wrote: false };
	if (!job) return { message: line(said), bad: false, wrote: false };
	const wrote = job.state === 'succeeded';
	return { message: line(said, wrote ? 'Deployed' : 'Deploying'), bad: false, wrote };
}

/** Why a deploy that ended wrote nothing; null while it runs, and when it wrote. */
function notWritten(job: Pick<Job, 'state' | 'error' | 'result'>): string | null {
	if (!isFinal(job.state)) return null;
	if (job.state === 'succeeded') {
		const reason = skipReason(job.result);
		return reason === '' ? 'Skipped' : reason;
	}
	return job.state === 'failed' && job.error ? phrase(job.error) : STATE_WORDS[job.state];
}

/** The end of a pass: what the sign's board says, and the line beneath it. */
export function endWords(pass: Pass): { board: string; line: string } {
	if (pass.complete)
		return { board: JUMP_TEXT.complete, line: `Chosen: ${chosenOf(pass.complete)}` };
	const count = (how: How) => pass.done.filter((d) => d.how === how).length;
	const skips = count('skipped');
	return {
		board: PASS_TEXT.complete,
		line: `Reviewed: ${count('reviewed')}${skips > 0 ? ` · Skipped: ${skips}` : ''}`
	};
}

/** The title and year a run's movie goes by, from its page or, before that is read, the list. */
export function titleOf(
	run: RunOf,
	movie: { title: string; year?: number | null } | null,
	list: PendingList | null
): string {
	const known = movie ?? list?.items.find((item) => item.movie_id === run.movie_id);
	return known ? movieLabel({ title: known.title, year: known.year ?? null }) : `Run ${run.id}`;
}
