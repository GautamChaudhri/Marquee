import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { answers } from './checks';
import { expect, test } from './fixtures';
import { failNext, queueRuns, receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

// The fake's review list holds four runs: Film 06 (13), Film 05 (12), Film 08 (17), and one of
// Heat. Run 10 is Film 05's older run, and 20 a masked run of Heat. Arrival's first run is
// queued and never starts, so the line above the list counts it too. Every job the fake makes
// with `hold` waits where it starts until `releaseJobs()`.

/** The list re-reads itself every four seconds while movies are being run again; a run the
 *  fake was let go finishes in under two. */
const COMES_BACK = { timeout: 12_000 };

/** The movies the fake's review list names, as the API gives them. */
async function listedMovies(): Promise<number[]> {
	const answer = await fetch(`${FAKE_URL}/api/review`, { headers: { 'x-api-key': E2E_API_KEY } });
	const body = (await answer.json()) as { items: { movie_id: number }[] };
	return body.items.map((item) => item.movie_id);
}

async function noSidewaysScroll(page: Page) {
	const sizes = await page.evaluate(() => ({
		scroll: document.documentElement.scrollWidth,
		client: document.documentElement.clientWidth
	}));
	expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
}

/** The button ends the page's first row (its last line, on a phone), at the right edge. */
async function atTopRight(page: Page, button: string, firstRow: string) {
	const box = (await page.getByTestId(button).boundingBox())!;
	const row = (await page.locator(firstRow).boundingBox())!;
	const main = (await page.locator('main').boundingBox())!;
	expect(Math.abs(box.y + box.height - (row.y + row.height))).toBeLessThanOrEqual(10);
	// main has its own padding: the button ends where the page's content does.
	const right = await page.evaluate(() => {
		const el = document.querySelector('main')!;
		return el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight);
	});
	expect(Math.abs(box.x + box.width - right)).toBeLessThanOrEqual(2);
	expect(box.x).toBeGreaterThan(main.x + main.width / 2);
}

/** The Review list's toolbar ends with "Rerun all" and then the page's main button. */
async function endsToolbar(page: Page) {
	await atTopRight(page, 'review-all', '[data-testid="review-toolbar"]');
	const rerun = (await page.getByTestId('rerun-all').boundingBox())!;
	const all = (await page.getByTestId('review-all').boundingBox())!;
	// On a phone the main button may take a line of its own under it.
	if (Math.abs(rerun.y - all.y) <= 1) expect(all.x).toBeGreaterThanOrEqual(rerun.x + rerun.width);
	else expect(all.y).toBeGreaterThanOrEqual(rerun.y + rerun.height);
	expect(Math.max(rerun.x + rerun.width, all.x + all.width)).toBeCloseTo(all.x + all.width, 0);
}

test('with one run listed "Rerun all" ends the toolbar', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await answers(page, '**/api/review', (body) => (body.items = body.items.slice(0, 1)));
	for (const [width, height] of [
		[1440, 900],
		[390, 844]
	] as const) {
		await page.setViewportSize({ width, height });
		await page.goto('/review');
		await expect(page.getByTestId('review-row')).toHaveCount(1);
		await expect(page.getByTestId('review-all')).toHaveCount(0);
		await atTopRight(page, 'rerun-all', '[data-testid="review-toolbar"]');
	}
});

/** The run page's actions stand in its header: Rerun, then the keyboard help at the end. */
async function inHeader(page: Page) {
	const rerun = (await page.getByTestId('rerun-movie').boundingBox())!;
	const help = (await page.getByTestId('shortcuts-toggle').boundingBox())!;
	const title = (await page.getByRole('heading', { level: 1 }).boundingBox())!;
	const width = page.viewportSize()!.width;
	expect(Math.abs(rerun.y - help.y)).toBeLessThanOrEqual(1);
	expect(help.x).toBeGreaterThanOrEqual(rerun.x + rerun.width);
	expect(help.x + help.width).toBeLessThanOrEqual(width);
	if (width > 720) {
		expect(rerun.y).toBeLessThan(title.y + title.height);
		expect(rerun.x).toBeGreaterThan(width / 2);
	} else expect(rerun.y).toBeGreaterThanOrEqual(title.y + title.height);
}

test('Rerun all asks first, sends one batch of every movie listed, and they come back', async ({
	page
}) => {
	await resetBackend({ hold: true });
	await signIn(page);
	const movies = await listedMovies();
	expect(movies).toHaveLength(4);
	await page.goto('/review');
	const rows = page.getByTestId('review-row');
	await expect(rows).toHaveCount(4);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 1 /);
	// The top bar's worker badge, in Label: value, the same words in its title.
	const badge = page.getByTestId('worker-badge');
	await expect(badge).toContainText('Worker: Attention');
	await expect(badge).toHaveAttribute('title', 'Worker: Attention · Queued: 1 · Issues: 1');
	await endsToolbar(page);

	// It asks first, with the number; Cancel sends nothing.
	await page.getByTestId('rerun-all').click();
	const dialog = page.getByRole('dialog', { name: 'Rerun all 4 movies?' });
	await expect(dialog).toContainText(
		'Estimated time: ~2 min · Results: Back in this list as each run finishes'
	);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toHaveCount(0);
	expect(await receivedBodies('/api/runs/batch')).toEqual([]);

	await page.getByTestId('rerun-all').click();
	await dialog.getByRole('button', { name: 'Rerun all' }).click();
	await expect(dialog).toHaveCount(0);
	expect(await receivedBodies('/api/runs/batch')).toEqual([{ movie_ids: movies, rerun: true }]);

	// Every movie leaves the list, and the page counts their runs.
	await expect(rows).toHaveCount(0);
	const away = page.getByTestId('pipeline');
	await expect(away).toContainText(/^Queued: 5 /);
	await expect(away.getByRole('link', { name: 'View in Activity' })).toHaveAttribute(
		'href',
		'/activity'
	);
	await expect(page.getByText('No runs awaiting review')).toHaveCount(0);
	await expect(page.getByTestId('rerun-all')).toHaveCount(0);

	// The runs finish: the movies come back without a reload, and leave the count.
	await releaseJobs();
	await expect(rows).toHaveCount(4, COMES_BACK);
	await expect(away).toContainText(/^Queued: 1 /);
	await expect(page.getByTestId('rerun-all')).toBeVisible();
});

test('Rerun all works the same in the gallery, at 390 px', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/review');
	const views = page.getByRole('group', { name: 'View', exact: true });
	await views.getByRole('button', { name: 'Gallery' }).click();
	const tiles = page.getByTestId('review-tile');
	await expect(tiles).toHaveCount(4);
	await endsToolbar(page);
	await noSidewaysScroll(page);

	await page.getByTestId('rerun-all').click();
	const dialog = page.getByRole('dialog', { name: 'Rerun all 4 movies?' });
	const box = (await dialog.boundingBox())!;
	expect(box.x).toBeGreaterThanOrEqual(0);
	expect(box.x + box.width).toBeLessThanOrEqual(390);
	await dialog.getByRole('button', { name: 'Rerun all' }).click();

	await expect(tiles).toHaveCount(0);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 5 /);
	await noSidewaysScroll(page);
	await releaseJobs();
	await expect(tiles).toHaveCount(4, COMES_BACK);
});

test('a Rerun all the API refuses keeps the dialog open with the reason', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await failNext('/api/runs/batch', 422);
	await page.getByTestId('rerun-all').click();
	const dialog = page.getByRole('dialog', { name: 'Rerun all 4 movies?' });
	await dialog.getByRole('button', { name: 'Rerun all' }).click();
	await expect(dialog.getByRole('alert')).toContainText(
		'Not queued: The fake failed this request on purpose'
	);
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 1 /);
	// It can be tried again from the same dialog.
	await dialog.getByRole('button', { name: 'Rerun all' }).click();
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 5 /);
});

test('Rerun sends one request, lands on the list, and the movie is away until its run finishes', async ({
	page
}) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.goto('/review/12');
	await expect(page.getByTestId('preview')).toBeVisible();
	await inHeader(page);

	const requests: string[] = [];
	page.on('request', (request) => {
		if (request.url().includes('/api/movies/') && request.url().endsWith('/run'))
			requests.push(`${request.method()} ${new URL(request.url()).pathname}`);
	});
	// No confirmation: one press queues it and goes back to the list.
	await page.getByTestId('rerun-movie').click();
	await page.waitForURL((url) => url.pathname === '/review');
	expect(requests).toEqual(['POST /api/movies/5/run']);

	const rows = page.getByTestId('review-row');
	await expect(rows).toHaveCount(3);
	await expect(rows.filter({ hasText: 'Film 05' })).toHaveCount(0);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 2 /);

	await releaseJobs();
	await expect(rows.filter({ hasText: 'Film 05' })).toHaveCount(1, COMES_BACK);
	await expect(rows).toHaveCount(4);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 1 /);
});

test('Rerun is on every run page, a reviewed, older, or masked run’s too', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	for (const run of [10, 12, 17, 20]) {
		await page.goto(`/review/${run}`);
		await expect(page.getByTestId('review-run-meta')).toContainText(`Run ${run}`);
		await expect(page.getByTestId('rerun-movie')).toHaveText('Rerun');
		// Never what a run is not.
		await expect(page.getByTestId('review-run-meta')).not.toContainText(/Not blind|Not reviewed/);
	}
	// An unknown run shows no button: there is no movie to run.
	await page.goto('/review/999');
	await expect(page.getByText('Run not found')).toBeVisible();
	await expect(page.getByTestId('rerun-movie')).toHaveCount(0);
});

test('a Rerun the API refuses stays on the page with the reason', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	await failNext('/api/movies/5/run', 409);
	await page.getByTestId('rerun-movie').click();
	await expect(page.getByRole('alert').filter({ hasText: 'Not queued:' })).toContainText(
		'Not queued: The fake failed this request on purpose'
	);
	expect(new URL(page.url()).pathname).toBe('/review/12');
	await expect(page.getByTestId('rerun-movie')).toBeEnabled();
	await expect(page.getByTestId('preview')).toBeVisible();
});

test('Rerun at 390 px', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/review/12');
	await expect(page.getByTestId('preview')).toBeVisible();
	await inHeader(page);
	await noSidewaysScroll(page);
	await page.getByTestId('rerun-movie').click();
	await page.waitForURL((url) => url.pathname === '/review');
	await expect(page.getByTestId('review-row')).toHaveCount(3);
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 2 /);
	await noSidewaysScroll(page);
});

test('Rerun all with every run queued already says nothing new was queued', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	// Their runs are queued from somewhere else while the page is open.
	await queueRuns(await listedMovies());

	await page.getByTestId('rerun-all').click();
	const dialog = page.getByRole('dialog', { name: 'Rerun all 4 movies?' });
	await dialog.getByRole('button', { name: 'Rerun all' }).click();
	await expect(dialog).toHaveCount(0);
	await expect(
		page.getByText('Runs queued: 0 · Reason: Every movie is already queued or running')
	).toBeVisible();
	await expect(page.getByTestId('pipeline')).toContainText(/^Queued: 5 /);
});
