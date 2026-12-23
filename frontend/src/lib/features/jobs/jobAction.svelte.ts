/** A button that queues a job and follows it to the end: "Sync now", and the Settings page's
 *  "Run now" and "Back up now". The button spins from the press until the job ends, not only
 *  while the request is sent, and a toast names the job's end. */
import type { Job } from '#lib/api/types.ts';
import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
import { toast } from '#lib/stores/toast.ts';

type Queued = { ok: true; data: Job } | { ok: false; message: string };

export class JobAction {
	job = $state<Job | null>(null);
	note = $state<string | null>(null);
	#busy = $state(false);
	#stop: () => void = () => {};
	// Moves on with every start and stop: an answer to an earlier one is left out.
	#turn = 0;
	readonly #request: () => Promise<Queued>;
	readonly #label: string;
	readonly #ended: (job: Job) => void;

	readonly active = $derived(this.#busy || (this.job !== null && !isFinal(this.job.state)));

	/** What the toast says of a job that did its work, in place of "Done". */
	readonly #done: string | null;

	/** `request` queues the job (202) or answers the one already active (200); `label`
	 *  starts the toast ("Sync: Done"); `ended` runs for every job that reaches a final state. */
	constructor(
		request: () => Promise<Queued>,
		label: string,
		ended: (job: Job) => void = () => {},
		done: string | null = null
	) {
		this.#request = request;
		this.#label = label;
		this.#ended = ended;
		this.#done = done;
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
			this.note = result.message;
			toast(result.message, 'bad');
			return;
		}
		this.job = result.data;
		this.#stop();
		this.#stop = followJob(result.data.id, (job) => {
			this.job = job;
			if (isFinal(job.state)) {
				const line = describeJob(job);
				const said = line === 'Done' && this.#done ? this.#done : line;
				toast(`${this.#label}: ${said}`, job.state === 'succeeded' ? 'good' : 'bad');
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
