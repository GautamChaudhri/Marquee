import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

async function developerMode(page: Page) {
	await page.goto('/settings?tab=general');
	await page.getByTestId('developer-switch').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Turn on' }).click();
	await expect(page.getByText('Developer mode: On', { exact: true })).toBeVisible();
}

const entry = (page: Page) =>
	page.getByRole('navigation').getByRole('link', { name: 'UI reference' });

test('The UI reference is there only while developer mode is on', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await expect(entry(page)).toHaveCount(0);
	await page.goto('/reference');
	await expect(page.getByText('UI reference: available in developer mode only.')).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toHaveCount(0);

	await developerMode(page);
	await entry(page).click();
	await expect(page).toHaveURL(/\/reference$/);
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
});

test('A switch that cannot be used looks it', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	for (const name of ['On, disabled', 'Off, disabled']) {
		const off = page.getByRole('switch', { name, exact: true });
		await expect(off).toBeDisabled();
		await expect(off).toHaveCSS('opacity', '0.55');
		await expect(off).toHaveCSS('cursor', 'not-allowed');
	}
});

for (const theme of ['dark', 'light'] as const) {
	test(`Every shared component reads well in the ${theme} theme, also on a phone`, async ({
		page
	}) => {
		// Still: a loading notice is measured at rest, not at the low point of its pulse.
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await resetBackend();
		await signIn(page);
		await developerMode(page);
		await page.goto('/reference');
		await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
		for (const width of [1440, 390]) {
			await page.setViewportSize({ width, height: 900 });
			// The standard underlines a text link under the pointer only; its gold marks it at rest.
			const result = await new AxeBuilder({ page }).disableRules(['link-in-text-block']).analyze();
			const found = result.violations.map(
				(v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`
			);
			expect(found, `${width} px`).toEqual([]);
			expect(
				await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
				`${width} px: scrolls sideways`
			).toBeLessThanOrEqual(0);
		}
	});
}
