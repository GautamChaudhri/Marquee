import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

/** How far a block's right edge stops short of the page's content edge (the main area's
 *  right edge less its own padding). Boxes only, so the font a machine draws with does not
 *  change the answer. */
async function shortOfEdge(page: Page, block: Locator): Promise<number> {
	const edge = await page.locator('main').evaluate((main) => {
		const box = main.getBoundingClientRect();
		return box.right - parseFloat(getComputedStyle(main).paddingRight);
	});
	const box = await block.boundingBox();
	if (!box) throw new Error('block is not shown');
	return edge - (box.x + box.width);
}

test.describe('pages fill a wide window', () => {
	test.beforeEach(async ({ page }) => {
		await page.setViewportSize({ width: 1920, height: 1000 });
		await resetBackend();
		await signIn(page);
	});

	test('the Taste page reaches the right edge', async ({ page }) => {
		await page.goto('/taste');
		for (const id of ['posters-section', 'answers-section']) {
			const block = page.getByTestId(id);
			await expect(block).toBeVisible();
			expect(Math.abs(await shortOfEdge(page, block))).toBeLessThanOrEqual(1);
		}
	});

	test('the Connections cards sit side by side and reach the right edge', async ({ page }) => {
		await page.goto('/settings?tab=connections');
		const radarr = page.getByTestId('connection-radarr');
		const tmdb = page.getByTestId('connection-tmdb');
		await expect(radarr).toBeVisible();
		await expect(tmdb).toBeVisible();
		const left = await radarr.boundingBox();
		const right = await tmdb.boundingBox();
		if (!left || !right) throw new Error('a card is not shown');
		expect(Math.abs(left.y - right.y)).toBeLessThanOrEqual(1);
		expect(right.x).toBeGreaterThan(left.x + left.width);
		expect(Math.abs(await shortOfEdge(page, tmdb))).toBeLessThanOrEqual(1);
	});
});
