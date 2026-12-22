import type { Job } from '#lib/api/types.ts';
import { describeJob } from '#lib/features/jobs/jobs.ts';

/** The batch scope behind "Run missing": eligible movies with no poster, no run awaiting
 *  review, and no run queued or running. */
export const RUN_MISSING_SCOPE = 'needs-poster' as const;

export const RUN_MISSING_TIP = 'Movies with no poster and no run awaiting review';

/** The answer to a batch request that queued nothing. */
export const NO_RUNS_QUEUED =
	'No new runs queued: every movie already has a run queued or in progress.';

/** The toast once the batch is answered: how many runs it queued, for how many movies. */
export function runsQueuedMessage(queued: number, movies: number): string {
	if (queued === 0)
		return movies === 0 ? 'No new runs queued: no movie needs one.' : NO_RUNS_QUEUED;
	return `Runs queued: ${queued}`;
}

/** The line under the toolbar while the batch is followed. */
export function runsNote(
	job: Pick<Job, 'id' | 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>
): string {
	return `Runs: job ${job.id} · ${describeJob(job)}`;
}

/** The sync note, in the same form as the runs note. */
export function syncLine(
	job: Pick<Job, 'id' | 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>
): string {
	return `Sync: job ${job.id} · ${describeJob(job)}`;
}
