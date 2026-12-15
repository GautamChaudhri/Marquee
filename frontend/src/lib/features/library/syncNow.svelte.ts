/** "Sync now": queue a library sync and follow its job to the end. The Library page and the
 *  Settings page's Radarr card share it. The button spins from the press until the job ends,
 *  not only while the request is sent. */
import { api, call } from '#lib/api/client.ts';
import type { Job } from '#lib/api/types.ts';
import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
import { refreshConnections } from '#lib/stores/connections.ts';
import { toast } from '#lib/stores/toast.ts';

export class SyncNow {
	job = $state<Job | null>(null);
	note = $state<string | null>(null);
	#busy = $state(false);
	#stop: () => void = () => {};

	readonly syncing = $derived(this.#busy || (this.job !== null && !isFinal(this.job.state)));

	/** Queue the sync; `onEnd` sees the job once it reaches a final state. */
	async start(onEnd: (job: Job) => void = () => {}): Promise<void> {
		this.#busy = true;
		this.note = null;
		const result = await call(api.POST('/api/sync'));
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
				toast(`Sync: ${describeJob(job)}`, job.state === 'succeeded' ? 'good' : 'bad');
				// A sync records Radarr's check; the menu's mark follows it.
				void refreshConnections();
				onEnd(job);
			}
		});
	}

	/** Stop following the job (the page is going away). */
	stop(): void {
		this.#stop();
	}
}
