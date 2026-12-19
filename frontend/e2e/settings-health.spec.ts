import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

test('Health: opening starts nothing; a check runs, ends, and lists problems first', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=system');
	await expect(page.getByTestId('health-none')).toBeVisible();
	await expect(page.getByTestId('health-when')).toHaveText('Last check: None');

	await page.getByTestId('health-run').click();
	await expect(page.getByTestId('health-when')).toHaveText(/^Last check: /, { timeout: 10_000 });
	await expect(page.getByTestId('health-count')).toHaveText('Passed: 19 of 20');
	const rows = page.getByTestId('health-row');
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('CUDA kernel cache');
	await expect(rows.first()).toContainText('Warning');
	await page.getByTestId('health-all').click();
	await expect(rows).toHaveCount(20);
	await expect(page.getByTestId('health-all')).toHaveText('Show problems only');
	// The result is kept: it shows on opening again, with nothing started.
	await page.reload();
	await expect(page.getByTestId('health-count')).toHaveText('Passed: 19 of 20');
});

test('Health: without a worker the GPU rows are not checked and the live fact shows once', async ({
	page
}) => {
	await resetBackend({ problems: true });
	await signIn(page);
	await page.goto('/settings?tab=system');
	await page.getByTestId('health-run').click();
	await expect(page.getByTestId('health-when')).toHaveText(/^Last check: /, { timeout: 10_000 });
	const notChecked = page.getByTestId('health-row').filter({ hasText: 'Not checked' });
	await expect(notChecked).toHaveCount(4);
	await expect(notChecked.first()).toContainText('Worker stopped');
	// It is finished, not stuck "Checking", and can be run again.
	await expect(page.getByTestId('health-when')).not.toHaveText(/Checking|None/);
	await expect(page.getByTestId('health-run')).toBeEnabled();
	// "Worker stopped" is in Needs attention; the check does not repeat it.
	await expect(page.getByTestId('problems')).toContainText(
		'Worker stopped; queued jobs will not run.'
	);
	await expect(
		page.getByTestId('health-row').filter({ has: page.getByText('Worker', { exact: true }) })
	).toHaveCount(0);
	await expect(page.getByTestId('health-count')).toHaveText('Passed: 15 of 20');
});
