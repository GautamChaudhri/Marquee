/** How many runs wait for a review, for the navigation's Review entry. The layout reads it on
 *  every page, and a page reads it again after an answer or an undo; the Review list sets it
 *  from its own read. Reads are numbered: an answer to an older one that arrives after a newer
 *  one is dropped, so the number never steps back. */
import { get, writable } from 'svelte/store';
import { api, call, type ApiResult } from '#lib/api/client.ts';
import type { PendingList } from '#lib/api/types.ts';
import { follow } from '#lib/poll.ts';
import { jumpStart, refreshJumpStart } from './jumpStart.ts';

export const pendingReviews = writable<number | null>(null);

/** How long to wait before reading again: a run on its way can finish any moment. */
export const RUNS_COMING_MS = 4_000;
export const NO_RUNS_COMING_MS = 15_000;

/** Movies with a run queued or running, by the newest answer. */
export const runsComing = writable(0);

/** When to read the Review list, or its count, again. Jump start queues runs when the library
 *  has been read, and offers ranked ones when the profile is built. */
export function reviewWait(): number {
	const jump = get(jumpStart);
	const soon = get(runsComing) > 0 || jump?.reading || jump?.phase === 'building';
	return soon ? RUNS_COMING_MS : NO_RUNS_COMING_MS;
}

export interface ReviewCounts {
	awaiting: number;
	running: number;
	queued: number;
}

let issued = 0;
let applied = 0;

/** Start a read, of the list or of its counts; give what it returns its answer when it comes. */
export function beginReviewRead(): (counts: ReviewCounts) => void {
	const seq = ++issued;
	return ({ awaiting, running, queued }) => {
		if (seq < applied) return;
		applied = seq;
		runsComing.set(running + queued);
		pendingReviews.set(awaiting);
	};
}

/** Read the Review list, which gives the number too. */
export async function readReviewList(): Promise<ApiResult<PendingList>> {
	const show = beginReviewRead();
	const result = await call(api.GET('/api/review'));
	if (result.ok) {
		const { items, running, queued } = result.data;
		show({ awaiting: items.length, running, queued });
	}
	return result;
}

/** Follow the runs that wait for a review: `read` gives the list, or its counts. With each read
 *  comes how far jump start is, while it is active or not known yet, and both are in before the
 *  next wait is decided. The layout follows them on every page that does not itself. */
export function followReviews(read: (quiet: boolean) => Promise<unknown>) {
	const standing = () => {
		const jump = get(jumpStart);
		return jump === null || jump.state === 'active' ? refreshJumpStart() : null;
	};
	return follow((quiet) => Promise.all([read(quiet), standing()]), reviewWait);
}

export async function refreshPendingReviews(): Promise<void> {
	const show = beginReviewRead();
	const result = await call(api.GET('/api/review/summary'));
	if (result.ok) show(result.data);
}
