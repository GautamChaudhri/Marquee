import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

const DISCORD = 'https://discord.com/api/webhooks/42/typed-token-9z9z';

async function openTab(page: import('@playwright/test').Page) {
	await signIn(page);
	await page.goto('/settings?tab=notifications');
	await expect(page.getByTestId('notify-discord')).toBeVisible();
}

test('Notifications: set up Discord, test, save only after a delivered test', async ({ page }) => {
	await resetBackend();
	await openTab(page);
	await expect(page.getByTestId('notify-discord-state')).toHaveText('Not set');
	await page.getByTestId('notify-discord-edit').click();
	const field = page.getByTestId('notify-discord-address');
	await expect(field).toHaveAttribute('type', 'password');
	await expect(page.getByTestId('notify-discord-save')).toBeDisabled();

	await field.fill('http://discord.com/api/webhooks/42/x');
	await page.getByTestId('notify-discord-test').click();
	await expect(page.getByTestId('notify-discord-form-line')).toHaveText(
		'Address: must start with https://.'
	);
	await expect(page.getByTestId('notify-discord-save')).toBeDisabled();

	await field.fill('https://discord.com/api/webhooks/42/fail-here');
	await page.getByTestId('notify-discord-test').click();
	await expect(page.getByTestId('notify-discord-form-line')).toHaveText('Test: Refused: HTTP 404');
	await expect(page.getByTestId('notify-discord-save')).toBeDisabled();

	await field.fill(DISCORD);
	await page.getByTestId('notify-discord-test').click();
	await expect(page.getByTestId('notify-discord-form-line')).toHaveText('Test: Delivered');
	await expect(page.getByTestId('notify-discord-save')).toBeEnabled();
	// Changing the address after the test takes Save away again.
	await field.fill(`${DISCORD}0`);
	await expect(page.getByTestId('notify-discord-save')).toBeDisabled();
	await field.fill(DISCORD);
	await page.getByTestId('notify-discord-test').click();
	await page.getByTestId('notify-discord-save').click();
	await expect(page.getByTestId('notify-discord-state')).toHaveText('On');
	await expect(page.getByTestId('notify-discord-address')).toHaveCount(0);
	// The address is never shown again: only its last characters, in the form.
	await expect(page.locator('body')).not.toContainText(DISCORD);
	await page.getByTestId('notify-discord-edit').click();
	await expect(page.getByTestId('notify-discord-address')).toHaveValue('');
	await expect(page.getByTestId('notify-discord-address')).toHaveAttribute(
		'placeholder',
		'Unchanged, ends in 9z9z'
	);
});

test('Notifications: send a test to the stored address, then remove it', async ({ page }) => {
	await resetBackend({ notifyDiscord: true });
	await openTab(page);
	await expect(page.getByTestId('notify-discord-state')).toHaveText('On');
	await expect(page.getByTestId('notify-discord-last')).toContainText('Delivered');
	await page.getByTestId('notify-discord-send-test').click();
	await expect(page.getByTestId('notify-discord-result')).toHaveText('Test: Delivered');
	expect(await receivedBodies('/api/notifications/targets/discord/test')).toEqual([
		{ address: null }
	]);

	await page.getByTestId('notify-discord-edit').click();
	await page.getByTestId('notify-discord-remove').click();
	await expect(page.getByText('Remove Discord?')).toBeVisible();
	await page.getByRole('button', { name: 'Remove', exact: true }).last().click();
	await expect(page.getByTestId('notify-discord-state')).toHaveText('Not set');
	await expect(page.getByTestId('notify-discord-edit')).toHaveText('Set up');
});

test('Notifications: the switches save what changed, and the preview follows the event', async ({
	page
}) => {
	await resetBackend();
	await openTab(page);
	await expect(page.getByTestId('preview-event')).toHaveText('Lost connection');
	await expect(page.getByTestId('preview-title')).toHaveText('Radarr: Unreachable');
	await expect(page.getByTestId('event-failed_run')).toHaveAttribute('aria-checked', 'true');
	await expect(page.getByTestId('event-ready_for_review')).toHaveAttribute('aria-checked', 'false');

	await page.getByTestId('event-ready_for_review').click();
	await expect(page.getByTestId('preview-title')).toHaveText('Ready for review: 5 movies');
	await expect(page.getByTestId('preview')).toHaveClass(/info/);
	await page.getByTestId('event-failed_backup-preview').click();
	await expect(page.getByTestId('preview-title')).toHaveText('Database backup failed');
	await expect(page.getByTestId('preview')).toHaveClass(/problem/);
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
