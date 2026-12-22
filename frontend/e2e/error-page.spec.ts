import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

/** What the page must have however it is reached: one main heading that is the message, the
 *  way back, one `main`, and nothing the axe check objects to. */
async function checkErrorPage(page: Page, heading: string): Promise<void> {
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading);
	await expect(page.getByRole('link', { name: 'Back to Library' })).toHaveAttribute('href', '/');
	await expect(page.getByRole('main')).toHaveCount(1);
	// Measured once the sign's chase has ended.
	await page.waitForFunction(() =>
		document.getAnimations().every((a) => a.playState !== 'running')
	);
	const { violations } = await new AxeBuilder({ page }).analyze();
	expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' '))}`)).toEqual([]);
}

/** The card and the sign over it stand in the middle of the window. */
async function checkCentred(page: Page): Promise<void> {
	const sign = (await page.getByTestId('marquee-sign').boundingBox())!;
	const main = (await page.getByRole('main').boundingBox())!;
	expect(main.width).toBeGreaterThan(sign.width * 2);
	expect(Math.abs(sign.x + sign.width / 2 - (main.x + main.width / 2))).toBeLessThanOrEqual(1);
	expect(sign.y).toBeGreaterThan(100);
}

/** Answer the page's form posts with a failure of the server's own. */
const failForms = (page: Page, path: string) =>
	page.route(
		(url) => url.pathname === path,
		(route) =>
			route.request().method() === 'POST'
				? route.fulfill({
						status: 500,
						contentType: 'application/json',
						body: JSON.stringify({
							type: 'error',
							error: { status: 500, message: 'Internal Error' }
						})
					})
				: route.fallback()
	);

// The setup failure leaves a backend with no account, where the next file could not sign in.
test.afterEach(() => resetBackend());

for (const theme of ['dark', 'light'] as const) {
	const setTheme = async (page: Page) => {
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
	};

	test(`An unknown address says so, with a way back, in the ${theme} theme`, async ({ page }) => {
		await resetBackend();
		await signIn(page);
		await page.goto('/no-such-page');
		await setTheme(page);
		await checkErrorPage(page, 'Page not found');
		await checkCentred(page);
		await page.getByRole('link', { name: 'Back to Library' }).click();
		await expect(page).toHaveURL(/\/$/);
		await expect(page.getByRole('navigation')).toBeVisible();
	});

	test(`A page that fails inside the app keeps the navigation, in the ${theme} theme`, async ({
		page
	}) => {
		await resetBackend();
		await signIn(page);
		await expect(page.getByRole('navigation')).toBeVisible();
		// The next page's own files do not arrive.
		await page.route('**/_app/immutable/**', (route) => route.abort());
		await page.getByRole('navigation').getByRole('link', { name: 'Activity' }).click();
		await setTheme(page);
		await checkErrorPage(page, 'Error 500');
		await expect(page.getByRole('navigation')).toBeVisible();
		await expect(page.getByTestId('marquee-sign')).toHaveCount(0);
	});

	test(`Sign-in and setup stand alone when they fail, in the ${theme} theme`, async ({ page }) => {
		await resetBackend();
		await page.goto('/signin');
		await failForms(page, '/signin');
		await page.getByLabel('Username').fill('owner');
		await page.getByLabel('Password').fill('any password');
		await page.getByRole('button', { name: 'Sign in' }).click();
		await setTheme(page);
		await checkErrorPage(page, 'Error 500');
		await checkCentred(page);

		await resetBackend({ setup: 'fresh' });
		await page.goto('/setup?step=account');
		await failForms(page, '/setup');
		await page.getByLabel('Username').fill('owner');
		await page.getByLabel('Password', { exact: true }).fill('a long password');
		await page.getByLabel('Confirm password').fill('a long password');
		await page.getByRole('button', { name: 'Create account' }).click();
		await setTheme(page);
		await checkErrorPage(page, 'Error 500');
		await checkCentred(page);
	});
}
