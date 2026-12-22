import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { E2E_API_KEY } from '../playwright.config';
import { lastBackendRequest, resetBackend, signIn } from './helpers';

async function turnOn(page: Page) {
	await page.goto('/settings?tab=general');
	await page.getByTestId('developer-switch').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Turn on' }).click();
	await expect(page.getByText('Developer mode: On', { exact: true })).toBeVisible();
}

test('Developer mode: turning it on asks first and needs a session; then no page needs one', async ({
	page,
	browser
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=general');
	const card = page.getByTestId('developer-card');
	// Third on the tab, after the account and the key.
	await expect(page.locator('.st-card').nth(2)).toHaveAttribute('data-testid', 'developer-card');
	await expect(card.getByTestId('developer-key')).toHaveText('Required');
	await expect(card.getByTestId('developer-docs')).toHaveText('Not served');
	const toggle = card.getByTestId('developer-switch');
	await expect(toggle).toHaveAttribute('aria-checked', 'false');

	await toggle.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Turn on developer mode?');
	await expect(dialog).toContainText(
		'Anyone who can reach this address can use Marquee, including writing posters into the library.'
	);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(toggle).toHaveAttribute('aria-checked', 'false');
	expect(await lastBackendRequest('/api/settings')).not.toMatchObject({ method: 'PUT' });

	await turnOn(page);
	await expect(toggle).toHaveAttribute('aria-checked', 'true');
	expect(await lastBackendRequest('/api/settings')).toMatchObject({
		method: 'PUT',
		credential: 'session'
	});
	await expect(card.getByTestId('developer-key')).toHaveText('Not required');
	await expect(card.getByTestId('developer-docs')).toHaveText('/docs on the API port');
	// The card says it once here; the banner is for the other pages.
	await expect(card.getByTestId('developer-warning')).toHaveText(
		'Developer mode: authentication is off.'
	);
	await expect(page.getByTestId('developer-banner')).toHaveCount(0);
	await expect(page.getByTestId('api-key-hidden')).toHaveText('Hidden while developer mode is on.');
	await expect(page.getByTestId('api-key-show')).toHaveCount(0);
	await page.goto('/activity');
	await expect(page.getByTestId('developer-banner')).toContainText(
		'Developer mode: authentication is off.'
	);
	await expect(page.locator('[data-kind="developer_mode"]')).toContainText('Developer mode: On');

	// A browser that never signed in: every page opens, sign-in goes home, /api answers.
	const other = await browser.newContext();
	const stranger = await other.newPage();
	await stranger.goto('/activity');
	await expect(stranger).toHaveURL(/\/activity$/);
	await expect(stranger.getByTestId('developer-banner')).toBeVisible();
	await stranger.goto('/signin');
	await expect(stranger).toHaveURL(/\/$/);
	expect((await stranger.request.get('/api/movies')).status()).toBe(200);
	expect(await lastBackendRequest('/api/movies')).toMatchObject({ credential: 'none' });
	// The key stays behind a credential.
	expect((await stranger.request.get('/api/auth/api-key')).status()).toBe(401);

	// Turned off from that browser, which needs no session to do so; it then goes to sign-in.
	await stranger.goto('/settings?tab=general');
	await stranger.getByTestId('developer-switch').click();
	await expect(stranger).toHaveURL(/\/signin/);
	expect((await stranger.request.get('/api/movies')).status()).toBe(401);
	await other.close();

	// The signed-in browser stays in; the banner leaves with the next page load.
	await page.reload();
	await expect(page.getByTestId('developer-banner')).toHaveCount(0);
	await page.goto('/settings?tab=general');
	await expect(page.getByTestId('api-key-value')).toHaveValue(
		`••••••••••••${E2E_API_KEY.slice(-4)}`
	);
});
