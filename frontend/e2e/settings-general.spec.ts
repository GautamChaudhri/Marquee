import { expect, test } from './fixtures';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { lastBackendRequest, receivedBodies, resetBackend, signIn } from './helpers';

test('General: the log level, run diagnostics, and the GPU process limits save together', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	const logging = page.getByTestId('logging-card');
	await expect(logging.getByTestId('log-level-info')).toBeChecked();
	await expect(page.getByTestId('log-level-line')).toHaveText(
		'Logged: Failures, warnings, jobs, and requests'
	);
	await expect(page.getByTestId('gpu-idle')).toHaveValue('300');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText(
		'Stops: After 5 min idle, freeing GPU memory'
	);
	await expect(page.getByTestId('gpu-memory')).toHaveValue('4096');
	const state = page.getByTestId('save-state');
	await expect(state).toHaveText('No changes');

	await logging.getByText('Debug', { exact: true }).click();
	await expect(page.getByTestId('log-level-line')).toContainText('Log growth: Fast');
	await page.getByTestId('run-diagnostics').click();
	await page.getByTestId('gpu-idle').fill('0');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText(
		'Stops: A few seconds after each GPU job'
	);
	await page.getByTestId('gpu-memory').fill('0');
	await expect(page.getByTestId('gpu-memory-line')).toContainText('No limit');
	await expect(state).toHaveText('Unsaved changes');

	// A number out of bounds says so and keeps Save disabled.
	await page.getByTestId('gpu-idle').fill('90000');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText('Allowed: Whole numbers, 0 to 86400');
	await expect(page.getByTestId('save')).toBeDisabled();
	await page.getByTestId('gpu-idle').fill('0');

	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(state).toHaveText('No changes');
	expect(await receivedBodies('/api/settings')).toEqual([
		{ log_level: 'debug', run_diagnostics: true, gpu_idle_seconds: 0, gpu_child_max_rss_mb: 0 }
	]);
	await page.reload();
	await expect(page.getByTestId('log-level-debug')).toBeChecked();
	await expect(page.getByTestId('run-diagnostics')).toHaveAttribute('aria-checked', 'true');
	await expect(page.getByTestId('gpu-memory')).toHaveValue('0');
});

test('General: Revert puts back what is stored', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=general');
	await page.getByTestId('gpu-memory').fill('2048');
	await page.getByTestId('revert').click();
	await expect(page.getByTestId('gpu-memory')).toHaveValue('4096');
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/settings')).toEqual([]);
});

test('General: the API key card masks the key, shows and copies it on request', async ({
	page,
	context
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	const card = page.getByTestId('api-key-card');
	// Second on the tab, after the account.
	const cards = page.getByTestId('settings-general').locator('> [data-testid]');
	await expect(cards.first()).toHaveAttribute('data-testid', 'account-card');
	await expect(cards.nth(1)).toHaveAttribute('data-testid', 'api-key-card');
	const field = card.getByTestId('api-key-value');
	await expect(field).toHaveValue(`••••••••••••${E2E_API_KEY.slice(-4)}`);
	// Nothing on the page holds the key until it is asked for.
	expect(await page.content()).not.toContain(E2E_API_KEY);
	expect(await lastBackendRequest('/api/auth/api-key')).toEqual({});

	await card.getByTestId('api-key-show').click();
	await expect(field).toHaveValue(E2E_API_KEY);
	await expect(card.getByTestId('api-key-show')).toHaveText('Hide');
	await card.getByTestId('api-key-show').click();
	await expect(field).toHaveValue(`••••••••••••${E2E_API_KEY.slice(-4)}`);

	// Copy does not reveal it. (The fallback for plain http, where the clipboard API does not
	// exist, has its own tests in apiKey.test.ts: 127.0.0.1 counts as a secure context.)
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await card.getByTestId('api-key-copy').click();
	await expect(page.getByText('API key: Copied')).toBeVisible();
	await expect(field).toHaveValue(`••••••••••••${E2E_API_KEY.slice(-4)}`);
	const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
	expect(stored).not.toContain(E2E_API_KEY);
});

test('General: regenerating asks first, shows the new key, and keeps this browser in', async ({
	page,
	browser
}) => {
	await resetBackend();
	// Another browser, signed in before.
	const other = await browser.newContext();
	const otherPage = await other.newPage();
	await signIn(otherPage);

	await signIn(page);
	await page.goto('/settings');
	const card = page.getByTestId('api-key-card');
	await card.getByTestId('api-key-regenerate').click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Regenerate the API key?');
	await expect(dialog).toContainText(
		'Scripts using the old key stop working, and other browsers are signed out.'
	);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toBeHidden();
	expect(await lastBackendRequest('/api/auth/api-key/regenerate')).toEqual({});

	await card.getByTestId('api-key-regenerate').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Regenerate' }).click();
	await expect(page.getByText('API key: Regenerated')).toBeVisible();
	const field = card.getByTestId('api-key-value');
	await expect(field).toHaveValue(/^regenerated-/);
	const newKey = await field.inputValue();
	expect(newKey).not.toBe(E2E_API_KEY);

	// This browser stays signed in; the other one is out, and so is the old key.
	await page.reload();
	await expect(page.getByTestId('api-key-card')).toBeVisible();
	await expect(page.getByTestId('api-key-value')).toHaveValue(`••••••••••••${newKey.slice(-4)}`);
	expect((await otherPage.request.get('/api/movies')).status()).toBe(401);
	const oldKey = await fetch(`${FAKE_URL}/api/movies`, { headers: { 'x-api-key': E2E_API_KEY } });
	expect(oldKey.status).toBe(401);
	await other.close();
});

/** A wrapper class once shared its name with the class of a field, and restyled the fields. */
test('A field on the Settings page has the size and the color of a field', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=general');
	await page.getByTestId('account-rename').click();
	await page.getByTestId('proxy-enabled').click();
	const text = await page.evaluate(() => {
		const probe = document.createElement('i');
		probe.style.color = 'var(--text)';
		document.body.append(probe);
		const color = getComputedStyle(probe).color;
		probe.remove();
		return color;
	});
	for (const id of ['account-username-input', 'proxy-host']) {
		await expect(page.getByTestId(id), id).toHaveCSS('font-size', '13px');
		await expect(page.getByTestId(id), id).toHaveCSS('color', text);
		await expect(page.getByTestId(id), id).toHaveCSS('height', '32px');
	}
});
