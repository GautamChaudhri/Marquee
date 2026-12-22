/** The batch scope behind "Run missing": eligible movies with no poster, no run awaiting
 *  review, and no run queued or running. */
export const RUN_MISSING_SCOPE = 'needs-poster' as const;

export const RUN_MISSING_TIP =
	'Scope: Movies with no poster and no run queued, running, or awaiting review';

/** The answer to a batch request that queued nothing. */
export const NO_RUNS_QUEUED = 'Runs queued: 0 · Reason: Every movie is already queued or running';

/** What a batch request did: how many runs it queued, for how many movies. */
export function runsQueuedMessage(queued: number, movies: number): string {
	if (queued === 0)
		return movies === 0 ? 'Runs queued: 0 · Reason: No movie needs a run' : NO_RUNS_QUEUED;
	return `Runs queued: ${queued}`;
}
