import { fits, whole } from './checks';
import { expect, test } from './fixtures';
import { failNext, resetBackend, signIn } from './helpers';

// Every Review screen and popup at 390 px: nothing is cut off without a way to reach it, the
// main action is in sight, and so is what went wrong.

test.use({ viewport: { width: 390, height: 844 } });

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

test('Review at 390 px: the list, the gallery, and Rerun all', async ({ page }) => {
	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await fits(page, page.locator('main'));
	const film = page.getByTestId('review-row').filter({ hasText: 'Film 05' });
	await film.getByRole('link', { name: 'Review', exact: true }).scrollIntoViewIfNeeded();
	await expect(film.getByRole('link', { name: 'Review', exact: true })).toBeInViewport({
		ratio: 1
	});

	await page.getByRole('button', { name: 'Gallery' }).click();
	await expect(page.getByTestId('review-tile')).toHaveCount(4);
	await fits(page, page.locator('main'));

	await page.getByTestId('rerun-all').click();
	const dialog = page.getByRole('dialog', { name: 'Rerun all 4 movies?' });
	await whole(page, dialog, dialog.getByRole('button', { name: 'Rerun all' }));
	await failNext('/api/runs/batch', 409);
	await dialog.getByRole('button', { name: 'Rerun all' }).click();
	await expect(dialog.getByText(/^Not queued:/)).toBeInViewport({ ratio: 1 });
});

test('Review at 390 px: the run page opens on the poster and its button', async ({ page }) => {
	await page.goto('/review/12');
	const use = page.getByTestId('use-poster');
	await expect(use).toBeInViewport({ ratio: 1 });
	await expect(page.getByRole('button', { name: 'Dislike all' })).toBeInViewport({ ratio: 1 });
	await page.getByTestId('shortcuts-toggle').click();
	await expect(page.getByTestId('review-card')).toHaveCount(6);
	await fits(page, page.locator('main'));
	await page.getByRole('button', { name: 'Dislike design 2', exact: true }).click();
	await fits(page, page.locator('main'));
	await page.getByRole('tab', { name: /Rejected/ }).click();
	await expect(page.getByTestId('rejected-sections')).toBeVisible();
	await fits(page, page.locator('main'));
	for (const run of [10, 16, 17, 20, 999]) {
		await page.goto(`/review/${run}`);
		await expect(page.getByText(/^(Read-only: .+|Run not found)$/)).toBeInViewport({ ratio: 1 });
		await fits(page, page.locator('main'));
	}
});

test('Review at 390 px: the popups are whole, and what failed is in sight', async ({ page }) => {
	await page.goto('/review/12');
	await page.getByTestId('open-design').first().click();
	const popup = page.getByTestId('design-dialog');
	await whole(page, popup, popup.getByTestId('use-this-one'));
	// Every variant and every line can be scrolled to.
	await popup.getByRole('button', { name: 'Select variant 2' }).click();
	await expect(popup.getByTestId('design-selection')).toHaveText('Selected variant: 2 of 2');
	await popup.getByTestId('evidence-regions').scrollIntoViewIfNeeded();
	await expect(popup.getByTestId('evidence-regions')).toBeInViewport();
	await expect(popup.getByTestId('use-this-one')).toBeInViewport({ ratio: 1 });

	// Used from the popup, whatever the page behind is scrolled to: the failure is in sight.
	await failNext('/api/runs/12/feedback', 502);
	await popup.getByTestId('use-this-one').click();
	const dialog = page.getByRole('dialog', { name: 'Replace your poster?' });
	await whole(page, dialog, dialog.getByRole('button', { name: 'Use this poster' }));
	await dialog.getByRole('button', { name: 'Use this poster' }).click();
	const failed = page.getByRole('alert').filter({ hasText: 'Not recorded:' });
	await expect(failed).toBeInViewport({ ratio: 1 });
	await failed.getByRole('button', { name: 'Try again' }).click();
	const result = page.getByTestId('answer-result');
	await expect(result.getByRole('button', { name: 'Next run' })).toBeInViewport({ ratio: 1 });
	await expect(failed).toHaveCount(0);
	await fits(page, page.locator('main'));

	await page.getByRole('button', { name: 'Dislike all' }).click();
	const reject = page.getByRole('dialog', { name: 'Dislike all designs?' });
	await whole(page, reject, reject.getByRole('button', { name: 'Dislike all' }));
	await page.keyboard.press('Escape');
	await page.getByTestId('preview-zoom').click();
	await expect(page.getByTestId('lightbox-close')).toBeInViewport({ ratio: 1 });
	await expect(page.getByTestId('lightbox-caption')).toBeInViewport({ ratio: 1 });
});

test('Review at 390 px: a long creator name is shown whole', async ({ page }) => {
	const creator = 'A creator with a name far too long for one line of a narrow telephone';
	await page.route('**/api/runs/12', async (route) => {
		const response = await route.fetch();
		const json = await response.json();
		for (const c of json.candidates) Object.assign(c, { provider: 'mediux', creator });
		await route.fulfill({ response, json });
	});
	await page.goto('/review/12');
	const line = page.getByTestId('preview-source');
	await expect(line).toHaveText(`Source: Mediux · Creator: ${creator}`);
	await fits(page, page.locator('main'));
	await page.getByTestId('open-design').first().click();
	await fits(page, page.getByTestId('design-dialog'));
	await page.keyboard.press('Escape');
	await page.goto('/review/12?tab=rejected');
	await page.getByTestId('rejected-section').first().getByRole('button').first().click();
	await expect(line).toContainText(creator);
	await fits(page, page.locator('main'));
});
