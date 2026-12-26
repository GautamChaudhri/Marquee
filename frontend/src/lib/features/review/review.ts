/** What the Review pages say: answers, events, confirmations, and what comes next. */
import type { FeedbackEvent, FeedbackListItem, PendingReview, RunDetail } from '#lib/api/types.ts';
import { runSummary } from '#lib/features/runs/runs.ts';
import { formatEstimate } from '#lib/format.ts';

type EventLike = Pick<
	FeedbackEvent,
	'action' | 'chosen_source_file' | 'context' | 'revokes_event_id' | 'revoked_by'
>;

function list(context: Record<string, unknown>, name: string): string[] {
	const value = context[name];
	return Array.isArray(value) ? value.map(String) : [];
}

function plural(n: number, one: string, many = `${one}s`): string {
	return `${n} ${n === 1 ? one : many}`;
}

/** One line for an act of feedback. */
export function eventLine(event: EventLike): string {
	const disliked = list(event.context ?? {}, 'hated').length;
	switch (event.action) {
		case 'approval':
			return 'Top pick kept';
		case 'override':
			return 'Other poster chosen';
		case 'rank': {
			const order = list(event.context ?? {}, 'order').length;
			return `Ranked: ${plural(order, 'design')} · Disliked: ${disliked}`;
		}
		case 'reject':
			return 'All designs disliked';
		case 'select':
			return 'Poster chosen';
		case 'dismiss':
			return 'Dismissed';
		case 'revoke':
			return `Undo of answer ${event.revokes_event_id ?? ''}`.trim();
		case 'remove':
			return 'Training poster removed';
	}
}

/** Whether an event can still be undone: not a revoke, and not undone already. */
export function canUndo(event: Pick<EventLike, 'action' | 'revoked_by'>): boolean {
	return event.action !== 'revoke' && (event.revoked_by === null || event.revoked_by === undefined);
}

/** What the page says once an answer was recorded. */
export function recordedLine(
	event: Pick<FeedbackEvent, 'id' | 'action'> & Partial<EventLike>,
	status: number
): string[] {
	const lines = [`Answer ${event.id} recorded · ${eventLine({ ...blank, ...event })}`];
	if (status === 200) lines.push('Already recorded · No change');
	return lines;
}

const blank: EventLike = {
	action: 'approval',
	chosen_source_file: null,
	context: {},
	revokes_event_id: null,
	revoked_by: null
};

/** What the page says about the folder after an answer (a poster used is always written). */
export function folderLine(
	action: string,
	deployJob: number | null | undefined,
	deployNote: string | null | undefined
): string {
	if (action === 'reject' || action === 'dismiss') return UNCHANGED;
	if (deployJob) return `Deploy job: ${deployJob}`;
	if (deployNote) return `Not deployed: ${deployNote}`;
	return UNCHANGED;
}

const UNCHANGED = 'Current poster: Unchanged';

/** What the page says once answer `id` was undone. */
export function undoneLine(id: number): string {
	return `Answer ${id}: Undone · ${UNCHANGED}`;
}

/** The confirmation for using a poster with a saved ranking: what happens in the folder, which
 *  has a poster to replace (`replaces`) or none, then each other part only while it is true:
 *  the ranking dislikes designs, and the poster used was not first in it (`moved`). */
export function rankConfirmation(facts: {
	replaces: boolean;
	disliked: number;
	moved: boolean;
}): string {
	return [
		facts.replaces
			? 'Replaces the current poster with the selected poster. The current poster is backed up first.'
			: 'Deploys the selected poster to the movie folder.',
		facts.disliked > 0
			? 'Disliked designs in ranks 1–10 are learned as disliked, 8 per movie at most.'
			: null,
		facts.moved ? 'The selected poster becomes #1 in the saved ranking.' : null
	]
		.filter((part) => part !== null)
		.join(' ');
}

/** What "Dismiss" asks before it takes an unranked run off the list. */
export const DISMISS_CONFIRMATION = {
	title: 'Dismiss this run?',
	message: 'The deployed poster stays.',
	label: 'Dismiss'
} as const;

/** The confirmation for "Dislike all". */
export function rejectConfirmation(): string {
	return 'The current poster is not changed. The 8 best-ranked designs in ranks 1–10 are learned as disliked.';
}

/** The confirmation for "Use this poster" when it replaces the owner's own
 *  poster; null when no confirmation is needed. `handPicked`: the owner's answer about the
 *  library's posters, null when never asked. Those another tool wrote are not theirs. */
export function replaceConfirmation(
	deploy: boolean,
	posterOrigin: string | null | undefined,
	handPicked: boolean | null = null
): string | null {
	if (!deploy || posterOrigin !== 'library' || handPicked === false) return null;
	return 'The current poster is backed up and can be restored from Poster history.';
}

/** The line under a run page's title: the run, when it ran, its run time, its text profile,
 *  and Blind and Reviewed only when they are true. How many posters it ranked and removed is
 *  the tabs' to say; an unranked run has none, so the line gives its posters and designs. A
 *  run that did not complete says how it ended. `when` and `took` come
 *  formatted; `took` is null while the run has no end. `profileBeside`: the page's own
 *  "Text profile: {name}" button names the run's profile, so the line does not. */
export function runMeta(
	run: Pick<
		RunDetail,
		| 'id'
		| 'run_type'
		| 'state'
		| 'error'
		| 'engine_status'
		| 'candidate_count'
		| 'ranked_count'
		| 'counts'
		| 'text_profile'
		| 'blind'
		| 'reviewed'
	>,
	when: string,
	took: string | null,
	profileBeside = false
): string {
	return [
		`Run ${run.id}`,
		when,
		took === null ? null : `Run time: ${took}`,
		run.state === 'completed' && run.run_type !== 'unranked' ? null : runSummary(run),
		run.text_profile && !profileBeside ? `Text profile: ${run.text_profile}` : null,
		run.blind === true ? 'Blind' : null,
		run.reviewed ? 'Reviewed' : null
	]
		.filter((part) => part !== null)
		.join(' · ');
}

/** The Review list's line about the runs on their way to it: each count only while it is above
 *  zero, so nothing at all with none. */
export function pipelineLine(runs: { running: number; queued: number }): string {
	return [
		runs.running > 0 ? `Running: ${runs.running}` : null,
		runs.queued > 0 ? `Queued: ${runs.queued}` : null
	]
		.filter((part) => part !== null)
		.join(' · ');
}

/** What stands beside those counts. */
export const PIPELINE_NOTE = 'Runs are listed here as they finish.';

/** How long a run of one movie takes, for the "Rerun all" estimate (measured: 17 to 28 s). */
export const RUN_SECONDS = 20;

/** The estimated time to rerun `n` movies, in whole minutes, rounded up so it never promises
 *  less than it takes: 1 movie is "1 min", 4 are "2 min", 21 are "7 min". */
export function rerunEstimate(n: number): string {
	return formatEstimate(n * RUN_SECONDS);
}

/** The confirmation for "Rerun all", for the `n` movies the list shows. */
export function rerunAllConfirmation(n: number): { title: string; message: string } {
	return {
		title: n === 1 ? 'Rerun 1 movie?' : `Rerun all ${n} movies?`,
		message: `Estimated time: ${rerunEstimate(n)} · Results: Back in this list as each run finishes`
	};
}

/** The next run waiting for a review, other than this one. */
export function nextRun(pending: PendingReview[], current: number): PendingReview | null {
	return pending.find((item) => item.run_id !== current) ?? null;
}

/** A recent-feedback row's movie, as "Title (Year)". */
export function movieLabel(item: Pick<FeedbackListItem, 'title' | 'year'>): string {
	return item.year ? `${item.title} (${item.year})` : item.title;
}
