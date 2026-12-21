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
	await expect(rows.nth(0).getByTestId('folder-radarr')).toHaveText('/plunder/movies/1080p');
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/movies/1080p');
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText(
		'Movie folders: 62 of 62 found. Writable.'
	);
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText('Checked:');
	await expect(card.getByTestId('folders-example')).toContainText(
		'/plunder/movies/1080p/Heat (1995)'
	);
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
		'Not found in this container. compose.yaml mounts the library at /media/movies.'
	);
	await expect(rows.nth(1).getByTestId('folder-status')).toContainText(
		'Movie folders: 92 of 94 found. Missing: 2. Not writable by the worker.'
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
	await expect(rows.nth(0).getByTestId('folder-status')).toContainText('No folder chosen.');

	await card.getByTestId('folders-detect').click();
	await expect(card.getByTestId('folders-detected')).toHaveText(
		'Detect: Proposed: 2. Not found: 0. Check them, then save.'
	);
	await expect(rows.nth(0).getByTestId('folder-input')).toHaveValue('/media/movies/1080p');
	await expect(rows.nth(1).getByTestId('folder-status')).toContainText(
		'Changed: save to check it.'
	);
	expect(await receivedBodies('/api/library-folders')).toEqual([]);

	// Typing lists the folders that match in the folder typed so far.
	const input = rows.nth(1).getByTestId('folder-input');
	await input.fill('/media/movies/');
	await expect(rows.nth(1).getByTestId('folder-option')).toHaveText(['1080p', '4K']);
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
				{ radarr: '/plunder/movies/1080p', local: '/media/movies/1080p' },
				{ radarr: '/plunder/movies/4K', local: '/media/movies/4K' }
			]
		}
	]);
});

test('Library folders: a refused folder names its row and nothing is saved', async ({ page }) => {
	await resetBackend({ folders: 'none' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	const rows = card.getByTestId('folder-row');
	await rows.nth(1).getByTestId('folder-input').fill('/media/movies/8K');
	await card.getByTestId('save').click();
	await expect(card.getByTestId('folders-error')).toHaveText(
		'Row 1: Folder in Marquee does not exist on this machine.'
	);
	await expect(card.getByTestId('save-state')).toHaveText('Unsaved changes');
	await card.getByTestId('revert').click();
	await expect(rows.nth(1).getByTestId('folder-input')).toHaveValue('');
});

test('Library folders: set by the environment, read-only', async ({ page }) => {
	await resetBackend({ folders: 'environment' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-env')).toHaveText(
		'Set by MOVIE_ROOTS in the environment.'
	);
	await expect(card.getByTestId('folder-input')).toHaveCount(0);
	await expect(card.getByTestId('folder-local').first()).toHaveText('/media/movies/1080p');
	await expect(card.getByTestId('folders-detect')).toHaveCount(0);
	await expect(card.getByTestId('save')).toHaveCount(0);
});

test('Library folders: without Radarr the saved folders are shown with a note', async ({
	page
}) => {
	await resetBackend({ folders: 'noradarr' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const card = page.getByTestId('library-folders');
	await expect(card.getByTestId('folders-radarr-note')).toHaveText(
		'Radarr did not answer. Showing the saved folders only.'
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
