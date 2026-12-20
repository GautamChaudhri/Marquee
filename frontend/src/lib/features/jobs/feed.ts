/** What the job event feed says to read again; the Activity page's address is in
 *  activity.ts.
 *
 *  The feed is a hint, never the record: event ids are handed out when an event is written,
 *  not when it commits, so a poll can skip one. The page therefore re-reads each job the feed
 *  mentions, and re-reads the whole list on a timer whatever the feed says. */
import type { JobEvent } from '#lib/api/types.ts';

export const JOB_PAGE_SIZE = 25;
export const FEED_EVERY_MS = 2_000;
export const LIST_EVERY_MS = 15_000;
export const FEED_LIMIT = 500;
export interface FeedDigest {
	/** Jobs on the page (or open in detail) that something happened to: read each again. */
	reread: number[];
	/** A job the page does not show was queued or retried: read the list again. */
	listChanged: boolean;
}

export function digestFeed(events: JobEvent[], shownIds: Iterable<number>): FeedDigest {
	const shown = new Set(shownIds);
	const reread = new Set<number>();
	let listChanged = false;
	for (const event of events) {
		if (shown.has(event.job_id)) reread.add(event.job_id);
		else if (event.type === 'queued' || event.type === 'retried') listChanged = true;
	}
	return { reread: [...reread].sort((a, b) => a - b), listChanged };
}

/** How many times a read of the worker and its rows is taken again when the two answers
 *  tell different moments, before the newest is shown anyway. */
export const MOMENT_RETRIES = 2;

/** The jobs whose row and the worker's answer tell different moments: a job the worker runs
 *  whose shown row is not running, or a running row the worker does not run. The worker and
 *  the rows are separate answers, and a job can start or end between them; the page reads
 *  these again (with the worker) before it shows either, so the panel, the badge, and the
 *  rows always tell one moment. A batch is never among the worker's running jobs, so batch
 *  rows are left out; so are jobs not shown. */
export function momentGaps(
	active: { id: number }[],
	rows: Iterable<{ id: number; state: string; job_class: string }>
): number[] {
	const running = new Set(active.map((job) => job.id));
	const gaps = new Set<number>();
	for (const row of rows) {
		if (row.job_class === 'batch') continue;
		if (running.has(row.id) !== (row.state === 'running')) gaps.add(row.id);
	}
	return [...gaps].sort((a, b) => a - b);
}
