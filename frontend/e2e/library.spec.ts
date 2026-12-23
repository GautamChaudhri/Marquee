import type { Page } from '@playwright/test';
import { fits, open, passes, whole } from './checks';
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

async function openFilters(page: Page) {
	await page.getByTestId('open-filters').click();
	return page.getByRole('dialog', { name: 'Filters and sort' });
}

test('the Library renders the grid, loads more, and filters', async ({ page }) => {
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(48);
	await expect(page.getByText('Movies: 60', { exact: true })).toBeVisible();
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
		'Origin: Marquee'
	);

	// Moon sorts last, past the first page.
	await pressLoadMore(page);
	await expect(tiles).toHaveCount(60);
	await expect(tiles.filter({ hasText: 'Moon' }).getByText('No poster')).toBeVisible();

	await page.getByLabel('Search movies').fill('arr');
	await expect(page).toHaveURL(/\?q=arr$/);
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Arrival');
	await page.getByLabel('Search movies').fill('');
	await expect(tiles).toHaveCount(48);

	// Each choice in the popup applies at once, to the address and to the grid behind it.
	const popup = await openFilters(page);
	await popup.getByLabel('Origin').selectOption('marquee');
	await expect(page).toHaveURL('/?origin=marquee');
	await expect(tiles).toHaveCount(1);
	await expect(page.getByText('Movies: 1', { exact: true })).toBeVisible();
	await popup.getByLabel('Origin').selectOption('any');

	await popup.getByLabel('Poster').selectOption('no');
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Moon');
	await popup.getByLabel('Poster').selectOption('any');

	await popup.getByLabel('Runs').selectOption('yes');
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Heat');
	await popup.getByText('Close', { exact: true }).click();

	await page.getByLabel('Search movies').fill('nothing like this');
	await expect(page.getByText('No matches', { exact: true })).toBeVisible();
	// "No matches" says it: no count of zero beside it.
	await expect(page.getByText(/^Movies:/)).toHaveCount(0);
	await page.getByRole('button', { name: 'Clear filters' }).click();
	await expect(tiles).toHaveCount(48);
});

test('Sync now says what happened and links to Activity', async ({ page }) => {
	await page.getByRole('button', { name: 'Sync now' }).click();
	const note = page.getByTestId('sync-note');
	await expect(note).toContainText(/Sync: .+ · Job \d+/);
	await expect(note).toContainText('Succeeded', { timeout: 10_000 });
	// The state is said once, and the toast says it the same way.
	await expect(note).toHaveText(/^Sync: Succeeded · Job \d+\s*View in Activity$/);
	await expect(page.getByText('Sync: Succeeded', { exact: true })).toBeVisible();
	const link = note.getByRole('link', { name: 'View in Activity' });
	// It follows other words on its line, so it is underlined at rest.
	await expect(link).toHaveCSS('text-decoration-line', 'underline');
	await link.click();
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
	await expect(meta).toContainText(/Reviewed|Awaiting review/);
	await expect(meta).not.toContainText(/blind/i);
	await expect(meta.getByRole('link', { name: 'View in Review' })).toBeVisible();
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
	await expect(page.getByText('No runs', { exact: true })).toBeVisible();
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-job')).toContainText(/Run: .+ · Job \d+/);
	await expect(page.getByTestId('run-job')).toContainText('Succeeded', { timeout: 10_000 });
	await expect(page.getByText('Run: Succeeded', { exact: true })).toBeVisible();
	await expect(
		page.getByTestId('run-job').getByRole('link', { name: 'View in Activity' })
	).toBeVisible();
	await expect(page.getByTestId('candidates').locator('li')).toHaveCount(4);

	// A run of this movie is already queued: that job is shown, not a second one, and its
	// line says the state once; no note repeats it.
	await page.goto('/movies/3');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-job')).toContainText(/Run: Queued · Job \d+/);
	await expect(page.getByTestId('run-note')).toHaveCount(0);

	await page.goto('/movies/4');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-note')).toHaveText(
		'Not queued: Moon has no TMDB details yet. Sync the library first.'
	);
	await expect(page.getByText('No poster').first()).toBeVisible();
	// No poster: the frame says it, and no caption repeats it.
	await expect(page.getByTestId('poster-origin')).toHaveCount(0);
});

test('a restore asks first, then follows its job', async ({ page }) => {
	await page.goto('/movies/1');
	await expect(page.getByTestId('poster-history')).toContainText('Previous: Yours');
	await expect(page.getByTestId('poster-history').locator('img').first()).toHaveAttribute(
		'src',
		/\/api\/deployments\/\d+\/backup/
	);
	const buttons = page.getByRole('button', { name: 'Restore', exact: true });
	await buttons.last().click();
	const dialog = page.getByRole('dialog', { name: 'Restore previous poster?' });
	await expect(dialog).toContainText(/Restores your poster from before deployment \d+\./);
	await expect(dialog).toContainText('The current poster is backed up first.');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toHaveCount(0);

	await buttons.last().click();
	await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click();
	await expect(page.getByTestId('restore-job')).toContainText(/Restore: .+ · Job \d+/);
	await expect(page.getByTestId('restore-job')).toContainText('Succeeded', { timeout: 10_000 });
	await expect(page.getByText('Restore: Succeeded', { exact: true })).toBeVisible();
});

test('the caption says who chose the poster', async ({ page }) => {
	// Heat's poster is the owner's own file; Alien's the deploy policy wrote.
	await page.goto('/movies/1');
	await expect(page.getByTestId('poster-origin')).toHaveText('Origin: Yours');
	await page.goto('/movies/2');
	await expect(page.getByTestId('poster-history').locator('li')).toHaveCount(1);
	await expect(page.getByTestId('poster-origin')).toHaveText(
		'Origin: Marquee · Chosen by: Deploy policy'
	);

	// The same poster, written because the owner chose it, reads as theirs.
	await resetBackend({ deployedBy: 'owner' });
	await page.goto('/movies/2');
	await expect(page.getByTestId('poster-history').locator('li')).toHaveCount(1);
	await expect(page.getByTestId('poster-origin')).toHaveText('Origin: Marquee · Chosen by: You');
	await expect(page.locator('main')).not.toContainText('Deploy policy');
});

test('an unknown movie says so in words', async ({ page }) => {
	await page.goto('/movies/999');
	await expect(page.getByRole('alert')).toHaveText('Movie not found');
	// Trying again would find nothing, and there is no movie to run.
	await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Run', exact: true })).toHaveCount(0);
	await expect(page.getByRole('link', { name: 'Library' }).last()).toHaveAttribute('href', '/');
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
	await expect(button).toHaveAttribute(
		'title',
		'Scope: Movies with no poster and no run queued, running, or awaiting review'
	);
	await expect(button).toHaveText(/Run missing\s*Movies: 3$/);
	await expect(button).toBeEnabled();

	await button.click();
	const confirm = page.getByRole('dialog', { name: 'Run 3 movies with no poster?' });
	await expect(confirm).toContainText(
		'Estimated time: ~1 min · Results: In Review as each run finishes'
	);
	await confirm.getByRole('button', { name: 'Cancel' }).click();
	await expect(confirm).toHaveCount(0);
	expect(await receivedBodies('/api/runs/batch')).toEqual([]);

	await button.click();
	await page
		.getByRole('dialog', { name: 'Run 3 movies with no poster?' })
		.getByRole('button', { name: 'Run', exact: true })
		.click();
	await expect(page.getByText('Runs queued: 3')).toBeVisible();
	const sent = await receivedBodies('/api/runs/batch');
	expect(sent.at(-1)).toEqual({ scope: 'needs-poster' });
	// The movies being run leave the count: nothing is left, so the button is disabled.
	await expect(button).toBeDisabled();
	await expect(button).toHaveText('Run missing');
	const note = page.getByTestId('runs-note');
	await expect(note).toContainText(/Runs: .+ · Job \d+/);
	await expect(note).toContainText('Succeeded', { timeout: 15_000 });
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
	await expect(failed).toContainText('Failed to load: The fake failed this request on purpose');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	await expect(failed).toHaveCount(0);
});

test('Sync now spins until its sync job ends', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/');
	const button = page.getByTestId('sync-now');
	await button.click();
	await expect(page.getByTestId('sync-note')).toContainText(/Sync: Queued · Job \d+/);
	await expect(button).toBeDisabled();
	await expect(button).toHaveAttribute('aria-busy', 'true');
	await releaseJobs();
	await expect(page.getByTestId('sync-note')).toContainText('Succeeded', { timeout: 10_000 });
	await expect(button).toBeEnabled();
	await expect(button).not.toHaveAttribute('aria-busy');
});

test('the Filters button opens every filter and the sort, and takes the focus back', async ({
	page
}) => {
	const button = page.getByTestId('open-filters');
	await expect(button).toHaveAccessibleName('Filters');
	const popup = await openFilters(page);
	await expect(popup.getByRole('heading')).toHaveText(['Filters and sort', 'Filters', 'Sort']);
	for (const [label, options] of [
		['Poster', ['Any', 'Present', 'Missing']],
		['Origin', ['Any', 'Yours', 'Marquee']],
		['Runs', ['Any', 'Has run', 'Never run']],
		['Review', ['Any', 'Awaiting', 'Not awaiting']],
		['Text settings', ['Any', 'Movie-specific']],
		['Sort by', ['Title', 'Year', 'Added']]
	] as const) {
		await expect(popup.getByLabel(label).locator('option')).toHaveText([...options]);
	}
	await expect(popup.getByRole('radio')).toHaveCount(2);
	// Nothing to save: what is chosen applies at once.
	await expect(popup.getByRole('button')).toHaveText(['', 'Reset', 'Close']);
	await popup.getByText('Close', { exact: true }).click();
	await expect(popup).toHaveCount(0);
	await expect(button).toBeFocused();
	await page.keyboard.press('Enter');
	await expect(popup).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);
	await expect(button).toBeFocused();
});

test('the Filters button counts what is in use, and Reset puts it all back', async ({ page }) => {
	const button = page.getByTestId('open-filters');
	// An address from before the popup still says what it said.
	await page.goto('/?q=film&poster=yes&sort=year&unavailable=1&order=asc');
	await expect(page.getByLabel('Search movies')).toHaveValue('film');
	// The search and the sort do not count.
	await expect(button).toHaveAccessibleName(/^Filters\s*In use: 2$/);
	const popup = await openFilters(page);
	await expect(popup.getByLabel('Poster')).toHaveValue('yes');
	await expect(popup.getByTestId('show-unavailable')).toBeChecked();
	await expect(popup.getByLabel('Sort by')).toHaveValue('year');
	const chosen = popup.getByRole('radio', { checked: true });
	await expect(chosen).toHaveAccessibleName('Ascending');
	await popup.getByLabel('Origin').selectOption('library');
	await expect(button).toContainText('In use: 3');

	// Another sort starts in its own direction.
	await popup.getByLabel('Sort by').selectOption('added');
	await expect(chosen).toHaveAccessibleName('Descending');
	await expect(page).not.toHaveURL(/order=/);

	const reset = popup.getByRole('button', { name: 'Reset' });
	await reset.focus();
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL('/?q=film');
	await expect(page.getByLabel('Search movies')).toHaveValue('film');
	await expect(popup.getByLabel('Poster')).toHaveValue('any');
	await expect(popup.getByLabel('Origin')).toHaveValue('any');
	await expect(popup.getByTestId('show-unavailable')).not.toBeChecked();
	await expect(popup.getByLabel('Sort by')).toHaveValue('title');
	await expect(chosen).toHaveAccessibleName('Ascending');
	await expect(reset).toBeDisabled();
	// The button that was pressed is off now; the keyboard stays in the popup.
	await expect(popup).toBeFocused();
	// With nothing in use there is no dot.
	await expect(button).toHaveText('Filters');
	// The sort alone can be reset too, and is no filter.
	await popup.getByText('Descending').click();
	await expect(reset).toBeEnabled();
	await expect(button).toHaveText('Filters');
});

test('Library filters by review status, reverses sort, and runs selected movies', async ({
	page
}) => {
	const popup = await openFilters(page);
	await popup.getByLabel('Review').selectOption('yes');
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(4);
	await popup.getByLabel('Review').selectOption('any');
	await expect(tiles).toHaveCount(48);

	// Reverse sort order (Title descending starts at Moon, not Alien).
	await expect(tiles.first()).toContainText('Alien');
	const direction = popup.getByRole('radiogroup', { name: 'Direction' });
	await expect(direction.getByRole('radio', { name: 'Ascending' })).toBeChecked();
	await direction.getByText('Descending').click();
	await expect(page).toHaveURL(/order=desc/);
	await expect(direction.getByRole('radio', { name: 'Descending' })).toBeChecked();
	await expect(tiles.first()).toContainText('Moon');
	await direction.getByText('Ascending').click();
	await expect(tiles.first()).toContainText('Alien');
	await popup.getByText('Close', { exact: true }).click();

	// Multi-select batch run queues only the chosen movies after confirmation.
	await page.getByTestId('toggle-select').click();
	await expect(page.getByTestId('select-bar')).toBeVisible();
	await tiles.filter({ hasText: 'Alien' }).click();
	await tiles.filter({ hasText: 'Film 07' }).click();
	await expect(page.getByTestId('select-bar')).toContainText('Selected: 2');
	await page.getByTestId('run-selected').click();
	const dialog = page.getByRole('dialog', { name: 'Run 2 selected movies?' });
	await expect(dialog).toContainText(
		'Estimated time: ~1 min · Results: In Review as each run finishes'
	);
	await dialog.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('runs-note')).toContainText(/Runs: .+ · Job \d+/);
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
		'Runs queued: 0 · Reason: Every movie is already queued or running'
	);
	await expect(note.getByRole('link')).toHaveCount(0);
	await expect(page.getByTestId('select-bar')).toHaveCount(0);
});

test('a tile is as tall while it loads as with its movie', async ({ page }) => {
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	const loaded = (await page.getByTestId('movie-tile').first().boundingBox())!;
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route(
		(url) => url.pathname === '/api/movies',
		async (route) => {
			await held;
			await route.continue();
		}
	);
	await page.reload();
	const loading = (await page.getByTestId('loading-tile').first().boundingBox())!;
	expect(Math.abs(loading.height - loaded.height)).toBeLessThan(1);
	expect(Math.abs(loading.width - loaded.width)).toBeLessThan(1);
	release();
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	await expect(page.getByTestId('loading-tile')).toHaveCount(0);
});

test("while movies are selected the actions are the selection's, and the tiles keep their size", async ({
	page
}) => {
	const picture = page.getByTestId('movie-tile').first().locator('img');
	const before = (await picture.boundingBox())!;
	await page.getByTestId('toggle-select').click();
	await expect(page.getByTestId('sync-now')).toHaveCount(0);
	await expect(page.getByTestId('run-missing')).toHaveCount(0);
	await expect(page.getByTestId('run-selected')).toBeDisabled();
	await page.getByTestId('movie-tile').first().click();
	await expect(page.getByTestId('select-bar')).toContainText('Selected: 1');
	const after = (await picture.boundingBox())!;
	expect([after.width, after.height]).toEqual([before.width, before.height]);

	await page.getByRole('button', { name: 'Clear selection' }).click();
	await expect(page.getByTestId('run-selected')).toBeDisabled();
	// The same button ends it, and keeps the focus.
	const toggle = page.getByTestId('toggle-select');
	await expect(toggle).toHaveText('Cancel');
	await toggle.click();
	await expect(toggle).toHaveText('Select');
	await expect(toggle).toBeFocused();
	await expect(page.getByTestId('sync-now')).toBeVisible();
});

test('a refused run says so once, under the toolbar', async ({ page }) => {
	await page.getByTestId('toggle-select').click();
	await page.getByTestId('movie-tile').first().click();
	await failNext('/api/runs/batch', 409);
	await page.getByTestId('run-selected').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('runs-note')).toHaveText(
		'Not queued: The fake failed this request on purpose'
	);
	await expect(page.getByText('The fake failed this request on purpose')).toHaveCount(1);
});

for (const theme of ['dark', 'light'])
	test(`at 390 px the toolbar and the filters fit in ${theme}, while selecting too`, async ({
		page
	}) => {
		await page.setViewportSize({ width: 390, height: 844 });
		await open(page, '/?origin=marquee&review=yes', theme);
		const main = page.getByRole('main');
		const button = page.getByTestId('open-filters');
		await expect(button).toHaveAccessibleName(/^Filters\s*In use: 2$/);
		await fits(page, main);
		await page.getByTestId('toggle-select').click();
		await expect(page.getByTestId('select-bar')).toBeVisible();
		await fits(page, main);

		await button.click();
		const popup = page.getByTestId('filters-dialog');
		await whole(page, popup, popup.getByText('Close', { exact: true }));
		// Two columns of one width.
		const left = (await popup.getByLabel('Poster').boundingBox())!;
		const right = (await popup.getByLabel('Origin').boundingBox())!;
		expect(Math.abs(left.width - right.width)).toBeLessThan(1);
		expect(right.y).toBe(left.y);
		await passes(page, theme);
	});

test('a restore that takes a poster away is red, and its failure is said once in the history', async ({
	page
}) => {
	// Nothing stood in Alien's folder before its deployment, so undoing it removes the poster.
	await page.goto('/movies/2');
	await page.getByRole('button', { name: 'Restore', exact: true }).click();
	const dialog = page.getByRole('dialog', { name: 'Remove current poster?' });
	await expect(dialog).toContainText(
		/Removes the current poster: there was none before deployment \d+\. It is backed up first\./
	);
	const remove = dialog.getByRole('button', { name: 'Remove', exact: true });
	await expect(remove).toHaveClass(/danger/);
	await page.route(/\/api\/deployments\/\d+\/restore$/, (route) =>
		route.fulfill({ status: 409, json: { detail: 'the poster is gone' } })
	);
	await remove.click();
	await expect(page.getByTestId('restore-note')).toHaveText('Not restored: The poster is gone');
	await expect(page.getByText('The poster is gone')).toHaveCount(1);
	await expect(page.getByTestId('restore-job')).toHaveCount(0);

	// Heat has a poster now, which a restore overwrites.
	await page.goto('/movies/1');
	await page.getByRole('button', { name: 'Restore', exact: true }).last().click();
	await expect(
		page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true })
	).toHaveClass(/danger/);
});

test('a movie that fails to load says so, and tries again', async ({ page }) => {
	await failNext('/api/movies/1', 500, 'GET');
	await page.goto('/movies/1');
	const failed = page.getByRole('alert');
	await expect(failed).toContainText('Failed to load: The fake failed this request on purpose');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByRole('heading', { name: 'Heat', level: 1 })).toBeVisible();
});

const WHY = 'The fake failed this request on purpose';

/** Follow a held batch, then queue movies whose runs are all queued already (or have the
 *  request refused): what the second request did shows beside the first batch. */
async function secondBatch(page: Page, refused: boolean) {
	await resetBackend({ needsPoster: 3, hold: true });
	await page.goto('/');
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(48);
	await queueRuns([2, 7]);
	await page.getByTestId('run-missing').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('runs-note')).toContainText(/Runs: .+ · Job \d+/);

	await page.getByTestId('toggle-select').click();
	await tiles.filter({ hasText: 'Alien' }).click();
	await tiles.filter({ hasText: 'Film 07' }).click();
	await page.getByTestId('run-selected').click();
	if (refused) await failNext('/api/runs/batch', 409);
	await page.getByRole('dialog').getByRole('button', { name: 'Run', exact: true }).click();
	return page.getByTestId('runs-message');
}

test('why nothing was queued goes when the batch beside it ends', async ({ page }) => {
	const message = await secondBatch(page, false);
	await expect(message).toHaveText(
		'Runs queued: 0 · Reason: Every movie is already queued or running'
	);
	await releaseJobs();
	await expect(page.getByTestId('runs-note')).toContainText('Runs: Succeeded', { timeout: 15_000 });
	await expect(message).toHaveCount(0);
});

test('a refused batch still says so after the batch beside it ends', async ({ page }) => {
	const message = await secondBatch(page, true);
	await expect(message).toHaveText(`Not queued: ${WHY}`);
	await releaseJobs();
	await expect(page.getByTestId('runs-note')).toContainText('Runs: Succeeded', { timeout: 15_000 });
	await expect(message).toHaveText(`Not queued: ${WHY}`);
});

test('a refused sync says it was not queued', async ({ page }) => {
	await failNext('/api/sync', 409);
	await page.getByTestId('sync-now').click();
	await expect(page.getByTestId('sync-note')).toHaveText(`Not queued: ${WHY}`);
	await expect(page.getByTestId('sync-now')).toBeEnabled();
});

test('"Include unavailable" asks for the movies without a file, which are marked', async ({
	page
}) => {
	await expect(page.getByTestId('movie-tile')).toHaveCount(48);
	// The fake library has none: the first movie loses its file when they are asked for.
	await page.route(
		(url) =>
			url.pathname === '/api/movies' && url.searchParams.get('include_unavailable') === 'true',
		async (route) => {
			const response = await route.fetch();
			const body = await response.json();
			body.items[0].has_file = false;
			await route.fulfill({ response, json: body });
		}
	);
	await expect(page.getByText('Unavailable', { exact: true })).toHaveCount(0);
	const popup = await openFilters(page);
	await popup.getByRole('checkbox', { name: 'Include unavailable' }).check();
	await expect(page).toHaveURL(/unavailable=/);
	await expect(page.getByTestId('movie-tile').first()).toContainText('Unavailable');
	await expect(page.getByText('Unavailable', { exact: true })).toHaveCount(1);
});

test('a poster that does not load says so, on its tile and on its page', async ({ page }) => {
	await page.route(/\/api\/movies\/2\/poster/, (route) => route.fulfill({ status: 404 }));
	await page.reload();
	await expect(page.getByTestId('movie-tile').filter({ hasText: 'Alien' })).toContainText(
		'Poster not loaded'
	);
	await expect(page.getByText('Poster not loaded')).toHaveCount(1);
	await page.goto('/movies/2');
	await expect(page.getByText('Poster not loaded', { exact: true })).toBeVisible();
});

test('a job that cannot be read says so until it is read again', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/movies/1');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await page.getByRole('button', { name: 'Restore', exact: true }).last().click();
	await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click();
	const cases = ['run', 'restore'].map((name) => ({
		job: page.getByTestId(`${name}-job`),
		note: page.getByTestId(`${name}-note`)
	}));
	for (const { job, note } of cases) {
		await expect(job).toContainText('Queued');
		await expect(note).toHaveCount(0);
	}
	const one = /\/api\/jobs\/\d+$/;
	await page.route(one, (route) => route.fulfill({ status: 500, json: { detail: 'no answer' } }));
	for (const { job, note } of cases) {
		await expect(note).toHaveText('Failed to load: No answer');
		// The line and its note stand apart, beside each other or one under the other.
		const line = (await job.boundingBox())!;
		const said = (await note.boundingBox())!;
		const across = said.x - (line.x + line.width);
		const down = said.y - (line.y + line.height);
		expect(Math.max(across, down)).toBeGreaterThanOrEqual(8);
	}
	await page.unroute(one);
	for (const { job, note } of cases) {
		await expect(note).toHaveCount(0);
		await expect(job).toContainText('Queued');
	}
});
