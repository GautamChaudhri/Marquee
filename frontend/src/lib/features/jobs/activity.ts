/** What the Activity page and the top bar's badge say: the worker's state in a word and a
 *  colour, each job's result, a batch's name, durations, day headers, and the issues. Pure
 *  functions, so each wording has a unit test. */
import type { Job, JobChildren, JobState, WorkerInfo, WorkerIssue } from '#lib/api/types.ts';
import { formatBytes, formatDay, formatDayKey, formatSeconds, phrase } from '#lib/format.ts';
import { kindLabel, progressStage, skipReason, STATE_WORDS, stageName, subjectLabel } from './jobs';

// ── The worker's state ──────────────────────────────────────────────────

export type WorkerTone = 'good' | 'info' | 'warn' | 'bad' | 'muted';
export type WorkerWord = 'Running' | 'Standby' | 'Attention' | 'Offline' | 'Unreachable' | '…';

export interface WorkerView {
	word: WorkerWord;
	tone: WorkerTone;
	/** Open issues; shown beside the word in yellow while something runs. */
	issues: number;
	active: number;
	queued: number;
}

/** The one rule for the badge and the page, in the job states' own colours. Running (blue, as a
 *  running job) only while a job runs, even with issues open; Attention (yellow) when nothing
 *  runs and an issue is open; Standby (green: ready); Offline (red) when no worker holds the
 *  lock; Unreachable (red) when the API did not answer. Before the first answer: a grey "…". */
export function workerView(
	info: Pick<WorkerInfo, 'state' | 'issues_total' | 'running_jobs' | 'queued'> | null,
	unreachable: boolean
): WorkerView {
	if (unreachable) return { word: 'Unreachable', tone: 'bad', issues: 0, active: 0, queued: 0 };
	if (info === null) return { word: '…', tone: 'muted', issues: 0, active: 0, queued: 0 };
	const counts = { issues: info.issues_total, active: info.running_jobs, queued: info.queued };
	if (info.state === 'offline') return { word: 'Offline', tone: 'bad', ...counts };
	if (info.state === 'running') return { word: 'Running', tone: 'info', ...counts };
	if (info.issues_total > 0) return { word: 'Attention', tone: 'warn', ...counts };
	return { word: 'Standby', tone: 'good', ...counts };
}

/** The badge's words: "Worker: Running", then "Queued: 5" while jobs wait, then "Issues: 2". The
 *  state's word already says whether a job runs. */
export function badgeLine(view: WorkerView): { label: string; detail: string; title: string } {
	const label = `Worker: ${view.word}`;
	const detail = view.queued > 0 ? `Queued: ${view.queued}` : '';
	const issues = view.issues > 0 ? `Issues: ${view.issues}` : '';
	return {
		label,
		detail,
		title: [label, detail, issues].filter(Boolean).join(' · ')
	};
}

export function gpuLine(info: Pick<WorkerInfo, 'gpu'> | null): string | null {
	if (!info || info.gpu === null) return null;
	return `GPU models: ${info.gpu === 'loaded' ? 'Loaded' : 'Not loaded'}`;
}

// ── Durations ───────────────────────────────────────────────────────────

function ms(iso: string | null | undefined): number | null {
	if (!iso) return null;
	const value = new Date(iso).getTime();
	return Number.isFinite(value) ? value : null;
}

/** Started to finished; for a job still running, the time so far. Null before it starts. */
export function jobSeconds(
	job: Pick<Job, 'started_at' | 'finished_at' | 'state'>,
	now: number = Date.now()
): number | null {
	const start = ms(job.started_at);
	if (start === null) return null;
	const end = ms(job.finished_at) ?? (job.state === 'running' ? now : null);
	return end === null ? null : Math.max(0, (end - start) / 1000);
}

/** Queued to started. */
export function waitedSeconds(job: Pick<Job, 'created_at' | 'started_at'>): number | null {
	const created = ms(job.created_at);
	const started = ms(job.started_at);
	return created === null || started === null ? null : Math.max(0, (started - created) / 1000);
}

/** A job that took more than five times its kind's typical duration, and at least a minute
 *  more, carries a mark: its label, or null. */
export function slowMark(
	job: Pick<Job, 'kind' | 'started_at' | 'finished_at' | 'state' | 'job_class'>,
	typical: Record<string, number>,
	now: number = Date.now()
): string | null {
	if (job.job_class === 'batch') return null;
	const usual = typical[job.kind];
	const took = jobSeconds(job, now);
	if (usual === undefined || took === null) return null;
	return took > usual * 5 && took - usual >= 60
		? `Typical run time: ${formatSeconds(usual)}`
		: null;
}

/** What a batch has left: elapsed, divided by the children finished, times the
 *  children left. Only once two have finished. The elapsed time also holds any wait (a child
 *  retried much later, a stopped worker), so a pace far slower than a run's `typical` seconds
 *  gives way to that figure. */
export function remainingSeconds(
	elapsed: number,
	done: number,
	total: number,
	typical?: number
): number | null {
	if (done < 2 || total <= done || !Number.isFinite(elapsed) || elapsed < 0) return null;
	const pace = elapsed / done;
	const waited = typical !== undefined && typical > 0 && pace > typical * 1.5;
	return (waited ? typical : pace) * (total - done);
}

// ── Batches ─────────────────────────────────────────────────────────────

/** An open batch's children as the page holds them: those loaded so far, and how many in all. */
export interface BatchChildren {
	items: Job[];
	total: number;
	loading: boolean;
	error: string | null;
}

/** The button that queues each run scope, or what queues it by itself; a scope only the command
 *  line queues is named for what it covers. */
const SCOPE_NAMES: Record<string, string> = {
	'jump-start': 'Jump start',
	'needs-poster': 'Run missing',
	'never-run': 'Run new movies',
	'no-poster': 'Run movies with no poster',
	all: 'Run all movies'
};

function payloadValue(job: Pick<Job, 'payload'>, key: string): unknown {
	return job.payload && typeof job.payload === 'object' ? job.payload[key] : undefined;
}

/** What queued a batch: "Blind evaluation 5", "Run missing", "Rerun all". */
export function batchName(job: Pick<Job, 'payload'>): string {
	const evaluation = payloadValue(job, 'evaluation_id');
	if (typeof evaluation === 'number') return `Blind evaluation ${evaluation}`;
	const scope = payloadValue(job, 'scope');
	if (typeof scope === 'string') return SCOPE_NAMES[scope] ?? `Runs: ${scope}`;
	if (payloadValue(job, 'rerun') === true) return 'Rerun all';
	if (typeof payloadValue(job, 'movies') === 'number') return 'Run selected movies';
	return 'Batch';
}

/** "Movies: 148" from the children's total (or the payload's count while none is known). */
export function batchSize(job: Pick<Job, 'payload' | 'children'>): string {
	const total = job.children?.total ?? payloadValue(job, 'movies');
	return `Movies: ${typeof total === 'number' ? total : 0}`;
}

export const SEGMENT_ORDER = ['succeeded', 'running', 'queued', 'failed', 'cancelled'] as const;

/** The batch bar's segments, each a share of the whole, in a fixed order; empty ones out. */
export function batchSegments(
	children: JobChildren | null | undefined
): { state: (typeof SEGMENT_ORDER)[number]; count: number; share: number }[] {
	if (!children || children.total <= 0) return [];
	return SEGMENT_ORDER.filter((state) => children[state] > 0).map((state) => ({
		state,
		count: children[state],
		share: children[state] / children.total
	}));
}

/** A batch's result: "Succeeded: 147 of 148 · Failed: 1" once done; while it runs, its children
 *  by state, each once so the parts add up to the total: "Succeeded: 12 · Running: 1 · Queued:
 *  8" (a part at zero is left out). */
export function batchResult(job: Pick<Job, 'state' | 'children'>): {
	text: string;
	tone: 'bad' | null;
} {
	const c = job.children;
	if (!c) return { text: '', tone: null };
	const underWay = job.state === 'running' || job.state === 'queued';
	const parts = SEGMENT_ORDER.filter((state) => c[state] > 0).map(
		(state) => `${STATE_WORDS[state]}: ${c[state]}`
	);
	if (underWay) return { text: parts.join(' · '), tone: null };
	const rest = [
		`Succeeded: ${c.succeeded} of ${c.total}`,
		...(c.failed ? [`Failed: ${c.failed}`] : []),
		...(c.cancelled ? [`Canceled: ${c.cancelled}`] : [])
	];
	return { text: rest.join(' · '), tone: c.failed ? 'bad' : null };
}

// ── Results ─────────────────────────────────────────────────────────────

type Result = Record<string, unknown>;

function record(value: unknown): Result | null {
	return value && typeof value === 'object' && !Array.isArray(value) ? (value as Result) : null;
}

function num(value: unknown): number | null {
	return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

const WRITE_OUTCOMES: Record<string, string> = {
	written: 'Deployed',
	already_in_place: 'Already in place',
	already_deployed: 'Already in place',
	removed: 'Removed'
};

/** A finished job's result in one line, from its own `result`, by kind; a failed job's error.
 *  An empty line for a kind it does not know. */
export function resultLine(
	job: Pick<Job, 'kind' | 'state' | 'result' | 'error' | 'attempt' | 'max_attempts'>
): { text: string; tone: 'bad' | null } {
	if (job.state === 'failed') {
		const attempt = job.max_attempts > 1 ? ` · Attempt: ${job.attempt} of ${job.max_attempts}` : '';
		return { text: `${job.error ? phrase(job.error) : 'Failed'}${attempt}`, tone: 'bad' };
	}
	if (job.state !== 'succeeded') return { text: '', tone: null };
	const r = record(job.result);
	if (!r) return { text: '', tone: null };
	const skipped = skipReason(r);
	if (skipped !== null) {
		return { text: skipped ? `Skipped: ${skipped}` : 'Skipped', tone: null };
	}
	const text = (() => {
		switch (job.kind) {
			case 'poster_run':
			case 'poster_run_masked': {
				if (r.run_type === 'unranked') {
					const [posters, designs] = [num(r.posters), num(r.designs)];
					return posters !== null && designs !== null
						? `Posters: ${posters} · Designs: ${designs}`
						: '';
				}
				const counts = record(r.counts);
				const ranked = num(counts?.ranked);
				const downloaded = num(counts?.downloaded);
				return ranked !== null && downloaded !== null ? `Ranked: ${ranked} of ${downloaded}` : '';
			}
			case 'library_sync': {
				const listed = num(r.movies_listed);
				if (listed === null) return '';
				const changed = (num(r.created) ?? 0) + (num(r.updated) ?? 0) + (num(r.retired) ?? 0);
				return `Movies: ${listed} · Changed: ${changed}`;
			}
			case 'db_backup': {
				if (r.kind === 'manual') return 'Manual backup';
				const kept = num(r.kept);
				const keep = num(r.keep);
				// A job from before the count was recorded knows the limit alone.
				if (kept === null) return keep === null ? '' : `Limit: ${keep}`;
				return keep === null ? `Backups kept: ${kept}` : `Backups kept: ${kept} · Limit: ${keep}`;
			}
			case 'retention': {
				const count = num(r.count);
				if (count === null) return '';
				const size = num(r.bytes);
				return count > 0 && size
					? `Deleted: ${count} · Freed: ${formatBytes(size)}`
					: `Deleted: ${count}`;
			}
			case 'health_check': {
				const checks = num(r.checks);
				const failed = num(r.failed) ?? 0;
				return checks === null ? '' : `Checks passed: ${checks - failed} of ${checks}`;
			}
			case 'poster_deploy':
				return typeof r.outcome === 'string' ? (WRITE_OUTCOMES[r.outcome] ?? '') : '';
			case 'poster_restore':
				return r.outcome === 'written' || r.outcome === 'removed'
					? 'Restored'
					: typeof r.outcome === 'string'
						? (WRITE_OUTCOMES[r.outcome] ?? '')
						: '';
			case 'poster_recovery': {
				const checked = num(r.checked);
				const restored = num(r.restored);
				if (checked === null || restored === null) return '';
				const backfilled = num(r.backfilled) ?? 0;
				return backfilled > 0
					? `Restored: ${restored} · Backed up: ${backfilled}`
					: `Restored: ${restored} · Checked: ${checked}`;
			}
			case 'taste_rebuild': {
				const movies = num(r.movies);
				return movies === null ? '' : `Posters: ${movies}`;
			}
			case 'taste_seed': {
				const exemplars = num(r.exemplars);
				return exemplars === null ? '' : `Posters: ${exemplars}`;
			}
			case 'taste_map': {
				const rows = num(r.rows);
				return rows === null ? '' : `Posters: ${rows}`;
			}
			default:
				return '';
		}
	})();
	return { text, tone: null };
}

// ── A run's stages ──────────────────────────────────────────────────────

export interface StagePart {
	name: string;
	seconds: number;
	share: number;
	from: number | null;
	to: number | null;
}

/** A run's stages as the detail panel draws them: plain names (the style features and the
 *  style gate are one "Style"), each stage's seconds and share of the whole, and the posters
 *  that went in and came out. Empty when the result has no stages. */
export function stageParts(result: unknown): StagePart[] {
	const stages = record(result)?.stages;
	if (!Array.isArray(stages)) return [];
	const parts: StagePart[] = [];
	let before: number | null = null;
	for (const raw of stages) {
		const stage = record(raw);
		if (!stage || typeof stage.stage !== 'string') continue;
		const name = stageName(stage.stage);
		const seconds = Math.max(0, num(stage.seconds) ?? 0);
		const survivors = num(stage.survivors);
		const last = parts.at(-1);
		if (last && last.name === name) {
			last.seconds += seconds;
			last.to = survivors ?? last.to;
		} else {
			parts.push({ name, seconds, share: 0, from: before, to: survivors });
		}
		if (survivors !== null) before = survivors;
	}
	const total = parts.reduce((sum, part) => sum + part.seconds, 0);
	for (const part of parts) part.share = total > 0 ? part.seconds / total : 0;
	return parts;
}

/** "Posters: 12 → 1", or "Posters: 12" when nothing was removed. */
export function stageCount(part: Pick<StagePart, 'from' | 'to'>): string {
	if (part.to === null) return '';
	if (part.from === null || part.from === part.to) return `Posters: ${part.to}`;
	return `Posters: ${part.from} → ${part.to}`;
}

/** What the detail panel's buttons ask the page to do. */
export type DetailAction = 'cancel' | 'retry' | 'dismiss' | 'retry_failed';

export function runIdOf(job: Pick<Job, 'kind' | 'result'>): number | null {
	if (job.kind !== 'poster_run') return null;
	return num(record(job.result)?.run_id);
}

export function evaluationIdOf(job: Pick<Job, 'payload'>): number | null {
	return num(payloadValue(job, 'evaluation_id'));
}

// ── Day headers ─────────────────────────────────────────────────────────

/** The local day a moment falls on, as "YYYY-MM-DD". */
export function localDay(iso: string, timeZone?: string): string {
	const parts = new Intl.DateTimeFormat('en-CA', {
		timeZone,
		year: 'numeric',
		month: '2-digit',
		day: '2-digit'
	}).formatToParts(new Date(iso));
	const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
	return `${get('year')}-${get('month')}-${get('day')}`;
}

/** "Today", "Yesterday", then the date ("Dec 14", with the year when it is not this one). */
export function dayHeader(day: string, now: Date = new Date(), timeZone?: string): string {
	const today = localDay(now.toISOString(), timeZone);
	const yesterday = localDay(new Date(now.getTime() - 86_400_000).toISOString(), timeZone);
	if (day === today) return 'Today';
	if (day === yesterday) return 'Yesterday';
	return formatDayKey(day, undefined, { year: !today.startsWith(day.slice(0, 4)) });
}

/** The day a job sits under: when it started, or when it was queued. */
export function jobDay(job: Pick<Job, 'started_at' | 'created_at'>, timeZone?: string): string {
	return localDay(job.started_at ?? job.created_at, timeZone);
}

/** Group jobs under their day, one group a day, the newest day first. Within a day the order
 *  is the list's own: by number, where a retried job stands among its old neighbours with a
 *  new start. */
export function byDay<T extends Pick<Job, 'started_at' | 'created_at'>>(
	jobs: T[],
	timeZone?: string
): { day: string; jobs: T[] }[] {
	const groups: Record<string, T[]> = {};
	for (const job of jobs) (groups[jobDay(job, timeZone)] ??= []).push(job);
	return Object.keys(groups)
		.sort()
		.reverse()
		.map((day) => ({ day, jobs: groups[day]! }));
}

// ── Issues ──────────────────────────────────────────────────────────────

const CONNECTION_NAMES: Record<string, string> = {
	radarr: 'Radarr',
	tmdb: 'TMDB',
	fanart: 'fanart.tv',
	mediux: 'Mediux'
};
const CONNECTION_STATUS: Record<string, string> = {
	not_set: 'Not set',
	unreachable: 'Unreachable',
	key_refused: 'Key refused',
	error: 'Error',
	key_unreadable: 'Key unreadable'
};

export type IssueAction = 'general' | 'connections' | 'retry_dismiss' | 'health' | 'backups' | null;

/** An issue in one line, and which buttons it offers. */
export function issueLine(
	issue: WorkerIssue,
	formatDate: (iso: string) => string = (iso) => formatDay(iso)
): { text: string; action: IssueAction } {
	switch (issue.kind) {
		case 'connection':
			return {
				text: `${CONNECTION_NAMES[issue.connection_kind ?? ''] ?? 'Connection'}: ${
					CONNECTION_STATUS[issue.connection_status ?? ''] ?? 'Failed'
				}`,
				action: 'connections'
			};
		case 'developer_mode':
			return { text: 'Developer mode: On', action: 'general' };
		case 'library_folders':
			return { text: 'Library folders: Not set', action: 'connections' };
		case 'failed_job':
		case 'retry_waiting': {
			const job = issue.job;
			if (!job) return { text: '', action: null };
			const what = [kindLabel(job.kind), subjectLabel(job.subject)].filter(Boolean).join(' · ');
			const word = issue.kind === 'failed_job' ? 'Failed' : 'Retrying';
			// A job allowed one attempt says nothing about attempts, as the Result column.
			const attempt =
				job.max_attempts > 1 ? ` · Attempt: ${job.attempt} of ${job.max_attempts}` : '';
			return {
				text: `${what}: ${word} · Job ${job.id}${attempt}`,
				action: issue.kind === 'failed_job' ? 'retry_dismiss' : null
			};
		}
		case 'health_check':
			return {
				text: `Health check: Failed · Checks: ${issue.failed_checks ?? 0}`,
				action: 'health'
			};
		case 'backup':
			return {
				text: `Database backup: Overdue · Newest: ${
					issue.backup_newest_at ? formatDate(issue.backup_newest_at) : 'None'
				}`,
				action: 'backups'
			};
	}
}

// ── A running job, in the status panel ──────────────────────────────────

/** "Run · Deadpool (2016) · Reading text": its kind, its movie, its stage in plain words. */
export function activeLine(job: Pick<Job, 'kind' | 'subject' | 'progress'>): string {
	return [kindLabel(job.kind), subjectLabel(job.subject), progressStage(job.progress)]
		.filter(Boolean)
		.join(' · ');
}

// ── The address ─────────────────────────────────────────────────────────

export type StateChip = 'all' | 'active' | 'failed';
export type TypeChip = 'runs' | 'maintenance';

/** The kinds the "Runs" chip covers; "Maintenance" is every other kind. */
export const RUN_KINDS: readonly string[] = [
	'batch',
	'poster_run',
	'poster_run_masked',
	'poster_deploy',
	'poster_restore'
];

export const STATE_CHIP_STATES: Record<Exclude<StateChip, 'all'>, JobState[]> = {
	active: ['queued', 'running'],
	failed: ['failed']
};

const ALL_STATES: readonly JobState[] = ['queued', 'running', 'succeeded', 'failed', 'cancelled'];

export interface ActivityView {
	/** The states to list; empty is every state. */
	states: JobState[];
	/** The kinds to list; empty is every kind. */
	kinds: string[];
	type: TypeChip | null;
	q: string;
	page: number;
	job: number | null;
}

function positive(value: string | null): number | null {
	if (value === null || !/^\d{1,10}$/.test(value)) return null;
	const n = Number(value);
	return n >= 1 ? n : null;
}

/** The view an address names. `?state=` and `?kind=` may repeat; a single `?state=succeeded`
 *  or `?kind=poster_run` from an older link still filters. `?type=` is a Type chip. */
export function viewFromParams(
	params: Pick<URLSearchParams, 'get' | 'getAll'>,
	knownKinds: readonly string[]
): ActivityView {
	const states = [
		...new Set(params.getAll('state').filter((s) => ALL_STATES.includes(s as JobState)))
	] as JobState[];
	const kinds = [...new Set(params.getAll('kind').filter((k) => knownKinds.includes(k)))];
	const type = params.get('type');
	return {
		states,
		kinds,
		type: type === 'runs' || type === 'maintenance' ? type : null,
		q: (params.get('q') ?? '').slice(0, 200),
		page: positive(params.get('page')) ?? 1,
		job: positive(params.get('job'))
	};
}

export function paramsFromView(view: ActivityView): URLSearchParams {
	const params = new URLSearchParams();
	for (const state of view.states) params.append('state', state);
	for (const kind of view.kinds) params.append('kind', kind);
	if (view.type) params.set('type', view.type);
	if (view.q.trim()) params.set('q', view.q.trim());
	if (view.page > 1) params.set('page', String(view.page));
	if (view.job) params.set('job', String(view.job));
	return params;
}

/** Which State chip the view's states are, or null for a filter no chip names. */
export function stateChip(states: readonly JobState[]): StateChip | null {
	if (states.length === 0) return 'all';
	const sorted = [...states].sort().join(',');
	if (sorted === 'queued,running') return 'active';
	if (sorted === 'failed') return 'failed';
	return null;
}

/** The kinds a list request asks for: the Type chip's, or the address's own. */
export function kindsFor(view: ActivityView, knownKinds: readonly string[]): string[] {
	if (view.type === 'runs') return [...RUN_KINDS];
	if (view.type === 'maintenance') return knownKinds.filter((k) => !RUN_KINDS.includes(k));
	return view.kinds;
}
