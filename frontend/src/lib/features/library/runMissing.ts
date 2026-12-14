import type { Job } from '#lib/api/types.ts';
import { describeJob } from '#lib/features/jobs/jobs.ts';

/** The batch scope behind "Run missing": eligible movies with no poster, no run awaiting
 *  review, and no run queued or running. */
export const RUN_MISSING_SCOPE = 'needs-poster' as const;

export const RUN_MISSING_TIP = 'Movies with no poster and no run awaiting review';

/** The toast once the runs are queued. */
export function runsQueuedMessage(queued: number): string {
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
