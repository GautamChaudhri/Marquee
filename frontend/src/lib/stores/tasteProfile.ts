/** Whether a run may start. A run needs the taste profile (an unranked one does not), so every
 *  control that queues one asks `mayRun()` first: with no profile it opens the "No taste profile" dialog (mounted once,
 *  in the layout) and answers false. The API refuses such a run too; the client opens the same
 *  dialog on that refusal, so a profile lost in between is said the same way. The dialog opens
 *  only on the page that asked; a run asked for there may start wherever the owner is by then. */
import { writable } from 'svelte/store';
import { api, call, NO_TASTE_PROFILE, onRefusal } from '#lib/api/client.ts';
import { stillHere } from '#lib/stillHere.ts';

export const noTasteProfile = writable(false);

onRefusal((code) => {
	if (code === NO_TASTE_PROFILE) noTasteProfile.set(true);
});

/** When the answer cannot be read the run is let through: the API decides. */
export async function profileReady(): Promise<boolean> {
	const result = await call(api.GET('/api/taste'));
	return !result.ok || result.data.profile_ready;
}

/** Whether runs are unranked, by the setting: such a run ranks nothing, so it needs no profile. */
async function runsUnranked(): Promise<boolean> {
	const result = await call(api.GET('/api/settings'));
	return result.ok && result.data.values?.run_type === 'unranked';
}

/** `wanted` says whether what asked is still wanted when the answer comes. */
export async function mayRun(wanted: () => boolean = () => true): Promise<boolean> {
	const here = stillHere();
	const ready = (await profileReady()) || (await runsUnranked());
	if (!wanted()) return false;
	if (!ready && here()) noTasteProfile.set(true);
	return ready;
}
