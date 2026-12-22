/** What the System tab says: the installation counts in words, and what needs attention. */
import type { SystemInfo, WorkerInfo } from '#lib/api/types.ts';
import { formatWhen } from '#lib/format.ts';

export interface SystemProblem {
	text: string;
	href?: string;
	linkLabel?: string;
}

/** Everything the tab marks as a problem: a schema behind the code, a model file missing
 *  or a manifest that cannot be read, a worker that is not running, a database dump that is
 *  missing or overdue, the worker's open issues, and a backup or retention job that failed last time. */
export function problems(system: SystemInfo, worker: WorkerInfo | null): SystemProblem[] {
	const found: SystemProblem[] = [];
	const inContainer = system.environment === 'production';
	// In the container a start updates the schema, copies in every missing model file, and
	// starts the worker. Elsewhere the README says how each is done.
	const remedy = inContainer ? 'Restart the Marquee container.' : 'See the README.';

	if (!system.schema.at_head) {
		found.push({
			text: `Database schema at ${system.schema.current ?? 'none'} (needs ${system.schema.head}). ${remedy}`
		});
	}
	if (system.models.manifest === 'missing') {
		found.push({ text: `Model manifest missing. ${remedy}` });
	} else if (system.models.manifest === 'unreadable') {
		found.push({ text: 'Model manifest unreadable.' });
	}
	for (const file of system.models.files.filter((f) => !f.present)) {
		found.push({ text: `Model file missing: ${file.path}. ${remedy}` });
	}
	if (worker && !worker.running) {
		found.push({
			text: `Worker stopped; queued jobs will not run. ${remedy}`,
			href: '/activity',
			linkLabel: 'View in Activity'
		});
	}
	// The header's count, so the two never disagree; the Activity page lists them.
	if (worker && worker.issues_total > 0) {
		found.push({
			text: `Issues: ${worker.issues_total}.`,
			href: '/activity',
			linkLabel: 'View in Activity'
		});
	}
	const backups = system.backups;
	if (backups.stale) {
		found.push({
			text: backups.newest_at
				? `Database dump overdue (last: ${formatWhen(backups.newest_at)}, > ${2 * backups.interval_hours} h).`
				: 'No database dump yet.',
			href: '/settings?tab=backups',
			linkLabel: 'Backups and storage'
		});
	}
	if (backups.last_job?.state === 'failed') {
		found.push({
			text: `Last database backup failed (job ${backups.last_job.job_id}).`,
			href: `/activity?job=${backups.last_job.job_id}`,
			linkLabel: 'View in Activity'
		});
	}
	const retention = system.retention.last_job;
	if (retention?.state === 'failed') {
		found.push({
			text: `Last retention pass failed (job ${retention.job_id}).`,
			href: `/activity?job=${retention.job_id}`,
			linkLabel: 'View in Activity'
		});
	}
	return found;
}

/** The notice TMDB's API terms (section 3, "Attribution") ask every application to show
 *  with the TMDB logo, in the terms' own words. */
export const TMDB_NOTICE =
	'This product uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.';

/** Whose paths the settings table shows. In production (the container) the API reports
 *  the paths inside the container; the host's folders are the ones the settings file names. */
export function pathsNote(environment: string): string | null {
	if (environment !== 'production') return null;
	return 'Container paths. Mapped from .env on the host: MOVIE_LIBRARY_HOST_PATH, MARQUEE_DATA_HOST_PATH.';
}

const COUNT_LABELS: Record<string, string> = {
	library: 'Yours',
	marquee: 'Marquee',
	completed: 'Completed',
	cancelled: 'Canceled',
	failed: 'Failed',
	running: 'Running',
	queued: 'Queued',
	pending: 'Pending'
};

/** "Yours: 147 · Marquee: 1" for a count by key, or "None". */
export function countsLine(counts: Record<string, number>): string {
	const entries = Object.entries(counts);
	if (entries.length === 0) return 'None';
	return entries.map(([key, n]) => `${COUNT_LABELS[key] ?? key}: ${n}`).join(' · ');
}
