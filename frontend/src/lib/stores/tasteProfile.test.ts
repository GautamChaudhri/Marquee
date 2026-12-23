import { get } from 'svelte/store';
import { afterEach, expect, it, vi } from 'vitest';
import { api, call } from '#lib/api/client.ts';
import { mayRun, noTasteProfile } from './tasteProfile';

afterEach(() => {
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	noTasteProfile.set(false);
});

function refusal(body: unknown, status = 409) {
	return Promise.resolve({ error: body, response: new Response(null, { status }) });
}

it('opens the dialog when the API refuses a run for want of a profile, and for nothing else', async () => {
	await call(refusal({ detail: 'the run is not awaiting review' }));
	expect(get(noTasteProfile)).toBe(false);
	const result = await call(
		refusal({ detail: 'No taste profile exists.', code: 'no_taste_profile' })
	);
	expect(result).toMatchObject({ ok: false, code: 'no_taste_profile' });
	expect(get(noTasteProfile)).toBe(true);
});

it('lets a run through when the status cannot be read: the API decides', async () => {
	expect(await mayRun()).toBe(true);
	expect(get(noTasteProfile)).toBe(false);
});

/** Answer the profile's status only once `answer` is called. */
function heldStatus(ready = false) {
	let answer = () => {};
	const held = new Promise<void>((resolve) => (answer = resolve));
	vi.spyOn(api, 'GET').mockImplementation((async () => {
		await held;
		return { data: { profile_ready: ready }, response: new Response(null, { status: 200 }) };
	}) as never);
	return answer;
}

it('says so where the run was asked for, and nowhere else', async () => {
	vi.stubGlobal('location', { pathname: '/movies/5' });
	let answer = heldStatus();
	let asked = mayRun();
	answer();
	expect(await asked).toBe(false);
	expect(get(noTasteProfile)).toBe(true);

	noTasteProfile.set(false);
	answer = heldStatus();
	asked = mayRun();
	vi.stubGlobal('location', { pathname: '/settings' });
	answer();
	expect(await asked).toBe(false);
	expect(get(noTasteProfile)).toBe(false);
});

it('lets an unranked run start without a profile', async () => {
	const settings = (run_type: string) =>
		vi.spyOn(api, 'GET').mockImplementation((async (path: string) => ({
			data: path === '/api/settings' ? { values: { run_type } } : { profile_ready: false },
			response: new Response(null, { status: 200 })
		})) as never);
	settings('unranked');
	expect(await mayRun()).toBe(true);
	expect(get(noTasteProfile)).toBe(false);
	settings('ranked');
	expect(await mayRun()).toBe(false);
	expect(get(noTasteProfile)).toBe(true);
});

it('still starts a run that was asked for on a page left since', async () => {
	vi.stubGlobal('location', { pathname: '/review/12' });
	const answer = heldStatus(true);
	const asked = mayRun();
	vi.stubGlobal('location', { pathname: '/review/13' });
	answer();
	expect(await asked).toBe(true);
	expect(get(noTasteProfile)).toBe(false);
});

it('opens nothing and starts nothing once the run is no longer wanted', async () => {
	let wanted = true;
	const answer = heldStatus(true);
	const asked = mayRun(() => wanted);
	wanted = false;
	answer();
	expect(await asked).toBe(false);
	expect(get(noTasteProfile)).toBe(false);
});

it('leaves out a refusal for a page already left', async () => {
	vi.stubGlobal('location', { pathname: '/movies/5' });
	const answered = call(refusal({ detail: 'No taste profile exists', code: 'no_taste_profile' }));
	vi.stubGlobal('location', { pathname: '/settings' });
	expect(await answered).toMatchObject({ ok: false, code: 'no_taste_profile' });
	expect(get(noTasteProfile)).toBe(false);
});
