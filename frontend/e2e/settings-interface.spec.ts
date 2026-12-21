import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

/** The `<html>` tag of a page as this server sends it, before any script runs. */
async function sentTag(page: Page, path: string): Promise<string> {
	const response = await page.request.get(path, { maxRedirects: 0 });
	expect(response.status(), path).toBe(200);
	return (await response.text()).match(/<html[^>]*>/)?.[0] ?? '';
}

/** Record the theme on <html> the moment <body> first exists: what the first paint uses,
 *  before the app's own scripts (deferred modules) have run. */
async function recordFirstPaint(page: Page): Promise<void> {
	await page.addInitScript(() => {
		const seen = new MutationObserver(() => {
			if (!document.body) return;
			(window as unknown as { firstTheme: string }).firstTheme =
				document.documentElement.dataset.theme ?? '';
			seen.disconnect();
		});
		seen.observe(document, { childList: true, subtree: true });
	});
}

async function firstTheme(page: Page): Promise<string> {
	return page.evaluate(() => (window as unknown as { firstTheme: string }).firstTheme);
}

test('Interface: the theme and formats save with Save, and every page is sent with them', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	expect(await sentTag(page, '/settings')).toBe(
		'<html lang="en" data-theme="dark" data-theme-choice="dark" data-time-format="12" data-date-format="mdy">'
	);
	await page.goto('/settings');
	const card = page.getByTestId('interface-card');
	await expect(card.getByTestId('theme-dark')).toBeChecked();
	await expect(card.getByTestId('theme-line')).toHaveText('Light text on dark surfaces.');
	await expect(card.getByTestId('time-format-12')).toBeChecked();
	await expect(card.getByTestId('time-format-line')).toHaveText(/^Example: \d{1,2}:\d{2} [AP]M$/);
	await expect(card.getByTestId('date-format-mdy')).toBeChecked();
	await expect(card.getByTestId('date-format-ymd')).toHaveAccessibleName(/^\d{4}-\d{2}-\d{2}$/);
	await expect(card.getByTestId('date-format-dmy')).toHaveAccessibleName(
		/^\d{1,2} [A-Z][a-z]{2} \d{4}$/
	);

	// Nothing changes on the page until Save.
	await card.getByTestId('theme-light').check();
	await card.getByTestId('time-format-24').check();
	await card.getByTestId('date-format-ymd').check();
	await expect(card.getByTestId('theme-line')).toHaveText('Dark text on light surfaces.');
	await expect(card.getByTestId('time-format-line')).toHaveText(/^Example: \d{2}:\d{2}$/);
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
	await page.getByTestId('save').click();
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
	await expect(page.getByTestId('save')).toBeDisabled();
	expect((await receivedBodies('/api/settings')).at(-1)).toEqual({
		theme: 'light',
		time_format: '24',
		date_format: 'ymd'
	});

	// The next page is sent light, with its dates in the new formats.
	expect(await sentTag(page, '/settings?tab=automation')).toBe(
		'<html lang="en" data-theme="light" data-theme-choice="light" data-time-format="24" data-date-format="ymd">'
	);
	await recordFirstPaint(page);
	await page.goto('/settings?tab=automation');
	expect(await firstTheme(page)).toBe('light');
	await expect(page.getByTestId('schedule-library_sync-next')).toHaveText(
		/^Next: \d{4}-\d{2}-\d{2} \d{2}:\d{2}$/
	);

	// Sign-in has no session to ask with: it follows the theme cookie the app set.
	await page.getByRole('button', { name: 'Sign out' }).click();
	await expect(page).toHaveURL(/\/signin/);
	expect(await sentTag(page, '/signin')).toContain('data-theme="light"');
	await page.context().clearCookies();
	expect(await sentTag(page, '/signin')).toContain('data-theme="dark"');
});

test("Interface: Auto follows the system's colours from the first paint", async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	await page.getByTestId('interface-card').getByTestId('theme-auto').check();
	await expect(page.getByTestId('theme-line')).toHaveText(
		"Follows this device's light or dark setting."
	);
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save')).toBeDisabled();

	await recordFirstPaint(page);
	await page.emulateMedia({ colorScheme: 'light' });
	await page.goto('/activity');
	expect(await firstTheme(page)).toBe('light');
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
	// A change of the system's setting while the page is open follows at once.
	await page.emulateMedia({ colorScheme: 'dark' });
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

	await page.goto('/');
	expect(await firstTheme(page)).toBe('dark');
	await expect(page.getByTestId('theme-toggle')).toHaveAccessibleName('Use the light theme');
});

test("The top bar's theme button saves the theme, and the Interface card follows", async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	const card = page.getByTestId('interface-card');
	await expect(card.getByTestId('theme-dark')).toBeChecked();
	await page.getByTestId('theme-toggle').click();
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
	await expect(card.getByTestId('theme-light')).toBeChecked();
	await expect(page.getByTestId('save')).toBeDisabled();
	expect((await receivedBodies('/api/settings')).at(-1)).toEqual({ theme: 'light' });
	await expect(page.getByTestId('theme-toggle')).toHaveAccessibleName('Use the dark theme');
	expect(await sentTag(page, '/')).toContain('data-theme="light"');

	// A save the API refuses keeps the colours and says so.
	await failNext('/api/settings', 500, 'PUT');
	await page.getByTestId('theme-toggle').click();
	await expect(page.getByText(/^Theme not saved:/)).toBeVisible();
	await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
	await expect(card.getByTestId('theme-light')).toBeChecked();
});

test('Interface: the card works at 390 px without sideways scrolling', async ({ page }) => {
	await resetBackend();
	await page.setViewportSize({ width: 390, height: 844 });
	await signIn(page);
	await page.goto('/settings');
	const card = page.getByTestId('interface-card');
	await card.getByTestId('date-format-dmy').check();
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save')).toBeDisabled();
	const scroll = await page.evaluate(() => [
		document.documentElement.scrollWidth,
		document.documentElement.clientWidth
	]);
	expect(scroll[0]).toBeLessThanOrEqual(scroll[1]);
	expect(await sentTag(page, '/')).toContain('data-date-format="dmy"');
});
