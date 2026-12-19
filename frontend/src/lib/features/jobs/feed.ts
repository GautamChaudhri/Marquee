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
