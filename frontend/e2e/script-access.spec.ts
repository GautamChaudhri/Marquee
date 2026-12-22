import http from 'node:http';
import { expect, test } from './fixtures';
import { APP_URL, E2E_API_KEY } from '../playwright.config';
import { lastBackendRequest, resetBackend, signIn } from './helpers';

const COOKIE = `marquee_session_${new URL(APP_URL).port}`;

/** A request from another visitor: the web server tells visitors apart by their address,
 *  and every loopback address reaches it. Wrong credentials are sent only this way, so the
 *  visitor every other spec signs in as (127.0.0.1) never has to wait. */
function asVisitor(
	address: string,
	path: string,
	headers: Record<string, string>
): Promise<{ status: number; retryAfter: string | undefined }> {
	const app = new URL(APP_URL);
	return new Promise((resolve, reject) => {
		const request = http.request(
			{
				host: app.hostname,
				port: app.port,
				path,
				headers,
				localAddress: address,
				agent: false
			},
			(response) => {
				response.resume();
				response.on('end', () =>
					resolve({
						status: response.statusCode ?? 0,
						retryAfter: response.headers['retry-after'] as string | undefined
					})
				);
			}
		);
		request.on('error', reject);
		request.end();
	});
}

test.beforeEach(async () => {
	await resetBackend();
});

test('a script uses the API key at the web address; a page still needs the session', async ({
	request
}) => {
	for (const headers of [
		{ 'X-Api-Key': E2E_API_KEY },
		{ Authorization: `Bearer ${E2E_API_KEY}` }
	]) {
		const read = await request.get('/api/worker', { headers });
		expect(read.status()).toBe(200);
		expect(await lastBackendRequest('/api/worker')).toEqual({
			method: 'GET',
			path: '/api/worker',
			credential: 'key',
			cookie_forwarded: false,
			api_key_header: false
		});
	}
	// A change, with no Origin: a header credential is not checked for where it came from.
	const sync = await request.post('/api/sync', { headers: { 'X-Api-Key': E2E_API_KEY }, data: {} });
	expect(sync.status()).toBe(202);
	expect(await lastBackendRequest('/api/sync')).toMatchObject({ credential: 'key' });
	// Never in a query string.
	for (const query of [`api_key=${E2E_API_KEY}`, `key=${E2E_API_KEY}`]) {
		expect((await request.get(`/api/worker?${query}`)).status()).toBe(401);
	}
	// Pages ignore the header.
	const page = await request.get('/', { headers: { 'X-Api-Key': E2E_API_KEY }, maxRedirects: 0 });
	expect(page.status()).toBe(303);
	expect(page.headers()['location']).toBe('/signin');
});

test('a session token works as a header too; the cookie alone still needs its Origin', async ({
	page,
	playwright
}) => {
	await signIn(page);
	const token = (await page.context().cookies()).find((c) => c.name === COOKIE)!.value;
	const script = await playwright.request.newContext({ baseURL: APP_URL });
	try {
		const answer = await script.get('/api/system', {
			headers: { Authorization: `Bearer ${token}` }
		});
		expect(answer.status()).toBe(200);
		expect(await lastBackendRequest('/api/system')).toMatchObject({ credential: 'session' });
	} finally {
		await script.dispose();
	}
	// The browser's own request context carries the cookie and no Origin: refused as before.
	const cookieOnly = await page.request.post('/api/sync', { data: {} });
	expect(cookieOnly.status()).toBe(403);
});

test('a wrong header beside a valid cookie is refused; the cookie is no fallback', async ({
	page
}) => {
	await signIn(page);
	const token = (await page.context().cookies()).find((c) => c.name === COOKIE)!.value;
	const answer = await asVisitor('127.0.0.5', '/api/system', {
		cookie: `${COOKIE}=${token}`,
		'x-api-key': 'not-the-key'
	});
	expect(answer.status).toBe(401);
	expect(await lastBackendRequest('/api/system')).toEqual({
		method: 'GET',
		path: '/api/system',
		credential: 'wrong',
		cookie_forwarded: false,
		api_key_header: false
	});
});

test('wrong credentials are answered 429 after ten in a minute; the right key is never slowed', async () => {
	const visitor = '127.0.0.3';
	// However they are sent, ten wrong ones count: a wrong key, a wrong token, a value that
	// cannot be a credential.
	const wrongs: Record<string, string>[] = [
		{ 'x-api-key': 'wrong-1' },
		{ authorization: 'Bearer wrong-2' },
		{ authorization: `Bearer mqs_${'x'.repeat(43)}` },
		{ authorization: 'Basic d3Jvbmc6d3Jvbmc=' },
		{ 'x-api-key': 'w'.repeat(600) }
	];
	for (const [i, headers] of [...wrongs, ...wrongs].entries()) {
		expect((await asVisitor(visitor, `/api/worker?try=${i}`, headers)).status).toBe(401);
	}
	const waiting = await asVisitor(visitor, '/api/worker', wrongs[0]!);
	expect(waiting.status).toBe(429);
	expect(Number(waiting.retryAfter)).toBeGreaterThan(0);
	// The same visitor with the right key.
	const right = await asVisitor(visitor, '/api/jobs/summary', { 'x-api-key': E2E_API_KEY });
	expect(right.status).toBe(200);
	// And another visitor.
	expect((await asVisitor('127.0.0.4', '/api/worker', { 'x-api-key': E2E_API_KEY })).status).toBe(
		200
	);
});

test('another site is granted nothing: no CORS answer, preflight or not', async ({ request }) => {
	const elsewhere = 'https://elsewhere.example';
	const preflight = await request.fetch('/api/sync', {
		method: 'OPTIONS',
		headers: {
			origin: elsewhere,
			'access-control-request-method': 'POST',
			'access-control-request-headers': 'x-api-key, content-type'
		}
	});
	const read = await request.get('/api/worker', {
		headers: { origin: elsewhere, 'x-api-key': E2E_API_KEY }
	});
	for (const response of [preflight, read]) {
		const granted = Object.keys(response.headers()).filter((name) =>
			name.startsWith('access-control-')
		);
		expect(granted).toEqual([]);
	}
	expect(preflight.ok()).toBe(false);
});
