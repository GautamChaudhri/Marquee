import { expect, test } from './fixtures';
import { failNext, receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

test('Automation: an edit enables Save, Save sends only what changed, Revert puts it back', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	const state = page.getByTestId('save-state');
	await expect(state).toHaveText('No changes');
	await expect(page.getByTestId('save')).toBeDisabled();
	await expect(page.getByTestId('revert')).toBeDisabled();
	await expect(page.getByTestId('policy-line')).toHaveText(
		'Posters written: Only after an answer in Review'
	);
	await expect(page.getByTestId('schedule-library_sync-next')).toContainText('Next: ');
	await expect(page.getByTestId('schedule-library_sync-interval')).toHaveValue('360');

	await page.getByText('Missing', { exact: true }).click();
	await page.getByTestId('schedule-retention-interval').selectOption({ label: 'Off' });
	await expect(state).toHaveText('Unsaved changes');
	await page.getByTestId('revert').click();
	await expect(state).toHaveText('No changes');
	await expect(page.getByTestId('policy-missing')).not.toBeChecked();

	await page.getByText('Missing', { exact: true }).click();
	await page.getByTestId('run-new-movies').click();
	await page.getByTestId('schedule-retention-interval').selectOption({ label: 'Off' });
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(state).toHaveText('No changes');
	await expect(page.getByTestId('schedule-retention-next')).toHaveText('Next: None');
	expect(await receivedBodies('/api/settings')).toEqual([
		{ deploy_policy: 'missing', run_new_movies: true, retention_interval_hours: 0 }
	]);
	// The saved values are what the page opens with next time.
	await page.reload();
	await expect(page.getByTestId('policy-missing')).toBeChecked();
	await expect(page.getByTestId('run-new-movies')).toHaveAttribute('aria-checked', 'true');
});

test('Automation: saving the policy "All" asks first', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	await page.getByText('All', { exact: true }).click();
	await expect(page.getByTestId('policy-line').locator('.bad')).toHaveText(
		'Posters written: Top pick after every run, replacing your posters'
	);
	await page.getByTestId('save').click();
	const dialog = page.getByRole('dialog', { name: 'Set deploy policy to All?' });
	await expect(dialog).toContainText('replacing your posters');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	expect(await receivedBodies('/api/settings')).toEqual([]);
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');

	await page.getByTestId('save').click();
	await page
		.getByRole('dialog', { name: 'Set deploy policy to All?' })
		.getByRole('button', { name: 'Save' })
		.click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/settings')).toEqual([{ deploy_policy: 'all' }]);
});

test('Automation: leaving the tab with edits not saved asks first', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	await page.getByTestId('schedule-db_backup-interval').selectOption({ label: 'Every 2 days' });
	await page.getByRole('tab', { name: 'Backups and storage' }).click();
	const dialog = page.getByRole('dialog', { name: 'Discard changes?' });
	await expect(dialog).toContainText('Unsaved changes will be lost.');
	await dialog.getByRole('button', { name: 'Keep editing' }).click();
	await expect(page).toHaveURL(/tab=automation/);
	await page.getByRole('tab', { name: 'Backups and storage' }).click();
	await page
		.getByRole('dialog', { name: 'Discard changes?' })
		.getByRole('button', { name: 'Discard' })
		.click();
	await expect(page).toHaveURL(/tab=backups/);
	expect(await receivedBodies('/api/settings')).toEqual([]);
});

test('Automation: "Run now" lives on Missing poster recovery and Retention, and follows each job to its end', async ({
	page
}) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.goto('/settings?tab=automation');
	// Library sync and Database backup already have dedicated triggers on Library/Connections and Backups.
	await expect(page.getByTestId('schedule-library_sync-run')).toHaveCount(0);
	await expect(page.getByTestId('schedule-db_backup-run')).toHaveCount(0);

	// Missing poster recovery runs directly without a destructive dialog and preserves its due time.
	const beforeRecovery = await page.getByTestId('schedule-poster_recovery-next').textContent();
	await expect(page.getByTestId('schedule-poster_recovery-interval')).toHaveValue('24');
	await page.getByTestId('schedule-poster_recovery-run').click();
	await expect(page.getByTestId('schedule-poster_recovery-run')).toBeDisabled();
	await expect(page.getByTestId('schedule-poster_recovery-last')).toHaveText('Last: Queued');
	await releaseJobs();
	await expect(page.getByText('Missing poster recovery: Succeeded')).toBeVisible({
		timeout: 10_000
	});
	await expect(page.getByTestId('schedule-poster_recovery-run')).toBeEnabled();
	await expect(page.getByTestId('schedule-poster_recovery-last')).toContainText('Succeeded');
	await expect(page.getByTestId('schedule-poster_recovery-next')).toHaveText(beforeRecovery ?? '');

	await resetBackend({ hold: true });
	await page.goto('/settings?tab=automation');
	const before = await page.getByTestId('schedule-retention-next').textContent();
	await page.getByTestId('schedule-retention-run').click();
	const dialog = page.getByRole('dialog', { name: 'Run retention now?' });
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(page.getByTestId('schedule-retention-last')).toHaveText('Last: None');
	await page.getByTestId('schedule-retention-run').click();
	await page
		.getByRole('dialog', { name: 'Run retention now?' })
		.getByRole('button', { name: 'Run now' })
		.click();
	await expect(page.getByTestId('schedule-retention-run')).toBeDisabled();
	await expect(page.getByTestId('schedule-retention-last')).toHaveText('Last: Queued');
	await releaseJobs();
	await expect(page.getByText('Retention: Succeeded')).toBeVisible({ timeout: 10_000 });
	await expect(page.getByTestId('schedule-retention-run')).toBeEnabled();
	await expect(page.getByTestId('schedule-retention-last')).toContainText('Succeeded');
	// "Run now" does not move the schedule.
	await expect(page.getByTestId('schedule-retention-next')).toHaveText(before ?? '');
});

test('a refused "Run now" says so under its own schedule, once', async ({ page }) => {
	const why = 'Not queued: The fake failed this request on purpose';
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=automation');
	await failNext('/api/schedules/retention/run', 409);
	await page.getByTestId('schedule-retention-run').click();
	const dialog = page.getByRole('dialog', { name: 'Run retention now?' });
	await dialog.getByRole('button', { name: 'Run now' }).click();
	await expect(page.getByTestId('schedule-retention-note')).toHaveText(why);
	await expect(dialog).toHaveCount(0);
	expect(await page.getByText(why).count()).toBe(1);
	await expect(page.getByTestId('schedule-retention-run')).toBeEnabled();
});

test('Backups and storage: dumps, the kept number, the retention preview, and Clear', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=backups');
	const dumps = page.getByTestId('dumps').locator('li');
	await expect(dumps).toHaveCount(5);
	await expect(dumps.first()).toContainText('marquee-20261124T120000Z-0010.dump');
	await page.getByTestId('dumps-show-all').click();
	await expect(dumps).toHaveCount(7);
	await expect(dumps.last()).toContainText('Manual');
	await expect(page.locator('main')).toContainText(
		'Command line only · Guide: README, Backups and restore'
	);
	await expect(page.locator('main')).toContainText('Manual backups: Never deleted');
	await expect(page.locator('main')).toContainText(
		'Poster backups, answers, training posters, deployments, blind evaluations'
	);
	await expect(page.locator('main').getByRole('button', { name: /restore/i })).toHaveCount(0);

	// An out-of-bounds number says so and keeps Save off; a good one sends only that key.
	for (const [field, wrong, right, bounds] of [
		['dumps-kept', '0', '7', '1 to 365'],
		['retention-days', '3651', '90', '1 to 3650']
	]) {
		await page.getByTestId(field).fill(wrong);
		await expect(page.getByTestId(`${field}-error`)).toHaveText(
			`Allowed: Whole numbers, ${bounds}`
		);
		await expect(page.getByTestId(field)).toHaveAttribute('aria-invalid', 'true');
		await expect(page.getByTestId('save')).toBeDisabled();
		await page.getByTestId(field).fill(right);
		await expect(page.getByTestId(`${field}-error`)).toHaveCount(0);
	}
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/settings')).toEqual([{ db_backup_keep: 7 }]);

	await page.getByTestId('retention-preview').click();
	await expect(page.getByTestId('preview-total')).toHaveText('Deletes: 216 items · Frees: 32.4 MB');
	await expect(page.getByTestId('preview')).toContainText('Finished jobs: 4, Thumbnails: 212');

	await expect(page.getByTestId('storage-poster-backups')).toBeVisible();
	await expect(page.getByTestId('storage-deployed-backups')).toBeVisible();
	await expect(page.getByTestId('storage-thumbnails')).toHaveText('5.7 MB');
	await expect(page.getByTestId('storage-other-caches')).toBeVisible();
	await page.getByTestId('clear-thumbnails').click();
	await expect(page.getByText('Cleared: 180 thumbnails, 5.7 MB')).toBeVisible();
	await expect(page.getByTestId('storage-thumbnails')).toHaveText('0 B');
});

test('Backups: "Back up now" runs the backup job and a refused preview says why', async ({
	page
}) => {
	await resetBackend({ retentionRefused: true });
	await signIn(page);
	await page.goto('/settings?tab=backups');
	await page.getByTestId('back-up-now').click();
	await expect(page.getByText('Database backup: Succeeded')).toBeVisible({ timeout: 10_000 });
	await page.getByTestId('retention-preview').click();
	await expect(page.getByTestId('preview-error')).toHaveText(
		/Failed to load preview: The data folder is inside a library folder, so retention does not run. Move one of them./
	);
});
