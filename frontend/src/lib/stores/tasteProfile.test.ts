import { get } from 'svelte/store';
import { afterEach, expect, it, vi } from 'vitest';
import { call } from '#lib/api/client.ts';
import { mayRun, noTasteProfile } from './tasteProfile';

afterEach(() => {
	vi.unstubAllGlobals();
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
