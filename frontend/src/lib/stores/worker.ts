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

/** Whether an answer to read `seq` would be shown now (no newer one is shown yet). */
export function canApplyWorkerRead(seq: number): boolean {
	return seq >= applied;
}

/** A page that shows rows beside the worker (Activity) reads the worker itself, together
 *  with its rows, so the two never tell different moments. While one is registered, every
 *  read goes through it, the top bar's poll included. */
let pagedReader: (() => Promise<void>) | null = null;

/** The page's reader as registered now (it can change while a read is awaited). */
function currentReader(): (() => Promise<void>) | null {
	return pagedReader;
}

/** Register the page's reader; returns the function that removes it. */
export function readWorkerThrough(reader: () => Promise<void>): () => void {
	pagedReader = reader;
	return () => {
		if (pagedReader === reader) pagedReader = null;
	};
}

/** Read the worker now and show it (through the page's reader, when one is registered). */
export async function readWorker(): Promise<void> {
	if (pagedReader) return pagedReader();
	const { seq, answer } = beginWorkerRead();
	const result = await answer;
	// A page that pairs reads opened while this one was asked: it shows the worker only with
	// its rows, so this answer is read again through it rather than shown alone.
	const reader = currentReader();
	if (reader) return reader();
	applyWorkerRead(seq, result);
}
