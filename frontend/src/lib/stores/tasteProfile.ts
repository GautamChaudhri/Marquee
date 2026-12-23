/** Whether a run may start. A run needs the taste profile, so every control that queues one
 *  asks `mayRun()` first: with no profile it opens the "No taste profile" dialog (mounted once,
 *  in the layout) and answers false. The API refuses such a run too; the client opens the same
 *  dialog on that refusal, so a profile lost in between is said the same way. */
import { writable } from 'svelte/store';
import { api, call, NO_TASTE_PROFILE, onRefusal } from '#lib/api/client.ts';

export const noTasteProfile = writable(false);

onRefusal((code) => {
	if (code === NO_TASTE_PROFILE) noTasteProfile.set(true);
});

/** When the answer cannot be read the run is let through: the API decides. */
export async function profileReady(): Promise<boolean> {
	const result = await call(api.GET('/api/taste'));
	return !result.ok || result.data.profile_ready;
}

export async function mayRun(): Promise<boolean> {
	if (await profileReady()) return true;
	noTasteProfile.set(true);
	return false;
}
