import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProxyTarget } from '#lib/server/proxy.ts';

vi.mock('#lib/server/env.ts', () => ({ apiUrl: () => 'http://api.test:8000' }));
const forward = vi.fn<(...args: [Request, string, string, ProxyTarget]) => Promise<Response>>(
	async () => Response.json({ ok: true })
);
vi.mock('#lib/server/proxy.ts', () => ({ forward }));

const { GET } = await import('./+server');

async function call(locals: App.Locals, path = '/api/worker') {
	const url = new URL(`http://localhost:3000${path}`);
	// Only what the handler reads; the hook has already decided the rest.
	const event = { request: new Request(url), url, locals } as unknown as Parameters<typeof GET>[0];
	return GET(event);
}

beforeEach(() => forward.mockClear());

describe('/api on the web server', () => {
	it('presents a script header credential in place of the session', async () => {
		await call({ scriptCredential: 'script-key', sessionToken: 'mqs_session' });
		expect(forward).toHaveBeenCalledOnce();
		expect(forward.mock.calls[0][3].credential).toBe('script-key');
	});

	it('presents the session when no header credential came', async () => {
		await call({ sessionToken: 'mqs_session' });
		expect(forward.mock.calls[0][3].credential).toBe('mqs_session');
	});

	it('forwards nothing without a credential, unless developer mode lets it in', async () => {
		expect((await call({})).status).toBe(401);
		expect(forward).not.toHaveBeenCalled();
		await call({ open: true });
		expect(forward.mock.calls[0][3].credential).toBeUndefined();
	});
});
