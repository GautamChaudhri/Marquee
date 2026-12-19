/** What the pages say about a job, and following one until it ends. */
import { api, call } from '#lib/api/client.ts';
import type { Job, JobState, WorkerInfo } from '#lib/api/types.ts';
import { poll } from '#lib/poll.ts';

export const FINAL_STATES: readonly JobState[] = ['succeeded', 'failed', 'cancelled'];
export const ACTIVE_STATES: readonly JobState[] = ['queued', 'running'];

/** The top bar's worker badge, in words: the worker's state, then how many jobs run and wait
 *  as Label: value ("Worker running · Active: 1 · Queued: 5"). `title` is the whole line, the
 *  badge's only text where it shows just its dot. */
export function workerLine(
	info: Pick<WorkerInfo, 'running' | 'running_jobs' | 'queued'> | null,
	failed: boolean
): { label: string; detail: string; title: string } {
	const label = failed
		? 'Worker unknown'
		: info === null
			? 'Worker…'
			: info.running
				? 'Worker running'
				: 'No worker';
	const detail =
		info === null
			? ''
			: [
					info.running_jobs ? `Active: ${info.running_jobs}` : '',
					info.queued ? `Queued: ${info.queued}` : ''
				]
					.filter(Boolean)
					.join(' · ');
	return { label, detail, title: detail ? `${label} · ${detail}` : label };
}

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

const KIND_LABELS: Record<string, string> = {
	library_sync: 'Library sync',
	poster_run: 'Run',
	poster_run_masked: 'Blind run',
	poster_deploy: 'Deploy',
	poster_restore: 'Restore',
	taste_rebuild: 'Taste rebuild',
	taste_map: 'Taste map',
	gpu_selftest: 'GPU self-test',
	db_backup: 'Database backup',
	retention: 'Retention',
	health_check: 'Health check',
	batch: 'Batch'
};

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

/** One line for a job's state: its progress while it runs, its error when it failed, and
 *  what it skipped when it stepped aside. */
export function describeJob(
	job: Pick<Job, 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>
): string {
	switch (job.state) {
		case 'queued':
			return 'Queued';
		case 'running': {
			if (job.cancel_requested) return 'Stopping…';
			const p = job.progress;
			const count = p && p.total ? `${p.current ?? 0}/${p.total}` : '';
			const parts = [count, p?.message ?? ''].filter(Boolean).join(' · ');
			return parts ? `Running · ${parts}` : 'Running';
		}
		case 'succeeded': {
			const skipped =
				job.result && typeof job.result === 'object' && 'skipped' in job.result
					? (job.result as { skipped: unknown }).skipped
					: null;
			return typeof skipped === 'string' && skipped ? `Done · skipped: ${skipped}` : 'Done';
		}
		case 'failed':
			return job.error ? `Failed · ${job.error}` : 'Failed';
		case 'cancelled':
			return 'Canceled';
	}
}

/** Extra status line under the job header, only when it adds detail beyond the state badge. */
export function detailHeadline(
	job: Pick<Job, 'state' | 'progress' | 'error' | 'result' | 'cancel_requested'>
): string | null {
	if (job.state === 'running') {
		if (job.cancel_requested) return 'Stopping…';
		const p = job.progress;
		const count = p && p.total ? `${p.current ?? 0}/${p.total}` : '';
		const parts = [count, p?.message ?? ''].filter(Boolean).join(' · ');
		return parts || null;
	}
	if (job.state === 'succeeded') {
		const skipped =
			job.result && typeof job.result === 'object' && 'skipped' in job.result
				? (job.result as { skipped: unknown }).skipped
				: null;
		return typeof skipped === 'string' && skipped ? `Skipped: ${skipped}` : null;
	}
	return null;
}

/** Read a job every `intervalMs` until it reaches a final state; `onUpdate` sees each read,
 *  `onError` each failed read. Returns a function that stops following it. */
export function followJob(
	jobId: number,
	onUpdate: (job: Job) => void,
	onError: (message: string) => void = () => {},
	intervalMs = 2000
): () => void {
	let stop: () => void = () => {};
	stop = poll(async () => {
		const result = await call(
			api.GET('/api/jobs/{job_id}', { params: { path: { job_id: jobId } } })
		);
		if (!result.ok) {
			onError(result.message);
			return;
		}
		onUpdate(result.data);
		if (isFinal(result.data.state)) stop();
	}, intervalMs);
	return () => stop();
}
