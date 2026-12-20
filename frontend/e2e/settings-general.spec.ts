import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

test('General: the log level, run diagnostics, and the GPU process limits save together', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	const logging = page.getByTestId('logging-card');
	await expect(logging.getByTestId('log-level-info')).toBeChecked();
	await expect(page.getByTestId('log-level-line')).toHaveText(
		'Writes what each job and request did.'
	);
	await expect(page.getByTestId('gpu-idle')).toHaveValue('300');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText(
		'Stops after 5 min without a GPU job, freeing its GPU memory.'
	);
	await expect(page.getByTestId('gpu-memory')).toHaveValue('4096');
	const state = page.getByTestId('save-state');
	await expect(state).toHaveText('No changes');

	await logging.getByText('Debug', { exact: true }).click();
	await expect(page.getByTestId('log-level-line')).toContainText('The log grows quickly.');
	await page.getByTestId('run-diagnostics').click();
	await page.getByTestId('gpu-idle').fill('0');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText(
		'Stops after each GPU job, within a few seconds.'
	);
	await page.getByTestId('gpu-memory').fill('0');
	await expect(page.getByTestId('gpu-memory-line')).toContainText('No limit');
	await expect(state).toHaveText('Unsaved changes');

	// A number out of bounds says so and keeps Save disabled.
	await page.getByTestId('gpu-idle').fill('90000');
	await expect(page.getByTestId('gpu-idle-line')).toHaveText('A whole number from 0 to 86400.');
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
