import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

const HOOK = 'https://home.example/api/webhook/typed-token-9z9z';

async function openTab(page: import('@playwright/test').Page) {
	await signIn(page);
	await page.goto('/settings?tab=notifications');
	await expect(page.getByTestId('notify-webhook')).toBeVisible();
}

test('Notifications: set up the webhook, test, save only after a delivered test', async ({
	page
}) => {
	await resetBackend();
	await openTab(page);
	// One destination, with no note of the project's own on it.
	await expect(page.locator('[data-testid^="notify-"][data-testid$="-state"]')).toHaveCount(1);
	await expect(page.locator('main')).not.toContainText(/untested|deferred/i);
	await expect(page.getByTestId('notify-webhook-state')).toHaveText('Not set');
	await page.getByTestId('notify-webhook-edit').click();
	const field = page.getByTestId('notify-webhook-address');
	await expect(field).toHaveAttribute('type', 'password');
	await expect(page.getByTestId('notify-webhook-save')).toBeDisabled();

	await field.fill('ftp://home.example/api/webhook/x');
	await page.getByTestId('notify-webhook-test').click();
	await expect(page.getByTestId('notify-webhook-form-line')).toHaveText(
		'Address: must start with http:// or https://'
	);
	await expect(page.getByTestId('notify-webhook-save')).toBeDisabled();

	await field.fill('https://home.example/api/webhook/fail-here');
	await page.getByTestId('notify-webhook-test').click();
	await expect(page.getByTestId('notify-webhook-form-line')).toHaveText('Test: Refused (HTTP 404)');
	await expect(page.getByTestId('notify-webhook-save')).toBeDisabled();

	await field.fill(HOOK);
	await page.getByTestId('notify-webhook-test').click();
	await expect(page.getByTestId('notify-webhook-form-line')).toHaveText('Test: Delivered');
	await expect(page.getByTestId('notify-webhook-save')).toBeEnabled();
	// Changing the address after the test takes Save away again.
	await field.fill(`${HOOK}0`);
	await expect(page.getByTestId('notify-webhook-save')).toBeDisabled();
	await field.fill(HOOK);
	await page.getByTestId('notify-webhook-test').click();
	await page.getByTestId('notify-webhook-save').click();
	await expect(page.getByTestId('notify-webhook-state')).toHaveText('On');
	await expect(page.getByTestId('notify-webhook-address')).toHaveCount(0);
	// The address is never shown again: only its last characters, in the form.
	await expect(page.locator('body')).not.toContainText(HOOK);
	await page.getByTestId('notify-webhook-edit').click();
	await expect(page.getByTestId('notify-webhook-address')).toHaveValue('');
	await expect(page.getByTestId('notify-webhook-address')).toHaveAttribute(
		'placeholder',
		'Stored, ends in 9z9z'
	);
});

test('Notifications: send a test to the stored address, then remove it', async ({ page }) => {
	await resetBackend({ notifyWebhook: true });
	await openTab(page);
	await expect(page.getByTestId('notify-webhook-state')).toHaveText('On');
	await expect(page.getByTestId('notify-webhook-last')).toContainText('Delivered');
	await page.getByTestId('notify-webhook-send-test').click();
	await expect(page.getByTestId('notify-webhook-result')).toHaveText('Test: Delivered');
	expect(await receivedBodies('/api/notifications/targets/webhook/test')).toEqual([
		{ address: null }
	]);

	await page.getByTestId('notify-webhook-edit').click();
	// The removal stands at the left end of the foot, away from Save and Cancel.
	const remove = page.getByTestId('notify-webhook-remove');
	await expect(remove).toHaveClass(/danger/);
	const left = async (id: string) => (await page.getByTestId(id).boundingBox())!.x;
	const removeAt = (await remove.boundingBox())!.x;
	const title = (await page.getByRole('heading', { name: 'Webhook' }).boundingBox())!.x;
	expect(Math.abs(removeAt - title)).toBeLessThanOrEqual(1);
	expect(removeAt).toBeLessThan(await left('notify-webhook-form-line'));
	expect(removeAt).toBeLessThan(await left('notify-webhook-cancel'));
	await remove.click();
	await expect(page.getByText('Remove Webhook?')).toBeVisible();
	await page.getByRole('button', { name: 'Remove', exact: true }).last().click();
	await expect(page.getByTestId('notify-webhook-state')).toHaveText('Not set');
	await expect(page.getByTestId('notify-webhook-edit')).toHaveText('Set up');
});

test('Notifications: the switches save what changed, and the preview follows the event', async ({
	page
}) => {
	await resetBackend();
	await openTab(page);
	await expect(page.getByTestId('preview-event')).toHaveText('Lost connection');
	await expect(page.getByTestId('preview-title')).toHaveText('Radarr: Unreachable');
	await expect(page.getByTestId('event-failed_run')).toHaveAttribute('aria-checked', 'true');
	await expect(page.getByTestId('event-failed_run')).toHaveAccessibleName('Failed run');
	// An event under the pointer is filled, in another colour than the one previewed.
	const fill = (key: string) =>
		page
			.getByTestId(`event-${key}-preview`)
			.evaluate((button) => getComputedStyle(button.parentElement!, '::before').backgroundColor);
	await page.getByTestId('event-failed_run-preview').hover();
	expect(await fill('failed_run')).not.toBe(await fill('failed_backup'));
	expect(await fill('failed_run')).not.toBe(await fill('lost_connection'));
	await expect(page.getByTestId('event-ready_for_review')).toHaveAttribute('aria-checked', 'false');

	await page.getByTestId('event-ready_for_review').click();
	await expect(page.getByTestId('preview-title')).toHaveText('Ready for review: 5 movies');
	await expect(page.getByTestId('preview')).toHaveClass(/info/);
	await page.getByTestId('event-failed_backup-preview').click();
	await expect(page.getByTestId('preview-title')).toHaveText('Database backup failed');
	await expect(page.getByTestId('preview')).toHaveClass(/problem/);
	// Keyboard focus on an event switch updates the preview too (no click or hover needed).
	await page.getByTestId('event-worker_stopped').focus();
	await expect(page.getByTestId('preview-title')).toHaveText('Worker: Stopped');
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');

	await page.getByTestId('revert').click();
	await expect(page.getByTestId('event-ready_for_review')).toHaveAttribute('aria-checked', 'false');
	await page.getByTestId('event-ready_for_review').click();
	await page.getByTestId('event-failed_run').click();
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	expect(await receivedBodies('/api/notifications/events')).toEqual([
		{ failed_run: false, ready_for_review: true }
	]);
	await page.reload();
	await expect(page.getByTestId('event-failed_run')).toHaveAttribute('aria-checked', 'false');
});

test('Notifications: leaving with a typed address or a changed switch asks first', async ({
	page
}) => {
	await resetBackend();
	await openTab(page);
	await page.getByTestId('notify-webhook-edit').click();
	await page.getByTestId('notify-webhook-address').fill('http://receiver.local/hook');
	await page.getByRole('tab', { name: 'System' }).click();
	const dialog = page.getByRole('dialog', { name: 'Discard changes?' });
	await expect(dialog).toBeVisible();
	await dialog.getByRole('button', { name: 'Keep editing' }).click();
	await expect(page.getByTestId('notify-webhook-address')).toHaveValue(
		'http://receiver.local/hook'
	);
	await page.getByTestId('notify-webhook-cancel').click();
	await page.getByTestId('event-worker_stopped').click();
	await page.getByRole('tab', { name: 'System' }).click();
	await dialog.getByRole('button', { name: 'Discard' }).click();
	await expect(page).toHaveURL(/tab=system/);
});
