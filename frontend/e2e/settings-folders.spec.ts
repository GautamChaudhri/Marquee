import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

test('Library folders: each root folder, what was found there, and an example', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-summary')).toHaveText('Found: 2 of 2');
	const rows = card.getByTestId('folder-row');
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(0).getByTestId('folder-radarr')).toHaveText('/data/movies/1080p');
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/movies/1080p');
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText(
		'Movie folders found: 62 of 62 · Writable'
	);
	// Under its column the words are the heading's; without the headings they are the line's.
	const words = rows.nth(0).getByText('Movie folders found:', { exact: true });
	await expect(words).toHaveCSS('width', '1px');
	await page.setViewportSize({ width: 390, height: 844 });
	await expect(card.getByText('Folder in Radarr', { exact: true })).toBeHidden();
	expect((await words.boundingBox())!.width).toBeGreaterThan(60);
	await page.setViewportSize({ width: 1440, height: 900 });
	await expect(card.getByTestId('folders-example')).toContainText('/data/movies/1080p/Heat (1995)');
	await expect(card.getByTestId('folders-example')).toContainText(
		'/media/movies/1080p/Heat (1995)'
	);
	await expect(card.getByTestId('save-state')).toHaveText('No changes');
});

test('Library folders: each failure says what is wrong', async ({ page }) => {
	await resetBackend({ folders: 'missing', production: true });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-summary')).toHaveText('Found: 1 of 2');
	const rows = card.getByTestId('folder-row');
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText(
		'Not found in this container · Library mount in compose.yaml: /media/movies'
	);
	await expect(rows.nth(1).getByTestId('folder-status')).toContainText(
		'Movie folders found: 92 of 94 · Read-only: Posters cannot be deployed'
	);
});

test('Library folders: Detect proposes, the picker browses, and Save sends every row', async ({
	page
}) => {
	await resetBackend({ folders: 'none' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-summary')).toHaveText('Found: 0 of 2');
	const rows = card.getByTestId('folder-row');
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText('Folder: Not set');

	await card.getByTestId('folders-detect').click();
	await expect(card.getByTestId('folders-detected')).toHaveText(
		'Proposed: 2 · Not found: 0 · Review, then save'
	);
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/movies/1080p');
	await expect(rows.nth(1).getByTestId('folder-status')).toContainText('Unsaved · Checked on save');
	expect(await receivedBodies('/api/library-folders')).toEqual([]);

	// Typing lists the folders that match in the folder typed so far.
	const input = rows.nth(1).getByTestId('folder-input');
	await input.fill('/media/movies/');
	const options = rows.nth(1).getByTestId('folder-option');
	await expect(options).toHaveText(['1080p', '4K']);
	// Gold marks the option the keys are on; the pointer's is grey, and can be told from the list.
	const fill = (element: Element) => getComputedStyle(element).backgroundColor;
	const resting = await options.nth(1).evaluate(fill);
	await options.nth(1).hover();
	const hovered = await options.nth(1).evaluate(fill);
	expect(hovered).not.toBe(resting);
	expect(hovered).not.toBe(await options.nth(1).locator('..').evaluate(fill));
	await input.press('ArrowDown');
	expect(await options.nth(0).evaluate(fill)).not.toBe(hovered);
	await expect(input).not.toHaveAttribute('aria-invalid');
	await input.fill('media/movies');
	await expect(rows.nth(1).getByTestId('folder-problem')).toHaveText('Path must start with /');
	await expect(input).toHaveAttribute('aria-invalid', 'true');
	await expect(input).toHaveAccessibleDescription('Path must start with /');
	await input.fill('/media/movies/4');
	await expect(rows.nth(1).getByTestId('folder-option')).toHaveText(['4K']);
	await input.press('ArrowDown');
	await input.press('Enter');
	await expect(input).toHaveValue('/media/movies/4K');

	// The folder button opens the same listing in a popup.
	await rows.nth(1).getByTestId('folder-browse').click();
	const modal = page.getByTestId('folder-modal');
	await expect(modal.getByTestId('folder-path')).toHaveText('/media/movies/4K');
	await modal.getByTestId('folder-up').click();
	await expect(modal.getByTestId('folder-path')).toHaveText('/media/movies');
	await modal.getByTestId('folder-child').filter({ hasText: '4K' }).click();
	await modal.getByTestId('folder-use').click();
	await expect(modal).toBeHidden();
	await expect(input).toHaveValue('/media/movies/4K');

	await card.getByTestId('save').click();
	await expect(page.getByText('Library folders: Saved')).toBeVisible();
	await expect(card.getByTestId('folders-summary')).toHaveText('Found: 2 of 2');
	await expect(card.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/library-folders')).toEqual([
		{
			pairs: [
				{ radarr: '/data/movies/1080p', local: '/media/movies/1080p' },
				{ radarr: '/data/movies/4K', local: '/media/movies/4K' }
			]
		}
	]);
});

test('Library folders: a refused folder is said under its row, and nothing is saved', async ({
	page
}) => {
	await resetBackend({ folders: 'none' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	const rows = card.getByTestId('folder-row');
	const second = rows.nth(1).getByTestId('folder-input');
	const refusal = card.getByTestId('folder-refusal');
	await second.fill('/media/movies/8K');
	await card.getByTestId('save').click();
	// The only row sent is the card's second: the API calls it row 1.
	await expect(rows.nth(1).getByTestId('folder-refusal')).toHaveText(
		'Folder in Marquee: Not found on this machine'
	);
	await expect(refusal).toHaveCount(1);
	await expect(second).toHaveAttribute('aria-invalid', 'true');
	await expect(second).toHaveAccessibleDescription(/Folder in Marquee: Not found on this machine$/);
	await expect(card.getByTestId('folders-error')).toHaveCount(0);
	await expect(card.getByTestId('save-state')).toHaveText('Unsaved changes');

	// A refusal of Radarr's side stands there too; one that names no row sent, in the notice.
	let detail = 'Row 1: Folder in Radarr: Already listed';
	await page.route('**/api/library-folders', (route) =>
		route.request().method() === 'PUT'
			? route.fulfill({ status: 422, json: { detail } })
			: route.fallback()
	);
	await card.getByTestId('save').click();
	await expect(rows.nth(1).getByTestId('folder-refusal')).toHaveText(
		'Folder in Radarr: Already listed'
	);
	detail = 'Row 2: Folder in Radarr: Already listed';
	await card.getByTestId('save').click();
	await expect(card.getByTestId('folders-error')).toHaveText(detail);
	await expect(refusal).toHaveCount(0);
	await expect(second).not.toHaveAttribute('aria-invalid', 'true');

	await card.getByTestId('revert').click();
	await expect(second).toHaveValue('');
	await expect(card.getByTestId('folders-error')).toHaveCount(0);
});

test('Library folders: under the environment each row says where its folder comes from', async ({
	page
}) => {
	await resetBackend({ folders: 'environment' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-env')).toHaveText(
		'Source: MOVIE_ROOTS (environment) · Allowed folders: Inside MOVIE_ROOTS'
	);
	await expect(card.getByTestId('folders-summary')).toHaveText('Found: 2 of 2');
	const rows = card.getByTestId('folder-row');
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/movies/1080p');
	await expect(rows.nth(0).getByTestId('folder-origin')).toHaveText('Environment');
	await expect(rows.nth(0).getByTestId('folder-reset')).toHaveCount(0);
	await expect(rows.nth(0).getByTestId('folder-environment')).toHaveCount(0);
	await expect(rows.nth(1).getByTestId('folder-input')).toHaveValue('/media/uhd');
	await expect(rows.nth(1).getByTestId('folder-origin')).toHaveText('This page');
	await expect(rows.nth(1).getByTestId('folder-environment')).toHaveText(
		'Environment: /media/movies/4K'
	);
	await expect(card.getByTestId('folders-ignored')).toContainText('/mnt/share/Movies');
	await expect(card.getByTestId('folders-detect')).toBeEnabled();
	await expect(card.getByTestId('save-state')).toHaveText('No changes');
});

test('Library folders: under the environment a mapping is edited, reset, and saved', async ({
	page
}) => {
	await resetBackend({ folders: 'environment' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	const rows = card.getByTestId('folder-row');

	// Reset puts the environment's folder back, and the row is no longer sent.
	await rows.nth(1).getByTestId('folder-reset').click();
	await expect(rows.nth(1).getByTestId('folder-input')).toHaveValue('/media/movies/4K');
	await expect(rows.nth(1).getByTestId('folder-origin')).toHaveText('Environment');
	await expect(rows.nth(1).getByTestId('folder-status')).toContainText('Unsaved · Checked on save');

	// A folder outside MOVIE_ROOTS is refused on its own row, and nothing is saved.
	await rows.nth(0).getByTestId('folder-input').fill('/mnt/share/Movies');
	await expect(rows.nth(0).getByTestId('folder-origin')).toHaveText('This page');
	await card.getByTestId('folders-ignored-remove').click();
	await card.getByTestId('save').click();
	await expect(rows.nth(0).getByTestId('folder-refusal')).toHaveText(
		'Folder in Marquee: Outside MOVIE_ROOTS'
	);
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveAttribute('aria-invalid', 'true');
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveAccessibleDescription(
		/Folder in Marquee: Outside MOVIE_ROOTS$/
	);
	await expect(card.getByTestId('folders-error')).toHaveCount(0);
	await expect(card.getByTestId('save-state')).toHaveText('Unsaved changes');

	// The picker opens at the first MOVIE_ROOTS folder for an emptied row.
	await rows.nth(0).getByTestId('folder-input').fill('');
	await rows.nth(0).getByTestId('folder-browse').click();
	const modal = page.getByTestId('folder-modal');
	await expect(modal.getByTestId('folder-path')).toHaveText('/media');
	await modal.getByTestId('folder-child').filter({ hasText: 'uhd' }).click();
	await modal.getByTestId('folder-use').click();
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/uhd');

	await card.getByTestId('save').click();
	await expect(page.getByText('Library folders: Saved')).toBeVisible();
	expect((await receivedBodies('/api/library-folders')).at(-1)).toEqual({
		pairs: [{ radarr: '/data/movies/1080p', local: '/media/uhd' }]
	});
	await expect(card.getByTestId('folders-ignored')).toHaveCount(0);
	await expect(rows.nth(0).getByTestId('folder-origin')).toHaveText('This page');
	await expect(rows.nth(1).getByTestId('folder-origin')).toHaveText('Environment');
	await expect(card.getByTestId('folders-example')).toContainText('/media/uhd/Heat (1995)');
	await expect(card.getByTestId('save-state')).toHaveText('No changes');
});

test('Library folders: without Radarr the saved folders are shown with a note', async ({
	page
}) => {
	await resetBackend({ folders: 'noradarr' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-radarr-note')).toHaveText(
		'Radarr did not answer. Showing saved folders only.'
	);
	await expect(card.getByTestId('folders-summary')).toHaveCount(0);
	await expect(card.getByTestId('folder-row')).toHaveCount(2);
	await expect(card.getByTestId('folders-detect')).toBeDisabled();
});

test('Library folders: not set is a worker issue that leads to the card', async ({ page }) => {
	await resetBackend({ folders: 'none', issues: 'none' });
	await signIn(page);
	await page.goto('/activity');
	const issue = page.getByText('Library folders: Not set');
	await expect(issue).toBeVisible();
});

test('Library folders: a long folder name in the popup can be read whole', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 800 });
	await resetBackend();
	await signIn(page);
	const names = ['one', 'two'].map((end) => `A_long_folder_name_without_a_space_${end.repeat(9)}`);
	await page.route('**/api/filesystem?**', (route) =>
		route.fulfill({
			json: {
				path: '/media/movies',
				parent: '/media',
				children: names.map((name) => ({ name, path: `/media/movies/${name}` })),
				truncated: false,
				error: null
			}
		})
	);
	await page.goto('/settings?tab=connections');
	await page.getByTestId('folder-browse').first().click();
	const children = page.getByTestId('folder-modal').getByTestId('folder-child');
	await expect(children).toHaveText(names);
	for (const child of await children.all()) {
		const cut = await child.evaluate((button) => {
			const name = button.querySelector('code')!.getBoundingClientRect();
			const seen = button.querySelector('.words')!.getBoundingClientRect();
			return name.right > seen.right + 1 || name.bottom > seen.bottom + 1;
		});
		expect(cut).toBe(false);
		// Over more than one line, beside its icon.
		expect((await child.boundingBox())!.height).toBeGreaterThan(40);
	}
});
