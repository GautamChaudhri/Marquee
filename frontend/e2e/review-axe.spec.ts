import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// Every Review screen and popup, checked by axe in both themes.

for (const theme of ['dark', 'light'] as const) {
	test(`Every Review screen passes the axe check in the ${theme} theme`, async ({ page }) => {
		test.setTimeout(60_000);
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await resetBackend();
		await signIn(page);

		await open(page, '/review', theme);
		await expect(page.getByTestId('review-row')).toHaveCount(4);
		await passes(page, 'the list');
		await page.getByRole('button', { name: 'Gallery' }).click();
		await expect(page.getByTestId('review-tile')).toHaveCount(4);
		await passes(page, 'the gallery');

		await open(page, '/review/12', theme);
		await page.getByRole('button', { name: 'Dislike design 2', exact: true }).click();
		await page.getByTestId('shortcuts-toggle').click();
		await expect(page.getByTestId('evidence')).toBeVisible();
		await passes(page, 'a run');
		await page.getByTestId('open-design').first().click();
		const popup = page.getByTestId('design-dialog');
		await expect(popup.getByTestId('evidence')).toBeVisible();
		await passes(page, 'a design');
		await popup.getByTestId('zoom').click();
		await expect(page.getByTestId('lightbox-image')).toBeVisible();
		await passes(page, 'a poster large');
		await page.keyboard.press('Escape');
		await page.keyboard.press('Escape');
		await page.getByRole('button', { name: 'Dislike all' }).click();
		await passes(page, 'a confirmation');
		await page.keyboard.press('Escape');

		await page.getByTestId('use-poster').click();
		await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
		await expect(page.getByTestId('run-events')).toBeVisible();
		await passes(page, 'an answer');
		await page.getByRole('tab', { name: /Rejected/ }).click();
		await page.getByTestId('rejected-section').nth(2).getByRole('button').first().click();
		await expect(page.getByTestId('evidence-tag')).toBeVisible();
		await passes(page, 'a rejected poster');

		await open(page, '/review/20', theme);
		await expect(page.getByTestId('read-only')).toBeVisible();
		await passes(page, 'a read-only run');
	});
}

async function open(page: Page, path: string, theme: string) {
	await page.goto(path);
	await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
}

async function passes(page: Page, what: string) {
	// A colour that is still changing is measured as neither the old nor the new one.
	await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
	const { violations } = await new AxeBuilder({ page }).analyze();
	expect(
		violations.map((v) => `${v.id}: ${v.nodes[0]!.html.slice(0, 120)}`),
		what
	).toEqual([]);
}
