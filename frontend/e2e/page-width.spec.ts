import type { Locator, Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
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

	test('the blind evaluation summary fills the row, each count beside its label', async ({
		page
	}) => {
		await resetBackend({ evaluations: 'finished' });
		await page.goto('/taste/evaluations/2');
		const bar = page.getByTestId('outcome-bar');
		const legend = page.getByTestId('outcome-legend');
		await expect(bar).toBeVisible();
		await expect(legend).toBeVisible();
		// The card reaches the page's edge, and the bar and its legend reach the card's.
		const card = page.getByTestId('evaluation-summary');
		expect(Math.abs(await shortOfEdge(page, card))).toBeLessThanOrEqual(1);
		const inset = await card.evaluate((el) => {
			const style = getComputedStyle(el);
			return parseFloat(style.paddingRight) + parseFloat(style.borderRightWidth);
		});
		expect(inset).toBeLessThanOrEqual(24);
		for (const block of [bar, legend])
			expect(Math.abs((await shortOfEdge(page, block)) - inset)).toBeLessThanOrEqual(1);
		const units = await legend.locator('.row').evaluateAll((rows) =>
			rows.map((row) => {
				const [label, count, share] = [...row.children].map((c) => c.getBoundingClientRect());
				return {
					top: row.getBoundingClientRect().top,
					gap: count.left - label.right,
					after: share.left - count.right
				};
			})
		);
		expect(units.length).toBeGreaterThan(1);
		// One row of units on a wide window, and no count drifts away from its label.
		expect(new Set(units.map((unit) => Math.round(unit.top))).size).toBe(1);
		for (const unit of units) {
			expect(unit.gap).toBeLessThanOrEqual(24);
			expect(unit.after).toBeLessThanOrEqual(24);
		}
	});

	test('the Settings forms keep one width at the left, every card as wide as the next', async ({
		page
	}) => {
		await page.goto('/settings?tab=connections');
		const cards = ['connection-radarr', 'sources', 'library-folders'];
		const boxes = [];
		for (const id of cards) {
			await expect(page.getByTestId(id)).toBeVisible();
			boxes.push((await page.getByTestId(id).boundingBox())!);
		}
		const tabs = (await page.getByRole('tablist').boundingBox())!;
		for (const box of boxes) {
			expect(box.width).toBe(1100);
			expect(Math.abs(box.x - tabs.x)).toBeLessThanOrEqual(1);
		}
		// One column, in the order of the groups.
		expect(boxes[1]!.y).toBeGreaterThan(boxes[0]!.y + boxes[0]!.height);
		expect(boxes[2]!.y).toBeGreaterThan(boxes[1]!.y + boxes[1]!.height);
	});

	test('the sources line up in columns, whatever each one offers', async ({ page }) => {
		// With a key stored fanart.tv has its switch, as Mediux does.
		await fetch(`${FAKE_URL}/api/connections`, {
			method: 'POST',
			headers: { 'content-type': 'application/json', 'x-api-key': E2E_API_KEY },
			body: JSON.stringify({ kind: 'fanart', name: 'fanart.tv', api_key: 'project-key-0a1b' })
		});
		await page.goto('/settings?tab=connections');
		const left = async (kind: string, id: string) =>
			(await page.getByTestId(`connection-${kind}`).getByTestId(id).boundingBox())!;
		await expect(page.getByTestId('mediux-check')).toBeVisible();
		const status = await Promise.all(
			['tmdb', 'fanart', 'mediux'].map((kind) => left(kind, `${kind}-status`))
		);
		expect(new Set(status.map((box) => Math.round(box.x))).size).toBe(1);
		const fanart = await left('fanart', 'fanart-switch');
		const mediux = await left('mediux', 'mediux-switch');
		expect(Math.round(fanart.x)).toBe(Math.round(mediux.x));
		// Their actions are the small size, and end at one edge.
		const edit = await left('tmdb', 'tmdb-edit');
		const check = await left('mediux', 'mediux-check');
		expect(edit.height).toBe(28);
		expect(Math.round(edit.x + edit.width)).toBe(Math.round(check.x + check.width));
	});
});
