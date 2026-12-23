import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

test('The System tab shows the installation in plain tables', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=system');
	// The header counts one issue (a job waiting to be tried again), so the tab does too.
	await expect(page.getByTestId('worker-badge')).toContainText('Issues: 1');
	await expect(page.getByTestId('problems').getByRole('listitem')).toHaveText([
		'Open in Activity: 1'
	]);
	await expect(page.getByTestId('no-problems')).toHaveCount(0);
	await expect(page.getByTestId('schema')).toContainText('0005 · Latest');
	await expect(page.getByTestId('worker')).toContainText('Running · Since:');
	await expect(page.getByTestId('worker')).toContainText(
		/ · Running: \d+\s+· Queued: \d+ · Failed: \d+/
	);
	const settings = page.getByTestId('settings');
	await expect(settings).toContainText('/srv/media/movies/4K');
	await expect(settings).toContainText('/srv/marquee/data');
	// On the host the paths are this machine's: no note about containers.
	await expect(page.getByTestId('paths-note')).toHaveCount(0);
	await expect(settings).not.toContainText('(container)');
	await expect(page.getByTestId('library')).toContainText('Yours: 58 · Marquee: 1');
	await expect(page.getByTestId('library')).toContainText(
		'In use: 59 liked, 0 disliked · Replaced: 1 liked, 0 disliked'
	);
	// A blind evaluation's runs are counted on their own line, never among the runs.
	await expect(page.getByText('Training posters', { exact: true })).toBeVisible();
	await expect(page.getByTestId('masked-runs')).toHaveText('Completed: 147 · Failed: 1');
	await expect(page.getByTestId('models').locator('tbody tr')).toHaveCount(3);
	// No raw JSON anywhere, and nothing on the tab changes a setting.
	const panel = page.getByTestId('settings-system');
	await expect(panel).not.toContainText('{');
	// One button: the health check, which only reads.
	await expect(panel.getByRole('button')).toHaveText(['Run health check']);
	await expect(panel.locator('select, input')).toHaveCount(0);
	// Radarr's facts are on the Connections tab, not repeated here.
	await expect(panel).not.toContainText('Last sync');
	await expect(page.getByTestId('library')).not.toContainText('With a file');
	// The policy, the schedules, the dumps, retention, and storage are on their own tabs.
	for (const moved of ['Deploy policy', 'Library sync', 'Database backup', 'Retention', 'Storage'])
		await expect(panel).not.toContainText(moved);
	await expect(page.getByTestId('backup')).toHaveCount(0);
	await expect(page.getByTestId('storage')).toHaveCount(0);
});

test('The System tab says so when there is no issue', async ({ page }) => {
	await resetBackend({ issues: 'none' });
	await signIn(page);
	await page.goto('/settings?tab=system');
	await expect(page.getByTestId('no-problems')).toHaveText('Issues: None');
	await expect(page.getByTestId('problems')).toHaveCount(0);
});

test('The System tab marks a schema behind, a missing model, a stopped worker, an overdue dump, and failed maintenance in words', async ({
	page
}) => {
	await resetBackend({ problems: true });
	await signIn(page);
	await page.goto('/settings?tab=system');
	const problems = page.getByTestId('problems').locator('li');
	await expect(problems).toHaveCount(7);
	await expect(problems.nth(0)).toHaveText('Database schema: Behind. Guide: README');
	await expect(problems.nth(1)).toContainText('Model file missing: models/dinov2-vits14.onnx.');
	await expect(problems.nth(2)).toContainText('Worker: Stopped. Queued jobs do not run.');
	await expect(problems.nth(2).getByRole('link', { name: 'View in Activity' })).toHaveAttribute(
		'href',
		'/activity'
	);
	await expect(problems.nth(3)).toContainText('Open in Activity: ');
	await expect(problems.nth(4)).toContainText('Database backup: Overdue');
	await expect(problems.nth(4).getByRole('link', { name: 'Backups and storage' })).toHaveAttribute(
		'href',
		'/settings?tab=backups'
	);
	await expect(problems.nth(5)).toContainText('Last database backup: Failed (job 42)');
	await expect(problems.nth(5).getByRole('link', { name: 'View in Activity' })).toHaveAttribute(
		'href',
		'/activity?job=42'
	);
	await expect(problems.nth(6)).toContainText('Last retention: Failed (job 43)');
	await expect(problems.nth(6).getByRole('link', { name: 'View in Activity' })).toHaveAttribute(
		'href',
		'/activity?job=43'
	);
	await expect(page.getByTestId('schema')).toContainText('0004 · Behind, required: 0005');
	await expect(page.getByTestId('models')).toContainText('Missing');
	await expect(page.getByTestId('worker')).toContainText('Stopped');
});

test('The System tab says the paths are the container’s in the container', async ({ page }) => {
	await resetBackend({ production: true });
	await signIn(page);
	await page.goto('/settings?tab=system');
	const settings = page.getByTestId('settings');
	await expect(settings).toContainText('Library folders (container)');
	await expect(settings).toContainText('Data folder (container)');
	await expect(settings).toContainText('/media/movies/4K');
	await expect(page.getByTestId('paths-note')).toHaveText(
		'Host paths: Set in .env (MOVIE_LIBRARY_HOST_PATH, MARQUEE_DATA_HOST_PATH)'
	);
});

test('The System tab credits TMDB with its logo and the notice its terms ask for', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=system');
	const credits = page.getByTestId('credits');
	await expect(credits).toContainText(
		'This product uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.'
	);
	const logo = credits.getByAltText('TMDB');
	await expect(logo).toHaveAttribute('src', '/tmdb-logo.svg');
	// The logo is served by the web app itself, and it loads.
	await expect
		.poll(() => logo.evaluate((img: HTMLImageElement) => img.naturalWidth))
		.toBeGreaterThan(0);
	// Smaller than Marquee's own name in the navigation.
	const logoHeight = (await logo.boundingBox())!.height;
	const brandHeight = (await page
		.getByRole('link', { name: /marquee/i })
		.first()
		.boundingBox())!.height;
	expect(logoHeight).toBeLessThan(brandHeight);
	await expect(credits).toContainText('Default models: Personal, non-commercial use only');
});

test('every page names its icon, and the icon is served', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=system');
	const href = await page.locator('link[rel="icon"]').getAttribute('href');
	const icon = await page.request.get(new URL(href ?? '', page.url()).toString());
	expect(icon.status()).toBe(200);
	expect(icon.headers()['content-type']).toContain('image/svg+xml');
});

test('no Settings tab tells the owner to run a command', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	const tabs = ['general', 'connections', 'automation', 'engine', 'notifications', 'backups'];
	for (const tab of [...tabs, 'system']) {
		await page.goto(`/settings?tab=${tab}`);
		await expect(page.locator('main')).not.toContainText('Loading…');
		await expect(page.locator('main')).not.toContainText(
			/docker (compose|exec)|marquee (db|taste|models|doctor|worker)/
		);
	}
});
