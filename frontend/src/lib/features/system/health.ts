/** What the System tab's health check shows: which rows a live fact already covers, the
 *  rows to list, the count line, and the words for a state. The rows and their lines come
 *  from the API, written for the page. */
import type {
	HealthCheck,
	HealthRow,
	HealthState,
	SystemInfo,
	WorkerInfo
} from '#lib/api/types.ts';
import { formatWhen } from '#lib/format.ts';

export const STATE_WORDS: Record<HealthState, string> = {
	passed: 'Passed',
	warning: 'Warning',
	failed: 'Failed',
	not_checked: 'Not checked',
	waiting: 'Waiting'
};

/** The checks a live problem on the tab already says something about: their problem rows
 *  are left out, so a fact is not shown twice. */
export function coveredByLive(system: SystemInfo, worker: WorkerInfo | null): Set<string> {
	const covered = new Set<string>();
	if (!system.schema.at_head) covered.add('Database');
	if (system.models.manifest !== 'found') covered.add('Model manifest');
	if (system.models.files.some((file) => !file.present)) {
		covered.add('Core models');
		covered.add('Style models');
	}
	if (worker && !worker.running) covered.add('Worker');
	if (system.backups.stale || system.backups.last_job?.state === 'failed') {
		covered.add('Database dumps');
	}
	return covered;
}

export function isProblem(row: HealthRow): boolean {
	return row.state !== 'passed';
}

/** The rows to list: problems not covered by a live fact; with ``all``, every row. */
export function shownRows(
	rows: readonly HealthRow[],
	covered: Set<string>,
	all: boolean
): HealthRow[] {
	return rows.filter(
		(row) => (all ? true : isProblem(row)) && !(isProblem(row) && covered.has(row.check))
	);
}

export function countLine(check: HealthCheck): string {
	return `Passed: ${check.passed} of ${check.total}`;
}

/** The card's line beside its title: running, when it ran, or never yet. */
export function headLine(check: HealthCheck | null): string {
	if (!check) return 'Last check: None';
	if (check.running) return 'Checking…';
	return `Last check: ${formatWhen(check.finished_at ?? check.started_at)}`;
}

const CHECK_LINKS: Record<string, { href: string; label: string }> = {
	TMDB: { href: '/settings?tab=connections', label: 'Connections' },
	Radarr: { href: '/settings?tab=connections', label: 'Connections' },
	'Path mapping': { href: '/settings?tab=connections', label: 'Connections' },
	'Library folders': { href: '/settings?tab=connections', label: 'Connections' },
	'Developer mode': { href: '/settings?tab=general', label: 'General' },
	Worker: { href: '/activity', label: 'View in Activity' },
	'Database dumps': { href: '/activity', label: 'View in Activity' }
};

/** Where a failing or warning check can be inspected or fixed in the browser. */
export function rowLink(row: HealthRow): { href: string; label: string } | null {
	if (row.state !== 'failed' && row.state !== 'warning') return null;
	return CHECK_LINKS[row.check] ?? null;
}
