import { fits, whole } from './checks';
import { expect, test } from './fixtures';
import { failNext, resetBackend, signIn } from './helpers';

// Every Taste screen and popup at 390 px: nothing is cut off without a way to reach it, the
// main action is in sight, and so is what went wrong.

test.use({ viewport: { width: 390, height: 844 } });

test('Taste at 390 px: the page and what goes wrong on it', async ({ page }) => {
	await resetBackend({ evaluations: 'stopped', residual: 'active' });
	await signIn(page);
	await page.goto('/taste');
	await expect(page.getByTestId('figure-top-pick')).toBeVisible();
	await fits(page, page.locator('main'));
	await expect(page.getByRole('button', { name: 'Rebuild profile' })).toBeInViewport({ ratio: 1 });
	await failNext('/api/taste/rebuild', 503);
	await page.getByRole('button', { name: 'Rebuild profile' }).click();
	await expect(page.getByTestId('rebuild-note')).toContainText('Not queued: ');
	await expect(page.getByTestId('rebuild-note')).toBeInViewport({ ratio: 1 });
	await failNext('/api/taste/evaluations', 503);
	await page.getByRole('button', { name: 'Run blind evaluation' }).click();
	const ask = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await whole(page, ask, ask.getByRole('button', { name: 'Run blind evaluation' }));
	await ask.getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(page.getByTestId('evaluation-note')).toContainText('Not queued: ');
	await expect(page.getByTestId('evaluation-note')).toBeInViewport({ ratio: 1 });
	await fits(page, page.locator('main'));
});

test('Taste at 390 px: before the first profile', async ({ page }) => {
	await resetBackend({ profile: 'none', map: 'none' });
	await signIn(page);
	await page.goto('/taste');
	await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
	await expect(page.getByTestId('first-profile-build')).toBeInViewport({ ratio: 1 });
	await fits(page, page.locator('main'));
	await page.goto('/movies/2');
	await page.getByRole('button', { name: /^Run/ }).first().click();
	const popup = page.getByTestId('no-profile-dialog');
	await whole(page, popup, popup.getByRole('button', { name: 'Open Taste' }));
});

test('Taste at 390 px: every popup', async ({ page }) => {
	await resetBackend({ evaluations: 'stopped', residual: 'active' });
	await signIn(page);
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await page.goto('/taste');

	for (const [opener, testid] of [
		[page.getByTestId('taste-status').getByRole('button', { name: 'Details' }), 'profile-dialog'],
		[page.getByTestId('card-reviews'), 'reviews-dialog'],
		[page.getByTestId('card-learning'), 'learning-dialog']
	] as const) {
		await opener.click();
		const popup = page.getByTestId(testid);
		await whole(page, popup, popup.getByRole('button', { name: 'Close' }));
		await page.keyboard.press('Escape');
	}

	await page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' }).click();
	const placement = page.getByTestId('evaluation-dialog');
	await expect(placement.getByTestId('not-charted')).toBeAttached();
	await whole(page, placement, placement.getByRole('link', { name: 'All 4 results' }));
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: /^All answers/ }).click();
	const answers = page.getByTestId('answers-dialog');
	await whole(page, answers, answers.getByRole('button', { name: 'Undo' }));
	// The button ends where the row does.
	const row = (await answers.getByTestId('answer').boundingBox())!;
	const undo = (await answers.getByRole('button', { name: 'Undo' }).boundingBox())!;
	expect(Math.abs(row.x + row.width - (undo.x + undo.width))).toBeLessThanOrEqual(1);
	await failNext('/api/feedback/1/revoke', 409);
	await answers.getByRole('button', { name: 'Undo' }).click();
	await expect(answers.getByText('Not undone: ')).toBeInViewport({ ratio: 1 });
	await fits(page, answers);
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: /^All training/ }).click();
	const posters = page.getByTestId('posters-dialog');
	await posters.getByTestId('exemplar').first().click();
	const remove = posters.getByTestId('stop-learning');
	await whole(page, posters, remove);
	await failNext('/api/taste/exemplars/1/remove', 409);
	await remove.click();
	const ask = page.getByRole('dialog', { name: 'Remove Heat from training posters?' });
	await whole(page, ask, ask.getByRole('button', { name: 'Remove from training' }));
	await ask.getByRole('button', { name: 'Remove from training' }).click();
	const failed = posters.getByText('Not removed: ');
	await expect(failed).toBeInViewport({ ratio: 1 });
	await fits(page, posters);
});

test('the taste map at 390 px: the toolbar, a poster, the details, and a failed build', async ({
	page
}) => {
	await resetBackend({ map: 'stale_idle' });
	await signIn(page);
	await page.goto('/taste/map');
	await expect(page.getByTestId('map-canvas')).toHaveAttribute('data-camera', /zoom/);
	await page.getByRole('button', { name: '3D' }).click();
	await fits(page, page.locator('main'));
	await page.getByTestId('find-poster').fill('Poster 001');
	await expect(page.getByTestId('find-match')).toHaveCount(8);
	await fits(page, page.getByTestId('map-toolbar'));
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('detail-title')).toBeVisible();
	await fits(page, page.locator('main'));
	await failNext('/api/taste/map', 503);
	await page.getByTestId('map-stale').getByRole('button', { name: 'Rebuild map' }).click();
	await expect(page.getByTestId('map-note')).toContainText('Not queued: ');
	await expect(page.getByTestId('map-note')).toBeInViewport({ ratio: 1 });
	await page.getByRole('button', { name: 'Details' }).click();
	const details = page.getByTestId('map-details-dialog');
	await whole(page, details, details.getByRole('button', { name: 'Rebuild map' }));
});

test('a blind evaluation at 390 px', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await signIn(page);
	await page.goto('/taste/evaluations/2');
	await expect(page.getByTestId('evaluation-result')).toHaveCount(4);
	await fits(page, page.locator('main'));
	await failNext('/api/taste/evaluations/2/results', 503, 'GET');
	await page.getByLabel('Outcome').selectOption('ranked');
	const failed = page.getByRole('alert').filter({ hasText: 'Failed to load: ' });
	await expect(failed).toBeInViewport({ ratio: 1 });
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('evaluation-result')).toHaveCount(2);
});

for (const [width, height] of [
	[390, 844],
	[1440, 900]
])
	test(`a removal that fails on the map says so in sight at ${width} px`, async ({ page }) => {
		await page.setViewportSize({ width, height });
		await resetBackend();
		await signIn(page);
		await page.goto('/taste/map');
		await page.getByTestId('find-poster').fill('Poster 0012');
		await page.keyboard.press('Enter');
		await expect(page.getByTestId('detail-title')).toHaveText('Poster 0012');
		const id = await page.getByTestId('map-canvas').getAttribute('data-selected');
		await failNext(`/api/taste/exemplars/${id}/remove`, 409);
		const panel = page.getByTestId('map-detail');
		const remove = panel.getByTestId('stop-learning');
		await remove.focus();
		await page.keyboard.press('Enter');
		await page
			.getByRole('dialog', { name: 'Remove Poster 0012 from training posters?' })
			.getByRole('button', { name: 'Remove from training' })
			.click();
		await expect(panel.getByText('Not removed: ')).toBeInViewport({ ratio: 1 });
		await expect(remove).toBeInViewport({ ratio: 1 });
		await expect(remove).toBeFocused();
	});
