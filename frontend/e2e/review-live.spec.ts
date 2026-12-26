import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { expect, test } from './fixtures';
import { failNext, queueRuns, releaseJobs, resetBackend, signIn } from './helpers';

// The Review list and the side menu's number follow the runs by themselves. The fake's list
// holds four runs, the one that finished first at the top. Films 40 on have never been run.

/** A read comes every four seconds while runs are on their way, and a run the fake lets go
 *  finishes in under two. */
const ARRIVES = { timeout: 12_000 };

const titles = (page: Page) => page.getByTestId('review-row').locator('h2');
const menuCount = (page: Page) =>
	page.getByRole('navigation').getByRole('link', { name: /Review/ });

/** The movies as the API lists them now. */
async function listed(): Promise<string[]> {
	const answer = await fetch(`${FAKE_URL}/api/review`, { headers: { 'x-api-key': E2E_API_KEY } });
	const body = (await answer.json()) as { items: { title: string }[] };
	return body.items.map((item) => item.title);
}

/** Count the page's reads of `path` from now on. */
function reads(page: Page, path: string): () => number {
	let count = 0;
	page.on('request', (request) => {
		if (new URL(request.url()).pathname === path) count += 1;
	});
	return () => count;
}

/** Hide the tab, or show it again, as the browser tells a page. */
async function hide(page: Page, hidden: boolean): Promise<void> {
	await page.evaluate((value) => {
		Object.defineProperty(document, 'hidden', { configurable: true, get: () => value });
		document.dispatchEvent(new Event('visibilitychange'));
	}, hidden);
}

test('a movie’s first run joins the end of the open list, and nothing above it is redrawn', async ({
	page
}) => {
	await resetBackend({ hold: true, idle: true });
	await page.clock.install();
	await signIn(page, '/review');
	const before = await listed();
	expect(before).toHaveLength(4);
	await expect(titles(page)).toContainText(before);
	const line = page.getByTestId('pipeline');
	await expect(line).toHaveCount(0);
	await expect(menuCount(page)).toContainText('4');
	// Mark the cards: the same elements must still be there after the arrival.
	await page
		.getByTestId('review-row')
		.evaluateAll((rows) => rows.forEach((row) => row.setAttribute('data-seen', 'yes')));

	// Two runs are queued from somewhere else; the list finds out by itself, 15 s on at most.
	await queueRuns([40, 41]);
	await page.clock.fastForward(15_000);
	await expect(line).toHaveText('Queued: 2 Runs are listed here as they finish. View in Activity');
	await expect(line.getByRole('link', { name: 'View in Activity' })).toHaveAttribute(
		'href',
		'/activity'
	);

	await releaseJobs();
	await expect(titles(page)).toContainText([...before, 'Film 40', 'Film 41'], ARRIVES);
	await expect(page.locator('[data-testid="review-row"][data-seen]')).toHaveCount(4);
	await expect(menuCount(page)).toContainText('6');
	await expect(line).toHaveCount(0);
	// The new run is a run like any other: its card opens it.
	await titles(page).last().getByRole('link').click();
	await expect(page.getByRole('heading', { level: 1 })).toContainText('Film 41');
});

test('an unranked run arrives as one', async ({ page }) => {
	await resetBackend({ unranked: true, idle: true, hold: true });
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(5);
	await queueRuns([40]);
	await page.reload();
	await releaseJobs();
	const arrived = page.getByTestId('review-row').filter({ hasText: 'Film 40' });
	await expect(arrived).toContainText('Designs: 4 · Posters: 5', ARRIVES);
	await expect(arrived).toContainText('Unranked');
});

test('the line gives each count while there is one, and the empty list says nothing more', async ({
	page
}) => {
	await resetBackend({ review: 'none', idle: true });
	await signIn(page);
	let counts = { running: 1, queued: 5 };
	await page.route('**/api/review', (route) => route.fulfill({ json: { items: [], ...counts } }));
	await page.goto('/review');
	const line = page.getByTestId('pipeline');
	await expect(line).toContainText('Running: 1 · Queued: 5 Runs are listed here');
	await expect(page.getByText('No runs awaiting review')).toHaveCount(0);
	counts = { running: 1, queued: 0 };
	await expect(line).toContainText('Running: 1 Runs are listed here', ARRIVES);
	counts = { running: 0, queued: 0 };
	await expect(line).toHaveCount(0, ARRIVES);
	await expect(page.getByText('No runs awaiting review')).toBeVisible();
});

test('the side menu’s number rises while another page is open', async ({ page }) => {
	await resetBackend({ hold: true, idle: true });
	await queueRuns([40, 41]);
	await signIn(page, '/settings');
	await expect(menuCount(page)).toContainText('4');
	await releaseJobs();
	await expect(menuCount(page)).toContainText('6', ARRIVES);
	// The Review list gives the same number.
	await menuCount(page).click();
	await expect(titles(page)).toHaveCount(6);
	await expect(menuCount(page)).toContainText('6');
});

test('a hidden tab reads nothing, and one shown again reads once', async ({ page }) => {
	// Arrival's queued run keeps the wait at four seconds.
	await resetBackend();
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(4);
	const list = reads(page, '/api/review');
	const count = reads(page, '/api/review/summary');
	await hide(page, true);
	await page.waitForTimeout(6_000);
	expect(list()).toBe(0);
	await hide(page, false);
	await expect.poll(list).toBe(1);
	// And goes on from there.
	await expect.poll(list, { timeout: 8_000 }).toBe(2);
	// The menu's number came with the list: nothing asked for it beside.
	expect(count()).toBe(0);

	await page.goto('/settings');
	await expect(menuCount(page)).toContainText('4');
	const summary = reads(page, '/api/review/summary');
	await hide(page, true);
	await page.waitForTimeout(6_000);
	expect(summary()).toBe(0);
	await hide(page, false);
	await expect.poll(summary).toBe(1);
});

test('a read that fails by itself leaves the list as it is', async ({ page }) => {
	await resetBackend();
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(4);
	await failNext('/api/review', 500, 'GET');
	const failed = page.waitForResponse(
		(answer) => new URL(answer.url()).pathname === '/api/review' && answer.status() === 500
	);
	await failed;
	await expect(titles(page)).toHaveCount(4);
	await expect(page.getByRole('alert')).toHaveCount(0);
	// The first read of a page is not one of those: it says so, and the next one mends it.
	await failNext('/api/review', 500, 'GET');
	await page.reload();
	await expect(page.getByRole('alert')).toContainText('Failed to load:');
	await page.getByRole('button', { name: 'Try again' }).click();
	await expect(titles(page)).toHaveCount(4);
	await expect(page.getByRole('alert')).toHaveCount(0);
});

test('an older answer that comes late does not bring back movies sent to be run again', async ({
	page
}) => {
	await resetBackend({ hold: true, idle: true });
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(4);

	// The next read is asked before the rerun and answered after it.
	let send = () => {};
	const kept = new Promise<void>((resolve) => (send = resolve));
	let asked = () => {};
	const reached = new Promise<void>((resolve) => (asked = resolve));
	await page.route(
		'**/api/review',
		async (route) => {
			const answer = await route.fetch();
			asked();
			await kept;
			await route.fulfill({ response: answer });
		},
		{ times: 1 }
	);
	await hide(page, false);
	await reached;

	await page.getByTestId('rerun-all').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Rerun all' }).click();
	await expect(titles(page)).toHaveCount(0);
	const late = page.waitForResponse((answer) => new URL(answer.url()).pathname === '/api/review');
	send();
	await late;
	// Looked at once, not waited for: the next read would mend a page that showed it.
	await page.waitForTimeout(500);
	expect(await titles(page).count()).toBe(0);
	expect(await page.getByTestId('pipeline').textContent()).toContain('Queued: 4');
	expect(await menuCount(page).textContent()).not.toContain('4');
});
