/** What the Review pages say: answers, events, confirmations, and what comes next. */
import type { FeedbackEvent, FeedbackListItem, PendingReview, RunDetail } from '#lib/api/types.ts';
import { runSummary } from '#lib/features/runs/runs.ts';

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
	const chosen = event.chosen_source_file ?? 'a candidate';
	const hated = list(event.context ?? {}, 'hated').length;
	switch (event.action) {
		case 'approval':
			return `Kept the top pick (${chosen})`;
		case 'override':
			return `Chose ${chosen}`;
		case 'rank': {
			const order = list(event.context ?? {}, 'order').length;
			return `Ranked ${plural(order, 'design')} with ${chosen} first; ${plural(hated, 'hated design')}`;
		}
		case 'reject':
			return `Refused every design; ${plural(hated, 'hated design')}`;
		case 'revoke':
			return `Undid answer ${event.revokes_event_id ?? ''}`.trim();
		case 'remove':
			return 'Stopped learning from a poster';
	}
}

/** Whether an event can still be undone: not a revoke, and not undone already. */
export function canUndo(event: Pick<EventLike, 'action' | 'revoked_by'>): boolean {
	return event.action !== 'revoke' && (event.revoked_by === null || event.revoked_by === undefined);
}

/** What the page says once an answer was recorded. `asked` is the action the page sent. */
export function recordedLine(
	event: Pick<FeedbackEvent, 'id' | 'action'> & Partial<EventLike>,
	status: number,
	asked: string
): string[] {
	const said = eventLine({ ...blank, ...event });
	const lines = [`Answer ${event.id} recorded: ${said.charAt(0).toLowerCase()}${said.slice(1)}.`];
	if (asked === 'override' && event.action === 'approval') {
		lines.push('Recorded as Keep top pick (it is the top pick).');
	}
	if (status === 200) lines.push('Already recorded; no change.');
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
	if (action === 'reject') return 'Folder unchanged.';
	if (deployJob) return `Deploy job: ${deployJob}`;
	if (deployNote) return `Not written: ${deployNote}`;
	return 'No deploy was queued.';
}

/** The confirmation for using a poster with a saved ranking. `first` is the poster used, in
 *  words ("the poster you chose"); how many designs are hated is on the page beside it. */
export function rankConfirmation(first: string, hated: number, deploy: boolean): string {
	const folder = deploy
		? `Writes ${first} to the movie’s folder (the current poster is backed up).`
		: `Records ${first} as the choice; the folder is unchanged.`;
	return hated === 0
		? folder
		: `${folder} Hated designs ranked 1–10 become negative examples (8 per movie at most).`;
}

/** The confirmation for "Reject all". */
export function rejectConfirmation(): string {
	return 'Folder unchanged. The best-ranked 8 designs among ranks 1–10 become negative examples.';
}

/** The confirmation for "Keep the top pick" or "Use this one" when it replaces the owner's own
 *  poster; null when no confirmation is needed. */
export function replaceConfirmation(
	chosen: string,
	deploy: boolean,
	posterOrigin: string | null | undefined
): string | null {
	if (!deploy || posterOrigin !== 'library') return null;
	return `Replaces your poster with ${chosen}. Yours is backed up and can be restored from the poster history.`;
}

/** The line under a run page's title: the run, when it ran, its run time, its text profile,
 *  and Blind and Reviewed only when they are true. How many posters it ranked and removed is
 *  the tabs' to say; a run that did not complete says how it ended. `when` and `took` come
 *  formatted; `took` is null while the run has no end. */
export function runMeta(
	run: Pick<
		RunDetail,
		| 'id'
		| 'state'
		| 'error'
		| 'engine_status'
		| 'candidate_count'
		| 'ranked_count'
		| 'text_profile'
		| 'blind'
		| 'reviewed'
	>,
	when: string,
	took: string | null
): string {
	return [
		`Run ${run.id}`,
		when,
		took === null ? null : `Run time: ${took}`,
		run.state === 'completed' ? null : runSummary(run),
		run.text_profile ? `Text profile: ${run.text_profile}` : null,
		run.blind === true ? 'Blind' : null,
		run.reviewed ? 'Reviewed' : null
	]
		.filter((part) => part !== null)
		.join(' · ');
}

/** What the Review page says while movies are being run again (`n` above zero). */
export function beingRunLine(n: number): string {
	return `Reruns in progress: ${n}`;
}

/** How long a run of one movie takes, for the "Rerun all" estimate (measured: 17 to 28 s). */
export const RUN_SECONDS = 20;

/** The estimated time to rerun `n` movies, in whole minutes, rounded up so it never promises
 *  less than it takes: 1 movie is "1 min", 4 are "2 min", 21 are "7 min". */
export function rerunEstimate(n: number): string {
	return `${Math.max(1, Math.ceil((n * RUN_SECONDS) / 60))} min`;
}

/** The confirmation for "Rerun all", for the `n` movies the list shows. */
export function rerunAllConfirmation(n: number): { title: string; message: string } {
	return {
		title: n === 1 ? 'Rerun 1 movie?' : `Rerun all ${n} movies?`,
		message: `Estimated time: ${rerunEstimate(n)}. Movies return to this list as their runs finish.`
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
