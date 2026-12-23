import { afterEach, expect, it, vi } from 'vitest';
import { api } from '#lib/api/client.ts';
import { followJob } from './jobs';

afterEach(() => vi.restoreAllMocks());

/** Answer the job's next read only once the returned function is called. */
function heldRead(answer: { data?: unknown; status: number }) {
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	vi.spyOn(api, 'GET').mockImplementation((async () => {
		await held;
		return { data: answer.data, response: new Response(null, { status: answer.status }) };
	}) as never);
	return release;
}

const settled = () => new Promise((resolve) => setTimeout(resolve));

it.each([
	['an update', { data: { id: 7, state: 'succeeded' }, status: 200 }],
	['a failed read', { status: 500 }]
])('reports nothing more once it was stopped: %s on its way', async (_, answer) => {
	for (const stopped of [false, true]) {
		const release = heldRead(answer);
		const told = vi.fn();
		const stop = followJob(7, told, told);
		if (stopped) stop();
		release();
		await settled();
		expect(told).toHaveBeenCalledTimes(stopped ? 0 : 1);
		stop();
	}
});
