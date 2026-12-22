import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, queueRuns, receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

/** Press "Load more" where it is, without scrolling to it first. Scrolling it into view
 *  makes the page load the next page by itself and take the button away, and on a slow
 *  machine that happens before a real click lands, which then waits for a button that is
 *  gone. */
async function pressLoadMore(page: Page) {
	await page.getByRole('button', { name: /Load more/ }).dispatchEvent('click');
}

test('the Library renders the grid, loads more, and filters', async ({ page }) => {
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(48);
	await expect(page.getByText('Movies: 60', { exact: true })).toBeVisible();
	await expect(page.getByLabel('Poster').locator('option')).toHaveText([
		'Any',
		'Present',
		'Missing'
	]);
	await expect(page.getByLabel('Source').locator('option')).toHaveText(['Any', 'Yours', 'Marquee']);
	await expect(page.getByLabel('Runs').locator('option')).toHaveText([
		'Any',
		'Has run',
		'Never run'
	]);
	await expect(page.getByRole('button', { name: 'Load more', exact: true })).toBeVisible();
	const first = tiles.first();
	await expect(first).toContainText('Alien');
	await expect(first).toContainText('1979');
	await expect(first.locator('img')).toHaveAttribute(
		'src',
		/\/api\/movies\/2\/poster\?width=320&v=[0-9a-f]{12}$/
	);
	await expect(first.getByText('Marquee', { exact: true })).toBeVisible();
	await expect(first.getByText('Marquee', { exact: true })).toHaveAttribute(
		'title',
		'Poster source: Marquee'
	);

	// Moon sorts last, past the first page.
	await pressLoadMore(page);
	await expect(tiles).toHaveCount(60);
	await expect(tiles.filter({ hasText: 'Moon' }).getByText('No poster')).toBeVisible();

	await page.getByLabel('Search titles').fill('arr');
	await expect(page).toHaveURL(/\?q=arr$/);
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Arrival');
	await page.getByLabel('Search titles').fill('');
	await expect(tiles).toHaveCount(48);

	await page.getByLabel('Source').selectOption('marquee');
	await expect(tiles).toHaveCount(1);
	await expect(page.getByText('Movies: 1', { exact: true })).toBeVisible();
	await page.getByLabel('Source').selectOption('any');

	await page.getByLabel('Poster').selectOption('no');
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Moon');
	await page.getByLabel('Poster').selectOption('any');

	await page.getByLabel('Runs').selectOption('yes');
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Heat');

	await page.getByLabel('Search titles').fill('nothing like this');
	await expect(page.getByText('No matches.')).toBeVisible();
	await page.getByRole('button', { name: 'Clear filters' }).click();
	await expect(tiles).toHaveCount(48);
});

test('Sync now says what happened and links to Activity', async ({ page }) => {
	await page.getByRole('button', { name: 'Sync now' }).click();
	const note = page.getByTestId('sync-note');
	await expect(note).toContainText(/Sync: job \d+ · /);
	await expect(note).toContainText('Done', { timeout: 10_000 });
	// The state is said once, and the toast says it the same way.
	await expect(note).toHaveText(/^Sync: job \d+ · Done\s*View in Activity$/);
	await expect(page.getByText('Sync: Done')).toBeVisible();
	await note.getByRole('link', { name: 'View in Activity' }).click();
	await expect(page).toHaveURL(/\/activity\?job=\d+$/);
	await expect(page.getByTestId('job-detail')).toContainText('Library sync');
});

test('a movie page shows its poster, facts, latest run, and history', async ({ page }) => {
	await page.goto('/movies/1');
	await expect(page.getByRole('heading', { name: /Heat/ })).toBeVisible();
	await expect(page.getByText('A Los Angeles crime saga.')).toBeVisible();
	await expect(page.getByAltText('Poster of Heat')).toHaveAttribute('src', /width=640/);
	const meta = page.getByTestId('run-meta');
	await expect(meta).toContainText('Ranked: 4 of 5');
	await expect(meta).toContainText(/Run time: /);
	await expect(meta).toContainText(/Ranked: 4 of 5 · (Reviewed|Awaiting review)/);
	await expect(meta).not.toContainText(/blind/i);
	await expect(meta.getByRole('link', { name: 'Open in Review' })).toBeVisible();
	await expect(page.getByTestId('candidates').locator('img').first()).toHaveAttribute(
		'alt',
		'Poster ranked 1'
	);
	await expect(page.getByTestId('candidates').locator('.score').first()).toHaveAttribute(
		'title',
		'Score'
	);
	const candidates = page.getByTestId('candidates').locator('li');
	await expect(candidates).toHaveCount(4);
	await expect(candidates.first()).toContainText('#1');
	await expect(candidates.first()).toContainText('Top pick');
	await expect(page.getByTestId('poster-history').locator('li')).toHaveCount(2);
	// Read-only: nothing on this page deploys or gives feedback.
	await expect(page.getByRole('button', { name: /deploy|approve|pick|reject/i })).toHaveCount(0);
});

test('Run follows its job, and a refusal shows its reason', async ({ page }) => {
	await page.goto('/movies/2');
	await expect(page.getByText('No runs.', { exact: true })).toBeVisible();
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-job')).toContainText(/Run: job \d+ · /);
	await expect(page.getByTestId('run-job')).toContainText('Done', { timeout: 10_000 });
	await expect(page.getByText('Run: Done')).toBeVisible();
	await expect(
		page.getByTestId('run-job').getByRole('link', { name: 'View in Activity' })
	).toBeVisible();
	await expect(page.getByTestId('candidates').locator('li')).toHaveCount(4);

	// A run of this movie is already queued: that job is shown, not a second one, and its
	// line says the state once; no note repeats it.
	await page.goto('/movies/3');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-job')).toContainText(/Run: job \d+ · Queued/);
	await expect(page.getByTestId('run-note')).toHaveCount(0);

	await page.goto('/movies/4');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-note')).toHaveText(
		'Movie 4 (Moon) has no TMDB details yet; sync it first.'
	);
	await expect(page.getByText('No poster').first()).toBeVisible();
	// No poster: the frame says it, and no caption repeats it.
	await expect(page.getByTestId('poster-origin')).toHaveCount(0);
});

test('a restore asks first, then follows its job', async ({ page }) => {
	await page.goto('/movies/1');
	await expect(page.getByTestId('poster-history')).toContainText(/Previous: Your poster/);
	await expect(page.getByTestId('poster-history').locator('img').first()).toHaveAttribute(
		'src',
		/\/api\/deployments\/\d+\/backup/
	);
	const buttons = page.getByRole('button', { name: 'Restore previous' });
	await buttons.last().click();
	const dialog = page.getByRole('dialog', { name: 'Restore previous poster?' });
	await expect(dialog).toContainText(/Restores your poster \(from before deployment \d+\)\./);
	await expect(dialog).toContainText('Current poster is backed up first.');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toHaveCount(0);

	await buttons.last().click();
	await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click();
	await expect(page.getByTestId('restore-job')).toContainText(/Restore: job \d+ · /);
	await expect(page.getByTestId('restore-job')).toContainText('Done', { timeout: 10_000 });
	await expect(page.getByText('Restore: Done')).toBeVisible();
});

test('the caption says who chose the poster', async ({ page }) => {
	// Heat's poster is the owner's own file; Alien's the deploy policy wrote.
	await page.goto('/movies/1');
	await expect(page.getByTestId('poster-origin')).toHaveText('Source: Yours');
	await page.goto('/movies/2');
	await expect(page.getByTestId('poster-history').locator('li')).toHaveCount(1);
	await expect(page.getByTestId('poster-origin')).toHaveText('Source: Marquee · Deploy policy');

	// The same poster, written because the owner chose it, reads as theirs.
	await resetBackend({ deployedBy: 'owner' });
	await page.goto('/movies/2');
	await expect(page.getByTestId('poster-history').locator('li')).toHaveCount(1);
	await expect(page.getByTestId('poster-origin')).toHaveText('Source: Marquee · Chosen by you');
	await expect(page.locator('main')).not.toContainText('Deploy policy');
});

test('an unknown movie says so in words', async ({ page }) => {
	await page.goto('/movies/999');
	await expect(page.getByRole('alert')).toContainText('Movie not found.');
	await expect(page.locator('body')).not.toContainText('{');
});

test('a tile shows its title over its year, and every tile is one height', async ({ page }) => {
	await resetBackend({ noYear: true });
	await page.goto('/');
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(48);
	const alien = tiles.first();
	const title = alien.locator('.title');
	const year = alien.locator('.year');
	await expect(title).toHaveText('Alien');
	await expect(year).toHaveText('1979');
	const titleBox = (await title.boundingBox())!;
	const yearBox = (await year.boundingBox())!;
	// Two lines, both from the tile's left edge; the title takes the tile's full width.
	expect(yearBox.y).toBeGreaterThanOrEqual(titleBox.y + titleBox.height - 1);
	expect(Math.abs(yearBox.x - titleBox.x)).toBeLessThan(1);
	const tileBox = (await alien.boundingBox())!;
	expect(Math.abs(titleBox.width - tileBox.width)).toBeLessThan(1);
	// Film 06 has no year: its second line is empty, and its tile is as tall as the others.
	await expect(tiles.filter({ hasText: 'Film 06' }).locator('.year')).toHaveText('');
	const heights = await tiles.evaluateAll((all) =>
		all.map((t) => t.getBoundingClientRect().height)
	);
	expect(new Set(heights.map((h) => Math.round(h))).size).toBe(1);
});

test('a tile awaiting review carries a dot, and only those tiles do', async ({ page }) => {
	await pressLoadMore(page);
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(60);
	const review = await (await page.request.get('/api/review')).json();
	const listed: string[] = review.items.map((item: { title: string }) => item.title);
	expect(listed.length).toBeGreaterThan(0);
	const dotted = tiles.filter({ has: page.getByTestId('review-dot') });
	const titles = await dotted.locator('.title').allTextContents();
	expect(titles.sort()).toEqual([...listed].sort());
	const dot = tiles.filter({ hasText: titles[0] }).getByTestId('review-dot');
	await expect(dot).toHaveAttribute('title', 'Awaiting review');
	await expect(dot).toContainText('Awaiting review');
	await expect(tiles.filter({ hasText: 'Alien' }).getByTestId('review-dot')).toHaveCount(0);
});

test('Run missing counts the movies, queues their runs, and follows the batch', async ({
	page
}) => {
	await resetBackend({ needsPoster: 3 });
	await page.goto('/');
	const button = page.getByTestId('run-missing');
	await expect(button).toHaveAttribute('title', 'Movies with no poster and no run awaiting review');
	await expect(button).toHaveText(/Run missing\s*3/);
	await expect(button).toBeEnabled();

	await button.click();
	const confirm = page.getByRole('dialog', { name: 'Run 3 missing posters?' });
	await expect(confirm).toContainText('Estimated time: ~1 min.');
	await confirm.getByRole('button', { name: 'Cancel' }).click();
	await expect(confirm).toHaveCount(0);
	expect(await receivedBodies('/api/runs/batch')).toEqual([]);

	await button.click();
	await page
		.getByRole('dialog', { name: 'Run 3 missing posters?' })
		.getByRole('button', { name: 'Run', exact: true })
		.click();
	await expect(page.getByText('Runs queued: 3')).toBeVisible();
	const sent = await receivedBodies('/api/runs/batch');
	expect(sent.at(-1)).toEqual({ scope: 'needs-poster' });
	// The movies being run leave the count: nothing is left, so the button is disabled.
	await expect(button).toBeDisabled();
	await expect(button).toHaveText('Run missing');
	const note = page.getByTestId('runs-note');
	await expect(note).toContainText(/Runs: job \d+ · /);
	await expect(note).toContainText('Done', { timeout: 15_000 });
	await note.getByRole('link', { name: 'View in Activity' }).click();
	await expect(page).toHaveURL(/\/activity\?job=\d+$/);
});

test('Run missing is disabled with nothing to run', async ({ page }) => {
	const button = page.getByTestId('run-missing');
	await expect(button).toBeDisabled();
	await expect(button).toHaveText('Run missing');
	await expect(button.getByText(/\d/)).toHaveCount(0);
});

test('a library that fails to load says so, and tries again', async ({ page }) => {
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	await failNext('/api/movies', 500, 'GET');
	await page.reload();
	const failed = page.getByRole('alert').filter({ hasText: 'Failed to load:' });
	await expect(failed).toContainText('Failed to load: The fake failed this request on purpose.');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	await expect(failed).toHaveCount(0);
});

test('Sync now spins until its sync job ends', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/');
	const button = page.getByTestId('sync-now');
	await button.click();
	await expect(page.getByTestId('sync-note')).toContainText(/Sync: job \d+ · Queued/);
	await expect(button).toBeDisabled();
	await expect(button).toHaveAttribute('aria-busy', 'true');
	await releaseJobs();
	await expect(page.getByTestId('sync-note')).toContainText('Done', { timeout: 10_000 });
	await expect(button).toBeEnabled();
	await expect(button).not.toHaveAttribute('aria-busy');
});

test('Library filters by review status, reverses sort, and runs selected movies', async ({
	page
}) => {
	await page.getByLabel('Review').selectOption('yes');
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(4);
	await page.getByLabel('Review').selectOption('any');
	await expect(tiles).toHaveCount(48);

	// Reverse sort order (Title descending starts at Moon, not Alien).
	await expect(tiles.first()).toContainText('Alien');
	await page.getByTestId('sort-order').click();
	await expect(page).toHaveURL(/order=desc/);
	await expect(tiles.first()).toContainText('Moon');
	await page.getByTestId('sort-order').click();
	await expect(tiles.first()).toContainText('Alien');

	// Multi-select batch run queues only the chosen movies after confirmation.
	await page.getByTestId('toggle-select').click();
	await expect(page.getByTestId('select-bar')).toBeVisible();
	await tiles.filter({ hasText: 'Alien' }).click();
	await tiles.filter({ hasText: 'Film 07' }).click();
	await expect(page.getByTestId('select-bar')).toContainText('Selected: 2');
	await page.getByTestId('run-selected').click();
	const dialog = page.getByRole('dialog', { name: 'Run 2 selected movies?' });
	await expect(dialog).toContainText('Estimated time: ~1 min.');
	await dialog.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('runs-note')).toContainText(/Runs: job \d+ · /);
	const sent = await receivedBodies('/api/runs/batch');
	expect((sent.at(-1) as { movie_ids?: number[] }).movie_ids).toEqual([2, 7]);
	await expect(page.getByTestId('select-bar')).toHaveCount(0);
});

test('running movies that all have a run queued says nothing new was queued', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/');
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(48);
	// Their runs are queued from somewhere else.
	await queueRuns([2, 7]);

	await page.getByTestId('toggle-select').click();
	await tiles.filter({ hasText: 'Alien' }).click();
	await tiles.filter({ hasText: 'Film 07' }).click();
	await page.getByTestId('run-selected').click();
	await page
		.getByRole('dialog', { name: 'Run 2 selected movies?' })
		.getByRole('button', { name: 'Run', exact: true })
		.click();
	const note = page.getByTestId('runs-note');
	await expect(note).toHaveText(
		'No new runs queued: every movie already has a run queued or in progress.'
	);
	await expect(note.getByRole('link')).toHaveCount(0);
	await expect(page.getByTestId('select-bar')).toHaveCount(0);
});
