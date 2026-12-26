/** How many runs wait for a review, for the navigation's Review entry. The layout reads it on
 *  every page, and a page reads it again after an answer or an undo; the Review list sets it
 *  from its own read. Reads are numbered: an answer to an older one that arrives after a newer
 *  one is dropped, so the number never steps back. */
import { writable } from 'svelte/store';
import { api, call, type ApiResult } from '#lib/api/client.ts';
import type { PendingList } from '#lib/api/types.ts';

export const pendingReviews = writable<number | null>(null);

/** How long to wait before reading again: a run on its way can finish any moment. */
export const RUNS_COMING_MS = 4_000;
export const NO_RUNS_COMING_MS = 15_000;

/** Movies with a run queued or running, by the newest answer. */
let coming = 0;

/** When to read the Review list, or its count, again. */
export function reviewWait(): number {
	return coming > 0 ? RUNS_COMING_MS : NO_RUNS_COMING_MS;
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
		coming = running + queued;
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

export async function refreshPendingReviews(): Promise<void> {
	const show = beginReviewRead();
	const result = await call(api.GET('/api/review/summary'));
	if (result.ok) show(result.data);
}
