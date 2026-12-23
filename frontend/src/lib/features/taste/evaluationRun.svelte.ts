/** The blind evaluation running now: started from the page or its popup, followed to its end
 *  by its batch job, and read again for its progress on every step. One per page, shared by
 *  the status row's button, the outcome card, and the Evaluation popup. */
import { api, call } from '#lib/api/client.ts';
import type { Evaluation, Job } from '#lib/api/types.ts';
import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
import { mayRun } from '#lib/stores/tasteProfile.ts';
import { toast } from '#lib/stores/toast.ts';

export class EvaluationRun {
	running = $state<Evaluation | null>(null);
	batch = $state<Job | null>(null);
	/** What failed: a request that was refused, or a job that could not be read. */
	note = $state<string | null>(null);
	busy = $state(false);
	confirming = $state(false);
	#fromStatus = $state<Evaluation | null>(null);
	#following: number | null = null;
	#stop: () => void = () => {};
	#gone = false;
	#onFinished: () => void;

	constructor(onFinished: () => void) {
		this.#onFinished = onFinished;
	}

	/** The evaluation running now, if any. */
	get current(): Evaluation | null {
		const item = this.running ?? this.#fromStatus;
		return item && item.state === 'running' ? item : null;
	}

	/** Take the running evaluation the status reports, and follow it if nothing is yet. */
	sync(item: Evaluation | null | undefined) {
		this.#fromStatus = item ?? null;
		if (item && item.state === 'running' && this.#following === null && this.running === null) {
			this.#follow(item);
		}
	}

	/** Read the running evaluation again. A read that comes back after the batch ended is
	 *  dropped, so a finished evaluation never shows as running. */
	async #refresh(id: number) {
		const result = await call(
			api.GET('/api/taste/evaluations/{evaluation_id}', {
				params: { path: { evaluation_id: id } }
			})
		);
		if (result.ok && this.#following === id) this.running = result.data;
	}

	#follow(item: Evaluation) {
		if (item.job_id === null || item.job_id === undefined) return;
		this.#stop();
		this.#following = item.id;
		this.#stop = followJob(
			item.job_id,
			(job) => {
				this.batch = job;
				this.note = null;
				if (!isFinal(job.state)) {
					void this.#refresh(item.id);
					return;
				}
				this.#following = null;
				this.running = null;
				this.batch = null;
				this.#fromStatus = null;
				toast(
					`Blind evaluation ${item.id}: ${describeJob(job)}`,
					job.state === 'succeeded' ? 'good' : 'bad'
				);
				this.#onFinished();
			},
			(message) => (this.note = `Failed to load: ${message}`)
		);
	}

	/** Ask before starting, once a run may start at all. */
	async ask() {
		if (this.busy) return;
		this.busy = true;
		this.note = null;
		const allowed = await mayRun();
		this.busy = false;
		if (allowed) this.confirming = true;
	}

	async start() {
		if (this.busy) return;
		this.busy = true;
		this.note = null;
		const result = await call(api.POST('/api/taste/evaluations', { body: {} }));
		// The page that asked is gone: nothing there to follow it.
		if (this.#gone) return;
		this.busy = false;
		this.confirming = false;
		if (!result.ok) {
			this.note = `Not queued: ${result.message}`;
			return;
		}
		this.running = result.data.evaluation;
		this.batch = result.data.batch;
		this.#follow(result.data.evaluation);
	}

	/** The page is gone. */
	stop() {
		this.#gone = true;
		this.#stop();
	}
}
