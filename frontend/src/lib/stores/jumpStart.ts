/** Jump start, as the API last gave it: the guided start of an installation with too few
 *  hand-picked posters for a first taste profile. Null until it is read. The layout reads it
 *  when the shell shows, the Review list reads it with itself while it is active, and an answer
 *  or an undo is followed by a read. Reads are numbered as the Review count's are, so an older
 *  answer never takes a newer one's place. */
import { writable } from 'svelte/store';
import { api, call, type ApiResult } from '#lib/api/client.ts';
import type { JumpStart, RunType } from '#lib/api/types.ts';

export const jumpStart = writable<JumpStart | null>(null);

let issued = 0;
let applied = 0;

function show(seq: number, status: JumpStart) {
	if (seq < applied) return;
	applied = seq;
	jumpStart.set(status);
}

export async function refreshJumpStart(): Promise<ApiResult<JumpStart>> {
	const seq = ++issued;
	const result = await call(api.GET('/api/jump-start'));
	if (result.ok) show(seq, result.data);
	return result;
}

/** What a change answers is where jump start stands after it, so it goes before every read
 *  still on its way: one of those may have been answered before the change. */
async function change(request: Promise<ApiResult<JumpStart>>): Promise<ApiResult<JumpStart>> {
	const result = await request;
	if (result.ok) show(++issued, result.data);
	return result;
}

/** Start it, or go on where it stopped. `handPicked`: whether the library's posters are the
 *  owner's own choices; null leaves the stored answer. */
export function startJumpStart(handPicked: boolean | null) {
	return change(call(api.POST('/api/jump-start/start', { body: { hand_picked: handPicked } })));
}

export function stopJumpStart() {
	return change(call(api.POST('/api/jump-start/stop')));
}

/** The profile is built: save the run type chosen, which ends it. */
export function finishJumpStart(runType: RunType) {
	return change(call(api.POST('/api/jump-start/finish', { body: { run_type: runType } })));
}
