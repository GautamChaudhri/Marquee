/** A button that queues a job and follows it to the end: "Sync now", and the Settings page's
 *  "Run now" and "Back up now". The button spins from the press until the job ends, not only
 *  while the request is sent, and a toast names the job's end. A refused request is said once,
 *  by `note`: the page shows it beside the button. */
import type { Job } from '#lib/api/types.ts';
import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
import { toast } from '#lib/stores/toast.ts';

type Queued = { ok: true; data: Job } | { ok: false; message: string };

export class JobAction {
	job = $state<Job | null>(null);
	/** Why the last press queued nothing: "Not queued: …". */
	note = $state<string | null>(null);
	#busy = $state(false);
	#stop: () => void = () => {};
	// Moves on with every start and stop: an answer to an earlier one is left out.
	#turn = 0;
	readonly #request: () => Promise<Queued>;
	readonly #label: string;
	readonly #ended: (job: Job) => void;

	readonly active = $derived(this.#busy || (this.job !== null && !isFinal(this.job.state)));

	/** `request` queues the job (202) or answers the one already active (200); `label`
	 *  starts the toast ("Sync: Succeeded"); `ended` runs for every job that reaches a final state. */
	constructor(request: () => Promise<Queued>, label: string, ended: (job: Job) => void = () => {}) {
		this.#request = request;
		this.#label = label;
		this.#ended = ended;
	}

	/** Queue the job; `onEnd` sees it once it reaches a final state. */
	async start(onEnd: (job: Job) => void = () => {}): Promise<void> {
		const mine = ++this.#turn;
		this.#busy = true;
		this.note = null;
		const result = await this.#request();
		if (mine !== this.#turn) return;
		this.#busy = false;
		if (!result.ok) {
			this.job = null;
			this.note = `Not queued: ${result.message}`;
			return;
		}
		this.#follow(result.data, onEnd);
	}

	/** Follow a job that is already queued or running, found by a read: nothing is sent. */
	follow(job: Job): void {
		this.#turn += 1;
		this.note = null;
		this.#follow(job, () => {});
	}

	#follow(queued: Job, onEnd: (job: Job) => void): void {
		this.job = queued;
		this.#stop();
		this.#stop = followJob(queued.id, (job) => {
			this.job = job;
			if (isFinal(job.state)) {
				toast(`${this.#label}: ${describeJob(job)}`, job.state === 'succeeded' ? 'good' : 'bad');
				this.#ended(job);
				onEnd(job);
			}
		});
	}

	/** Stop following the job, and leave out the answer to a request still on its way (the
	 *  page is going away). */
	stop(): void {
		this.#turn += 1;
		this.#busy = false;
		this.#stop();
	}
}
