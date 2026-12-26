import { open, passes } from './checks';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// Taste, its popups, the taste map, and a blind evaluation, checked by axe in both themes.

for (const theme of ['dark', 'light'] as const) {
	test(`Every Taste screen passes the axe check in the ${theme} theme`, async ({ page }) => {
		test.setTimeout(90_000);
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await resetBackend({ evaluations: 'finished', residual: 'active' });
		await signIn(page);
		// One answer undone, so its row is struck through, and one that stands.
		for (const id of [12, 13]) {
			await page.goto(`/review/${id}`);
			await page.getByTestId('use-poster').click();
			await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
			await expect(page.getByTestId('answer-result')).toBeVisible();
		}
		await open(page, '/taste', theme);
		await page.getByTestId('recent-feedback').getByRole('button', { name: 'Undo' }).first().click();
		await expect(page.getByTestId('undo-note')).toBeVisible();
		await expect(page.getByTestId('figure-top-pick')).toBeVisible();
		await passes(page, 'the page');
		for (const [name, opener, popup] of [
			['the profile', page.getByTestId('taste-status').getByRole('button'), 'profile-dialog'],
			[
				'the placement',
				page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' }),
				'evaluation-dialog'
			],
			['the reviews', page.getByTestId('card-reviews'), 'reviews-dialog'],
			['the correction', page.getByTestId('card-learning'), 'learning-dialog'],
			['the answers', page.getByRole('button', { name: /^All answers/ }), 'answers-dialog'],
			['the posters', page.getByRole('button', { name: /^All training/ }), 'posters-dialog']
		] as const) {
			await opener.click();
			await expect(page.getByTestId(popup)).toBeVisible();
			await expect(page.getByTestId(popup).getByText('Loading…')).toHaveCount(0);
			if (popup === 'posters-dialog') {
				await page.getByTestId(popup).getByTestId('exemplar').first().click();
				await page.getByTestId('poster-detail').getByText('Details').click();
			}
			await passes(page, name);
			await page.keyboard.press('Escape');
			await expect(page.getByTestId(popup)).toHaveCount(0);
		}

		await open(page, '/taste/map', theme);
		await expect(page.getByTestId('map-canvas')).toHaveAttribute('data-camera', /zoom/);
		await page.getByRole('button', { name: '3D' }).click();
		await page.getByTestId('map-legend').getByRole('button').first().click();
		await page.getByTestId('find-poster').fill('Poster 001');
		await passes(page, 'the map, with its matches open');
		await page.keyboard.press('Enter');
		await expect(page.getByTestId('detail-title')).toBeVisible();
		await passes(page, 'a poster on the map');
		await page.getByRole('button', { name: 'Details' }).click();
		await passes(page, 'the map’s details');
		await page.getByRole('button', { name: 'Rebuild map' }).click();
		await passes(page, 'a confirmation');

		await open(page, '/taste/evaluations/2', theme);
		await expect(page.getByTestId('evaluation-result')).toHaveCount(4);
		await passes(page, 'an evaluation');

		await resetBackend({ profile: 'none', map: 'none' });
		await open(page, '/taste', theme);
		await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
		await expect(page.getByTestId('first-profile-build')).toBeVisible();
		await passes(page, 'no profile');
		await resetBackend({ profile: 'lost', map: 'none' });
		await open(page, '/taste', theme);
		await expect(page.getByTestId('build-profile-start')).toBeVisible();
		await passes(page, 'a lost profile');
	});
}
