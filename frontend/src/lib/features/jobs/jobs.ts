/** What the pages say about a job, and following one until it ends. */
import { api, call } from '#lib/api/client.ts';
import type { Job, JobState } from '#lib/api/types.ts';
import { phrase } from '#lib/format.ts';
import { poll } from '#lib/poll.ts';

export const FINAL_STATES: readonly JobState[] = ['succeeded', 'failed', 'cancelled'];
export const ACTIVE_STATES: readonly JobState[] = ['queued', 'running'];

export function isFinal(state: JobState): boolean {
	return FINAL_STATES.includes(state);
}

/** The API's own rules for the two buttons, as the routes enforce them. */
export function canCancel(job: Pick<Job, 'state' | 'cancel_requested'>): boolean {
	return job.state === 'queued' || (job.state === 'running' && !job.cancel_requested);
}

export function canRetry(job: Pick<Job, 'state'>): boolean {
	return job.state === 'failed' || job.state === 'cancelled';
}

/** Each state in a word, the same one on every page. */
export const STATE_WORDS: Record<JobState, string> = {
	queued: 'Queued',
	running: 'Running',
	succeeded: 'Succeeded',
	failed: 'Failed',
	cancelled: 'Canceled'
};

const KIND_LABELS: Record<string, string> = {
	library_sync: 'Library sync',
	poster_run: 'Run',
	poster_run_masked: 'Blind run',
	poster_deploy: 'Deploy',
	poster_restore: 'Restore',
	poster_recovery: 'Missing poster recovery',
	poster_large: 'Large poster copies',
	taste_rebuild: 'Taste rebuild',
	taste_seed: 'Taste profile build',
	taste_map: 'Taste map',
	gpu_selftest: 'GPU self-test',
	db_backup: 'Database backup',
	retention: 'Retention',
	health_check: 'Health check',
	batch: 'Batch'
};

const KIND_ICONS: Record<string, string> = {
	library_sync: 'refresh',
	poster_run: 'film',
	poster_run_masked: 'eye',
	poster_deploy: 'upload',
	poster_restore: 'undo',
	poster_recovery: 'image',
	poster_large: 'maximize',
	taste_rebuild: 'taste',
	taste_seed: 'taste',
	taste_map: 'map',
	gpu_selftest: 'cpu',
	db_backup: 'database',
	retention: 'trash',
	health_check: 'heart',
	batch: 'layers'
};

/** The icon beside a kind's name. */
export function kindIcon(kind: string): string {
	return KIND_ICONS[kind] ?? 'activity';
}

/** Every job kind the API knows, for the Activity page's filter. */
export const KIND_NAMES: readonly string[] = Object.keys(KIND_LABELS);

export function kindLabel(kind: string): string {
	return KIND_LABELS[kind] ?? kind.replaceAll('_', ' ');
}

/** The movie a job is about, as "Title (Year)", or null when it names none. */
export function subjectLabel(subject: Job['subject']): string | null {
	if (!subject) return null;
	return subject.year ? `${subject.title} (${subject.year})` : subject.title;
}

/** A run's stages in plain words, by the engine's names for them. */
const STAGE_NAMES: Record<string, string> = {
	fetch: 'Download',
	sha256: 'Duplicates',
	designs: 'Designs',
	phash: 'Duplicates',
	'gate-resolution': 'Resolution',
	'style-features': 'Style',
	'gate-style': 'Style',
	ocr: 'Reading text',
	'detail-features': 'Detail',
	'neutral-order': 'Neutral order',
	rank: 'Ranking',
	output: 'Output'
};

export function stageName(stage: string): string {
	return STAGE_NAMES[stage] ?? phrase(stage);
}

/** What a running job is at: a run reports "<stage> start", "<stage> progress", and
 *  "<stage> end", any other job its own words. */
export function progressStage(progress: Job['progress']): string {
	const message = progress?.message ?? '';
	return stageName(message.replace(/^(\S+) (start|progress|end)$/, '$1'));
}

/** Why a job that ended well did nothing: '' when it did not say, null when it did its work.
 *  Three jobs name the reason three ways: `skipped` itself, `reason`, or `note`. */
export function skipReason(result: unknown): string | null {
	if (!result || typeof result !== 'object') return null;
	const { skipped, reason, note } = result as Record<string, unknown>;
	if (!skipped) return null;
	const why = [skipped, reason, note].find((text) => typeof text === 'string' && text !== '');
	return typeof why === 'string' ? phrase(why) : '';
}

function skippedLine(result: unknown): string | null {
	const reason = skipReason(result);
	return reason === null ? null : reason ? `Skipped: ${reason}` : 'Skipped';
}

type Described = Pick<Job, 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>;

/** What there is to say of a job beyond its state's own word: how far it is, why it failed or
 *  did nothing, or that it is being canceled. Null when the word says it all. */
function stateDetail(job: Described): string | null {
	switch (job.state) {
		case 'running': {
			const p = job.progress;
			const count = p?.total ? `${p.current ?? 0} of ${p.total}` : '';
			return [count, progressStage(p)].filter(Boolean).join(' · ') || null;
		}
		case 'succeeded':
			return skippedLine(job.result);
		case 'failed':
			return job.error ? phrase(job.error) : null;
		default:
			return null;
	}
}

const canceling = (job: Described) => job.state === 'running' && job.cancel_requested;

/** One line for a job's state: "Running · 3 of 10 · Reading text", "Succeeded · Skipped: Up to
 *  date", "Failed · The GPU process died". */
export function describeJob(job: Described): string {
	if (canceling(job)) return 'Canceling';
	return [STATE_WORDS[job.state], stateDetail(job)].filter(Boolean).join(' · ');
}

/** A job in one line, by what it is to the page that started it: "Sync: Queued · Job 12". */
export function jobLine(
	label: string,
	job: Pick<Job, 'id' | 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>
): string {
	return `${label}: ${describeJob(job)} · Job ${job.id}`;
}

/** The line under an open job's title, only when it adds to the state's badge; a failed job's
 *  error is shown on its own. */
export function detailHeadline(job: Described): string | null {
	if (canceling(job)) return 'Canceling';
	return job.state === 'failed' ? null : stateDetail(job);
}

/** An open job's error: a job queued or running again shows what ended its last attempt. */
export function errorLine(job: Pick<Job, 'state' | 'error'>): string | null {
	if (!job.error) return null;
	const error = phrase(job.error);
	return isFinal(job.state) ? error : `Last attempt: ${error}`;
}

/** A job's event in words: "Retry scheduled", "Canceled". */
export function eventLabel(type: string): string {
	return type === 'cancelled' ? STATE_WORDS.cancelled : phrase(type.replaceAll('_', ' '));
}

/** What an event recorded: a stage in plain words, or its own message. */
export function eventMessage(event: { type: string; message: string | null }): string | null {
	if (!event.message) return null;
	if (event.type !== 'progress') return phrase(event.message);
	return progressStage({ current: null, total: null, message: event.message });
}

/** Read a job every `intervalMs` until it reaches a final state; `onUpdate` sees each read,
 *  `onError` each failed read. Returns a function that stops following it. */
export function followJob(
	jobId: number,
	onUpdate: (job: Job) => void,
	onError: (message: string) => void = () => {},
	intervalMs = 2000
): () => void {
	let stopped = false;
	let stop: () => void = () => {};
	stop = poll(async () => {
		const result = await call(
			api.GET('/api/jobs/{job_id}', { params: { path: { job_id: jobId } } })
		);
		// Stopped while this answer was on its way: nobody follows the job any more.
		if (stopped) return;
		if (!result.ok) {
			onError(result.message);
			return;
		}
		onUpdate(result.data);
		if (isFinal(result.data.state)) stop();
	}, intervalMs);
	return () => {
		stopped = true;
		stop();
	};
}
