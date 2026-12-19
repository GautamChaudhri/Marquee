/** The worker's state, read in one place for the top bar's badge and the Activity page, so
 *  whatever either one reads, both show. Reads are numbered: an answer to an older request
 *  that arrives after a newer one is dropped, so the state never steps back. */
import { writable } from 'svelte/store';
import { api, call } from '#lib/api/client.ts';
import type { WorkerInfo } from '#lib/api/types.ts';

export interface WorkerRead {
	info: WorkerInfo | null;
	/** The last read failed: the API did not answer. */
	unreachable: boolean;
}

export const worker = writable<WorkerRead>({ info: null, unreachable: false });

type Answer = { ok: true; data: WorkerInfo } | { ok: false; message: string };

let issued = 0;
let applied = 0;

/** Start a read; `apply` its answer when it comes, alone or beside other answers that should
 *  change the page at the same moment. */
export function beginWorkerRead(): { seq: number; answer: Promise<Answer> } {
	const seq = ++issued;
	return { seq, answer: call(api.GET('/api/worker')) as Promise<Answer> };
}

/** Show an answer, unless a newer one is already shown. Returns whether it was shown. */
export function applyWorkerRead(seq: number, answer: Answer): boolean {
	if (seq < applied) return false;
	applied = seq;
	worker.update((current) =>
		answer.ok ? { info: answer.data, unreachable: false } : { ...current, unreachable: true }
	);
	return true;
}

/** Read the worker now and show it. */
export async function readWorker(): Promise<void> {
	const { seq, answer } = beginWorkerRead();
	applyWorkerRead(seq, await answer);
}
