import { expect, test } from './fixtures';
import { APP_URL, E2E_API_KEY, E2E_PASSWORD, E2E_USERNAME, FAKE_URL } from '../playwright.config';
import { failNext, lastBackendRequest, resetBackend, signIn } from './helpers';

const COOKIE = `marquee_session_${new URL(APP_URL).port}`;

test.beforeEach(async () => {
	await resetBackend();
});

test('a page without a session goes to sign-in, and comes back after it', async ({ page }) => {
	await page.goto('/movies/1');
	await expect(page).toHaveURL(/\/signin\?next=%2Fmovies%2F1$/);
	await expect(page.getByRole('heading', { name: 'Marquee' })).toBeVisible();

	await page.getByLabel('Username').fill(E2E_USERNAME);
	await page.getByLabel('Password').fill('not-the-password');
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page.getByRole('alert')).toHaveText('Invalid username or password');
	await expect(page).toHaveURL(/\/signin/);
	// The username stays; the password does not.
	await expect(page.getByLabel('Username')).toHaveValue(E2E_USERNAME);
	await expect(page.getByLabel('Password')).toHaveValue('');

	// The key no longer signs in.
	await page.getByLabel('Password').fill(E2E_API_KEY);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page.getByRole('alert')).toHaveText('Invalid username or password');

	await signIn(page, '/movies/1');
	await expect(page.getByRole('heading', { name: /Heat/ })).toBeVisible();
});

test('sign-in never sends the browser to another site', async ({ page, request }) => {
	// A tab, a line feed, or a backslash in `next` used to come back in `Location`, where a
	// browser reads `/<tab>/elsewhere.test` as `//elsewhere.test`, or the server failed.
	await page.goto(`/signin?next=${encodeURIComponent('/\t/elsewhere.test')}`);
	await page.getByLabel('Username').fill(E2E_USERNAME);
	await page.getByLabel('Password').fill(E2E_PASSWORD);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await page.waitForURL(`${APP_URL}/`);

	// The form's answer itself, for each kind of `next`.
	const signInTo = (next: string) =>
		request.post(`/signin?next=${encodeURIComponent(next)}`, {
			form: { username: E2E_USERNAME, password: E2E_PASSWORD },
			headers: { origin: APP_URL, accept: 'text/html' },
			maxRedirects: 0
		});
	for (const next of [
		'/\t/elsewhere.test',
		'/\n/x',
		'/\r\nSet-Cookie: x=1',
		'/\\elsewhere.test',
		'//elsewhere.test',
		'/.//elsewhere.test',
		'https://elsewhere.test/'
	]) {
		const response = await signInTo(next);
		expect(response.status(), JSON.stringify(next)).toBe(303);
		expect(response.headers()['location'], JSON.stringify(next)).toBe('/');
	}
	expect((await signInTo('/movies/1?x=1')).headers()['location']).toBe('/movies/1?x=1');
});

test('/api without a session is 401 and reaches nothing', async ({ request }) => {
	const response = await request.get('/api/movies');
	expect(response.status()).toBe(401);
	expect(await response.json()).toEqual({ detail: 'Sign in first.' });
	expect(await lastBackendRequest('/api/movies')).toEqual({});
});

test('the session cookie is HttpOnly, SameSite=Strict, and lasts 30 days', async ({ page }) => {
	await signIn(page);
	const cookies = await page.context().cookies();
	const session = cookies.find((cookie) => cookie.name === COOKIE);
	expect(session).toBeDefined();
	expect(session!.httpOnly).toBe(true);
	expect(session!.sameSite).toBe('Strict');
	expect(session!.path).toBe('/');
	expect(session!.secure).toBe(false); // served over plain HTTP here
	const days = (session!.expires * 1000 - Date.now()) / 86_400_000;
	expect(days).toBeGreaterThan(29.9);
	expect(days).toBeLessThan(30.1);
	// Page scripts cannot read it.
	expect(await page.evaluate(() => document.cookie)).not.toContain('marquee_session');
});

test('the proxy presents the session, or in its place a header credential the request sent', async ({
	page
}) => {
	await signIn(page);
	const plain = await page.evaluate(async () => (await fetch('/api/worker')).status);
	expect(plain).toBe(200);
	expect(await lastBackendRequest('/api/worker')).toEqual({
		method: 'GET',
		path: '/api/worker',
		credential: 'session',
		cookie_forwarded: false,
		api_key_header: false
	});
	// A header credential goes on as Bearer; the session cookie beside it is not used.
	const answer = await page.evaluate(async (key) => {
		const response = await fetch('/api/worker', { headers: { 'x-api-key': key } });
		return { status: response.status, body: await response.json() };
	}, E2E_API_KEY);
	expect(answer.status).toBe(200);
	expect(answer.body.running).toBe(true);
	expect(await lastBackendRequest('/api/worker')).toEqual({
		method: 'GET',
		path: '/api/worker',
		credential: 'key',
		cookie_forwarded: false,
		api_key_header: false
	});
});

async function sessionCount(): Promise<number> {
	return ((await (await fetch(`${FAKE_URL}/__fake/sessions`)).json()) as { count: number }).count;
}

async function sessionCookie(page: import('@playwright/test').Page) {
	const cookies = await page.context().cookies();
	return cookies.find((cookie) => cookie.name === COOKIE);
}

test('signing in holds a session the API made, never the password or the key', async ({ page }) => {
	const before = await sessionCount();
	await signIn(page);
	expect(await sessionCount()).toBe(before + 1);
	const cookie = await sessionCookie(page);
	expect(cookie?.value).toMatch(/^mqs_[A-Za-z0-9_-]{43}$/);
	expect(cookie?.value).not.toContain(E2E_API_KEY);
	expect(cookie?.value).not.toContain(E2E_PASSWORD);
	// Nothing the page can read holds the password, the key, or the token.
	const html = await page.content();
	const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
	for (const secret of [E2E_PASSWORD, E2E_API_KEY, cookie!.value]) {
		expect(html).not.toContain(secret);
		expect(stored).not.toContain(secret);
	}
});

test('a cookie the API does not know goes to sign-in and is forgotten', async ({ page }) => {
	await page.context().addCookies([
		{
			name: COOKIE,
			value: 'mqs_' + 'Z'.repeat(43),
			url: APP_URL,
			httpOnly: true,
			sameSite: 'Strict'
		}
	]);
	await page.goto('/activity');
	await expect(page).toHaveURL(/\/signin\?next=%2Factivity$/);
	// Forgotten because the API said no: the sign-in page's data (read after the page shows)
	// then asks with no cookie at all.
	expect(await sessionCookie(page)).toBeUndefined();
	await expect
		.poll(async () => (await lastBackendRequest('/api/auth/state')).credential)
		.toBe('none');
});

test('a cookie that cannot be a session is never sent to the API', async ({ page }) => {
	await page
		.context()
		.addCookies([{ name: COOKIE, value: 'forged.cookie', url: APP_URL, sameSite: 'Strict' }]);
	await page.goto('/activity');
	await expect(page).toHaveURL(/\/signin/);
	// Only whether a sign-in is needed was asked, with no credential.
	expect(await lastBackendRequest('/api/auth/state')).toMatchObject({ credential: 'none' });
});

test('sign-in says when the API cannot be reached', async ({ page }) => {
	await failNext('/api/auth/sessions', 503);
	await page.goto('/signin');
	await page.getByLabel('Username').fill(E2E_USERNAME);
	await page.getByLabel('Password').fill(E2E_PASSWORD);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page.getByRole('alert')).toHaveText(
		'API unreachable. Try again once it is running.'
	);
	await expect(page).toHaveURL(/\/signin/);
});

test('a cross-origin change is refused with 403, signed in or not', async ({ page, request }) => {
	const anonymous = await request.post('/api/sync', {
		headers: { origin: 'http://elsewhere.test' }
	});
	expect(anonymous.status()).toBe(403);

	await signIn(page);
	const signedIn = await page.request.post('/api/sync', {
		headers: { origin: 'http://elsewhere.test' }
	});
	expect(signedIn.status()).toBe(403);
	const noEvidence = await page.request.post('/api/sync');
	expect(noEvidence.status()).toBe(403);
	const ours = await page.request.post('/api/sync', { headers: { origin: APP_URL } });
	expect(ours.status()).toBe(202);
});

test('signing out ends the session at the API, for good', async ({ page }) => {
	await signIn(page);
	const cookie = await sessionCookie(page);
	const before = await sessionCount();
	await page.getByRole('button', { name: 'Sign out' }).click();
	await expect(page).toHaveURL(/\/signin$/);
	expect(await sessionCount()).toBe(before - 1);
	const after = await page.request.get('/api/movies');
	expect(after.status()).toBe(401);
	// The old cookie, kept and sent again, opens nothing.
	await page.context().addCookies([{ ...cookie! }]);
	expect((await page.request.get('/api/movies')).status()).toBe(401);
	await page.goto('/activity');
	await expect(page).toHaveURL(/\/signin/);
});

test('another installation on the same host keeps its own session', async ({ page }) => {
	// A browser sends a host's cookies to every port: the other installation's is neither read
	// nor deleted here.
	const other = { name: 'marquee_session_3999', value: 'mqs_' + 'o'.repeat(43), url: APP_URL };
	await page.context().addCookies([other]);
	await signIn(page);
	await page.goto('/activity');
	await expect(page).toHaveURL(/\/activity$/);
	const kept = (await page.context().cookies()).find((c) => c.name === other.name);
	expect(kept?.value).toBe(other.value);
});

test('the sign-in form opened at another address names the one that works', async ({ page }) => {
	const port = new URL(APP_URL).port;
	await page.goto(`http://localhost:${port}/signin`);
	await page.getByLabel('Username').fill(E2E_USERNAME);
	await page.getByLabel('Password').fill(E2E_PASSWORD);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page.getByRole('alert')).toHaveText(
		`Request refused. Open Marquee at ${APP_URL} (MARQUEE_WEB_ORIGIN).`
	);
	await expect(page.getByLabel('Password')).toBeVisible();
});
