import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { expect, test } from './fixtures';
import { receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

async function openEngine(page: import('@playwright/test').Page, advanced = true) {
	await signIn(page);
	await page.goto('/settings?tab=engine');
	await expect(page.getByTestId('text-profile-row')).toBeVisible();
	if (advanced) await page.getByTestId('advanced').click();
}

test('Engine: Advanced is closed by default and stays as left', async ({ page }) => {
	await resetBackend();
	await openEngine(page, false);
	await expect(page.getByTestId('advanced')).toHaveAttribute('aria-checked', 'false');
	await expect(page.getByTestId('estimate')).toHaveCount(0);
	await page.getByTestId('advanced').click();
	await expect(page.getByTestId('weight-knn_sim')).toBeVisible();
	await page.reload();
	await expect(page.getByTestId('advanced')).toHaveAttribute('aria-checked', 'true');
	await expect(page.getByTestId('weight-knn_sim')).toBeVisible();
	await expect(page.getByTestId('save-note')).toHaveText('Applies to: New runs');
	// The Review page's labels, with provenance renamed.
	await expect(page.getByLabel('TMDB rating')).toBeVisible();
	await expect(page.getByLabel('Taste match', { exact: true })).toBeVisible();
});

test('Engine: a weight moves the estimate, Reset puts the defaults back, Save stores it', async ({
	page
}) => {
	await resetBackend();
	await openEngine(page);
	await expect(page.getByTestId('figure-top_pick')).toHaveText('77');
	await expect(page.getByTestId('verdict')).toHaveText('Measured: blind evaluation 5');
	await expect(page.getByTestId('reset-weights')).toBeDisabled();

	// From the keyboard: Faces up by ten steps.
	const faces = page.getByTestId('weight-face_area');
	await faces.focus();
	for (let i = 0; i < 10; i += 1) await page.keyboard.press('ArrowRight');
	await expect(page.getByTestId('weight-face_area-value')).toHaveText('0.29');
	await expect(page.getByTestId('weight-face_area-value')).toHaveClass(/changed/);
	await expect(page.getByTestId('figure-top_pick')).toHaveText('87');
	await expect(page.getByTestId('verdict')).toHaveText('Estimate: Better');
	await expect(page.getByText('Default: 77 of 147')).toBeVisible();
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');

	await page.getByTestId('reset-weights').click();
	await expect(page.getByTestId('weight-face_area-value')).toHaveText('0.19');
	await expect(page.getByTestId('figure-top_pick')).toHaveText('77');
	await expect(page.getByTestId('save-state')).toHaveText('No changes');

	// Taste match below its default: the estimate undervalues it, and a small change is none.
	await expect(page.getByTestId('taste-line')).toHaveCount(0);
	await page.getByTestId('weight-knn_sim').fill('0.15');
	await expect(page.getByTestId('taste-line')).toBeVisible();
	await expect(page.getByTestId('verdict')).toHaveText('Estimate: No clear change');

	await page.getByTestId('weight-official_family').fill('0.05');
	await expect(page.getByTestId('verdict')).toHaveText('Estimate: Worse');
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	const bodies = await receivedBodies('/api/settings/engine');
	expect(bodies).toHaveLength(1);
	expect(Object.keys(bodies[0] as object)).toEqual(['weights']);
	expect((bodies[0] as { weights: Record<string, number> }).weights).toMatchObject({
		knn_sim: 0.15,
		official_family: 0.05,
		face_area: 0.19
	});
	// Saved values not measured: the page offers an evaluation.
	await expect(page.getByTestId('not-measured')).toBeVisible();
});

test('Engine: Revert puts the form back; filters and reader rules save what changed', async ({
	page
}) => {
	await resetBackend();
	await openEngine(page);
	await page.getByTestId('filter-min_width').selectOption({ label: '1000 px' });
	await page.getByTestId('rule-title_piece_rule').click();
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');
	await page.getByTestId('revert').click();
	await expect(page.getByTestId('filter-min_width')).toHaveValue('500');
	await expect(page.getByTestId('rule-title_piece_rule')).toHaveAttribute('aria-checked', 'false');
	await expect(page.getByTestId('save-state')).toHaveText('No changes');

	await page.getByTestId('filter-min_aesthetic').selectOption({ label: '5.0' });
	await page.getByTestId('filter-group_similarity').selectOption({ label: '0.90' });
	await page.getByTestId('rule-small_copy_retry').click();
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	expect(await receivedBodies('/api/settings/engine')).toEqual([
		{ min_aesthetic: 5, group_similarity: 0.9, small_copy_retry: false }
	]);
	await page.reload();
	await expect(page.getByTestId('filter-group_similarity')).toHaveValue('0.9');
	await expect(page.getByTestId('rule-small_copy_retry')).toHaveAttribute('aria-checked', 'false');
});

test('Engine: two minimums that contradict each other are refused at the second', async ({
	page
}) => {
	await resetBackend();
	// The menus alone cannot make the pair; a value set elsewhere can.
	const stored = await fetch(`${FAKE_URL}/api/settings/engine`, {
		method: 'PUT',
		headers: { 'content-type': 'application/json', 'x-api-key': E2E_API_KEY },
		body: JSON.stringify({ min_aesthetic: 6, min_aesthetic_rescued: 5 })
	});
	expect(stored.ok).toBe(true);
	await openEngine(page);
	const rescued = page.getByTestId('filter-min_aesthetic_rescued');
	await expect(rescued).toHaveValue('5');
	await expect(rescued).not.toHaveAttribute('aria-invalid');
	await page.getByTestId('filter-min_aesthetic').selectOption({ label: '4.0' });
	const line = 'The minimum for a strong taste match must not exceed the minimum aesthetic score.';
	await expect(page.getByTestId('filter-error')).toHaveText(line);
	await expect(rescued).toHaveAttribute('aria-invalid', 'true');
	await expect(rescued).toHaveAccessibleDescription(new RegExp(`${line}$`));
	await expect(page.getByTestId('filter-min_aesthetic')).not.toHaveAttribute('aria-invalid');
	await expect(page.getByTestId('save')).toBeDisabled();
	await rescued.selectOption({ label: '2.0' });
	await expect(page.getByTestId('filter-error')).toHaveCount(0);
});

test('Engine: the text profile row opens the popup, outside Save and Reset', async ({ page }) => {
	await resetBackend();
	await openEngine(page, false);
	const row = page.getByTestId('text-profile-row');
	// The row says "Text profile" once; the button shows only the name.
	await expect(row.getByTestId('text-profile-button')).toHaveText('Title only');
	await expect(row.getByText('Text profile', { exact: true })).toHaveCount(1);
	await row.getByTestId('text-profile-button').click();
	const popup = page.getByTestId('text-profiles');
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('activate-profile').click();
	await expect(page.getByText('Active text profile: Textless')).toBeVisible();
	// It asks about the movies awaiting review here as on the Review page.
	await page
		.getByRole('dialog', { name: 'Apply to movies awaiting review' })
		.getByRole('button', { name: 'New runs only' })
		.click();
	await popup.getByTestId('cancel-profiles').click();
	await expect(row.getByTestId('text-profile-button')).toHaveText('Textless');
	await expect(row.getByTestId('text-profile-button')).toBeFocused();
	// A change in the popup applies at once: the tab has nothing to save.
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect(await receivedBodies('/api/settings/engine')).toEqual([]);
});

test('Engine: the unsaved-changes question', async ({ page }) => {
	await resetBackend();
	await openEngine(page, false);
	await page.getByTestId('correction-off').check();
	// Leaving the tab with the edit unsaved asks first.
	await page.getByRole('tab', { name: 'System' }).click();
	await expect(page.getByText('Unsaved changes will be lost.')).toBeVisible();
	await page.getByRole('button', { name: 'Keep editing' }).click();
	await expect(page.getByTestId('correction-off')).toBeChecked();

	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	expect(await receivedBodies('/api/settings/engine')).toEqual([{ learned_correction: 'off' }]);
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
});

test('Engine: not measured offers a blind evaluation, asks first, and follows it', async ({
	page
}) => {
	await resetBackend({ engineUnmeasured: true, hold: true });
	await openEngine(page, false);
	const card = page.getByTestId('not-measured');
	await expect(card).toContainText('Last change: Not measured');
	// Hidden while the form has unsaved changes.
	await page.getByTestId('correction-off').check();
	await expect(card).toHaveCount(0);
	await page.getByTestId('revert').click();
	await expect(card).toBeVisible();

	await page.getByTestId('run-evaluation').click();
	const dialog = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await expect(dialog).toBeVisible();
	// Live positive exemplar count (59) from /api/taste, not a hardcoded number.
	await expect(dialog).toContainText(
		'Movies: 59 · Estimated time: ~20 min. Candidates are downloaded again. Posters, answers,'
	);
	await page.getByRole('dialog').getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(card).toContainText('Running');
	await expect(page.getByTestId('run-evaluation')).toBeDisabled();
	await releaseJobs();
	await expect(card).toHaveCount(0, { timeout: 15_000 });
});

test('Engine: an evaluation already running is followed after leaving and coming back', async ({
	page
}) => {
	await resetBackend({ engineUnmeasured: true, hold: true });
	await openEngine(page, false);
	await page.getByTestId('run-evaluation').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Run blind evaluation' }).click();
	const card = page.getByTestId('not-measured');
	await expect(card).toContainText('Running');
	await page.getByRole('tab', { name: 'System' }).click();
	await expect(page.getByTestId('models')).toBeVisible();
	await page.getByRole('tab', { name: 'Engine' }).click();
	await expect(card).toContainText('Running');
	await expect(page.getByTestId('run-evaluation')).toBeDisabled();
	// A fresh page load finds it too.
	await page.reload();
	await expect(card).toContainText('Running');
	await releaseJobs();
	await expect(card).toHaveCount(0, { timeout: 15_000 });
});

test('Engine: saved weights a blind evaluation measured read as measured, with its figures', async ({
	page
}) => {
	await resetBackend();
	await openEngine(page);
	await page.getByTestId('weight-face_area').fill('0.3');
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(page.getByTestId('verdict')).toHaveText('Estimate: Better');
	await page.getByTestId('run-evaluation').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(page.getByTestId('not-measured')).toHaveCount(0, { timeout: 15_000 });
	await expect(page.getByTestId('verdict')).toHaveText(/^Measured: blind evaluation \d+$/);
	await expect(page.getByText('Default: 77 of 147')).toBeVisible();
	// Moving a weight away from the saved ones is an estimate again.
	await page.getByTestId('weight-sharpness').fill('0.1');
	await expect(page.getByTestId('verdict')).toHaveText(/^Estimate/);
});

test('Engine: all weights at 0 says why Save is off', async ({ page }) => {
	await resetBackend();
	await openEngine(page);
	await expect(page.getByTestId('weights-error')).toHaveCount(0);
	const sliders = page.locator('input[type="range"]');
	await expect(sliders).toHaveCount(11);
	for (const slider of await sliders.all()) await slider.fill('0');
	await expect(page.getByTestId('weights-error')).toHaveText('Weights: At least one above 0');
	await expect(page.getByTestId('save')).toBeDisabled();
	await sliders.first().fill('0.01');
	await expect(page.getByTestId('weights-error')).toHaveCount(0);
	await expect(page.getByTestId('save')).toBeEnabled();
});

test('Engine: with no usable evaluation the sliders still work', async ({ page }) => {
	await resetBackend({ noEvaluation: true });
	// Nothing to estimate from is known already; asking would only put a 409 in the console.
	const asked: string[] = [];
	page.on('request', (request) => {
		if (request.url().includes('/engine/estimate')) asked.push(request.url());
	});
	await openEngine(page);
	await expect(page.getByTestId('estimate-error')).toHaveText(
		'Estimate: Unavailable · Completed blind evaluations: None'
	);
	await page.getByTestId('weight-sharpness').fill('0.1');
	await expect(page.getByTestId('weight-sharpness-value')).toHaveText('0.10');
	await expect(page.getByTestId('save')).toBeEnabled();
	await page.waitForTimeout(400);
	expect(asked).toEqual([]);
});

test('Engine: the Processor offers the GPU by name and saves a change at once', async ({
	page
}) => {
	await resetBackend();
	await openEngine(page, false);
	const processor = page.getByTestId('processor');
	await expect(processor.getByRole('radio')).toHaveCount(3);
	await expect(processor).toContainText('NVIDIA GPU (GeForce RTX 3070)');
	await expect(page.getByTestId('processor-notes')).toHaveText(
		'In use: NVIDIA GPU (GeForce RTX 3070)'
	);
	await page.getByTestId('processor-cpu').check();
	await expect(page.getByTestId('processor-notes')).toHaveCount(0);
	expect(await receivedBodies('/api/settings/processor')).toEqual([{ processor: 'cpu' }]);
	// Not part of the tab's Save: nothing waits.
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	await page.reload();
	await expect(page.getByTestId('processor-cpu')).toBeChecked();
});

test('Engine: without a usable GPU the Processor offers only Automatic and the CPU', async ({
	page
}) => {
	await resetBackend({ processorHost: 'cpu' });
	await openEngine(page, false);
	await expect(page.getByTestId('processor').getByRole('radio')).toHaveCount(2);
	await expect(page.getByTestId('processor-nvidia')).toHaveCount(0);
	await expect(page.getByTestId('processor-notes')).toHaveText(
		/In use: CPU\s*NVIDIA GPU: None found/
	);
});

test('Engine: a saved GPU choice the host cannot run says why', async ({ page }) => {
	await resetBackend({ processorHost: 'cpu', processor: 'nvidia' });
	await openEngine(page, false);
	await expect(page.getByTestId('processor-nvidia')).toBeChecked();
	await expect(page.getByTestId('processor-notes').locator('.bad')).toHaveText(
		'Not usable: No NVIDIA GPU found'
	);
	await page.getByTestId('processor-auto').check();
	await expect(page.getByTestId('processor-nvidia')).toHaveCount(0);
	await expect(page.getByTestId('processor-notes')).toHaveText(
		/In use: CPU\s*NVIDIA GPU: None found/
	);
});

test('Engine: with forced colours a weight slider is the browser’s own', async ({ page }) => {
	await resetBackend();
	await openEngine(page);
	const slider = page.getByTestId('weight-knn_sim');
	await expect(slider).toHaveCSS('appearance', 'none');
	await page.emulateMedia({ forcedColors: 'active' });
	await expect(slider).toHaveCSS('appearance', 'auto');
});
