import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

const EXAMPLE = 'Die Hard (1988) [Bluray-1080p]';

test('Poster file name: three choices, each with its example, and Custom edits the pattern', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	const example = page.getByTestId('poster-name-example');
	await expect(page.getByTestId('poster-name-poster')).toBeChecked();
	await expect(example).toHaveText('Example: poster.jpg');
	await expect(page.getByTestId('poster-name-pattern')).toHaveCount(0);

	await page.getByTestId('poster-name-row').getByText('Movie file name').click();
	await expect(example).toHaveText(`Example: ${EXAMPLE}.jpg`);
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');

	// Custom starts from the pattern in effect; the token goes in at the cursor, once.
	await page.getByTestId('poster-name-row').getByText('Custom').click();
	const field = page.getByTestId('poster-name-pattern');
	await expect(field).toHaveValue('{filename}');
	await expect(field).toBeFocused();
	await expect(page.getByTestId('poster-name-insert')).toBeDisabled();
	await field.fill('-poster');
	await field.press('Home');
	await page.getByTestId('poster-name-insert').click();
	await expect(field).toHaveValue('{filename}-poster');
	await expect(example).toHaveText(`Example: ${EXAMPLE}-poster.jpg`);
});

test('Poster file name: a refused pattern says why and disables Save', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	await page.getByTestId('poster-name-row').getByText('Custom').click();
	const field = page.getByTestId('poster-name-pattern');
	for (const [pattern, why] of [
		['poster.jpg', 'Leave out the extension; .jpg is added.'],
		['a:b', 'Not allowed in a file name: :'],
		['{filename}{filename}', '{filename} may appear once.'],
		['', 'Enter a name.']
	]) {
		await field.fill(pattern);
		await expect(page.getByTestId('poster-name-why')).toHaveText(why);
		await expect(field).toHaveAttribute('aria-invalid', 'true');
		await expect(page.getByTestId('poster-name-example')).toHaveCount(0);
		await expect(page.getByTestId('save')).toBeDisabled();
	}
	await field.fill('cover');
	await expect(page.getByTestId('poster-name-why')).toHaveCount(0);
	await expect(page.getByTestId('save')).toBeEnabled();
});

test('Poster file name: a changed name asks first, and the unchanged one asks nothing', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	await page.getByTestId('poster-name-row').getByText('Movie file name').click();
	await page.getByTestId('save').click();
	const dialog = page.getByRole('dialog', { name: 'Change the poster file name?' });
	await expect(dialog).toContainText('Posters recorded: 59.');
	await expect(dialog).toContainText('Files in the library are not renamed');
	await expect(dialog).toContainText(`New example: ${EXAMPLE}.jpg`);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	expect(await receivedBodies('/api/settings')).toEqual([]);

	await page.getByTestId('save').click();
	await page
		.getByRole('dialog', { name: 'Change the poster file name?' })
		.getByRole('button', { name: 'Save' })
		.click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/settings')).toEqual([{ poster_file_name: '{filename}' }]);

	// Saving something else leaves the name alone and asks nothing about it.
	await page.getByTestId('run-new-movies').click();
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	await expect(page.getByRole('dialog')).toHaveCount(0);
	expect(await receivedBodies('/api/settings')).toEqual([
		{ poster_file_name: '{filename}' },
		{ run_new_movies: true }
	]);
	await page.reload();
	await expect(page.getByTestId('poster-name-filename')).toBeChecked();
});
