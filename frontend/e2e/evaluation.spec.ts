import { expect, test } from './fixtures';
import { receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

test('with no evaluation yet the Taste page says so and offers to run one', async ({ page }) => {
	await resetBackend();
	await page.goto('/taste');
	const panel = page.getByTestId('evaluation-card');
	await expect(panel).toContainText('No blind evaluations.');
	await expect(panel.getByTestId('outcome-bar')).toHaveCount(0);
	await expect(panel.getByTestId('figure-top-pick')).toHaveCount(0);
	await expect(panel).not.toContainText('Run a blind evaluation to measure this');
	// The button lives in the panel, and nothing opens a popup that would say the same.
	await expect(
		panel.getByRole('button', { name: 'Run blind evaluation', exact: true })
	).toBeEnabled();
	await expect(panel.getByRole('button', { name: 'Details' })).toHaveCount(0);
	await expect(
		page.getByTestId('taste-status').getByRole('button', { name: 'Run blind evaluation' })
	).toHaveCount(0);
});

test('a finished evaluation: the figures, where the posters landed, and the popup', async ({
	page
}) => {
	await resetBackend({ evaluations: 'finished' });
	await page.goto('/taste');
	const card = page.getByTestId('evaluation-card');
	await expect(card).toContainText('blind evaluation 2 ·');
	await expect(card.getByTestId('figure-top-pick')).toContainText('0%');
	await expect(card.getByTestId('figure-top-pick')).toContainText('Top pick match');
	await expect(card.getByTestId('figure-change')).toHaveText('No change since evaluation 1');
	await expect(card.getByTestId('figure-first-three')).toContainText('33%');
	await expect(card.getByTestId('figure-first-three')).toContainText('First 3 designs');
	// The legend carries the counts; no "1 of 3" line repeats them.
	await expect(card).not.toContainText('1 of 3');
	await expect(card).not.toContainText('was 0%');
	const legend = 'Designs 2–3: 1, Gated: 1, Not on TMDB: 1';
	await expect(card.getByTestId('outcome-bar')).toHaveAttribute('role', 'img');
	await expect(card.getByTestId('outcome-bar')).toHaveAttribute('aria-label', legend);
	await expect(card.getByTestId('outcome-legend').locator('li')).toHaveText(legend.split(', '));
	await expect(card.getByTestId('outcome-legend')).not.toContainText('Top pick');
	await expect(card.getByTestId('outcome-legend')).not.toContainText('Failed');
	// The panel's one link into the popup.
	await expect(card.getByRole('button', { name: 'More' })).toHaveCount(0);

	await card.getByRole('button', { name: 'Details' }).click();
	const dialog = page.getByTestId('evaluation-dialog');
	await expect(dialog.getByRole('heading', { level: 2 })).toContainText(
		'Where your posters landed'
	);
	await expect(dialog).toContainText(/blind evaluation 2 · \w{3} \d+ · weighted scorer/);
	await expect(dialog.getByTestId('head-tip')).toBeVisible();
	await expect(dialog).not.toContainText('How this is measured');
	await expect(dialog.getByTestId('evaluation-headline')).toHaveCount(0);
	const rows = dialog.getByTestId('outcome-legend').locator('.row');
	await expect(rows).toHaveCount(3);
	await expect(rows.nth(0)).toHaveText('Designs 2–3 1 33%');
	await expect(rows.nth(1)).toHaveText('Gated 1 33%');
	await expect(rows.nth(2)).toHaveText('Not on TMDB 1 33%');
	const gates = dialog.getByTestId('evaluation-gates').locator('li');
	await expect(gates).toHaveCount(1);
	await expect(gates.first()).toHaveText('Excess text1');
	await expect(gates.first()).toHaveAttribute('title', 'text_heavy');
	await expect(dialog.getByTestId('evaluation-feedback')).toHaveText(
		'From reviews: 1 poster, 1 top pick match'
	);
	await expect(dialog.getByTestId('trend')).toHaveAttribute(
		'aria-label',
		'Evaluation 1: top pick match 0%, first 3 designs 50%; Evaluation 2: top pick match 0%, first 3 designs 33%'
	);
	await expect(dialog.getByTestId('trend').locator('polyline')).toHaveCount(2);
	await expect(dialog.getByTestId('trend-point').first().locator('title')).toHaveText(
		'Evaluation 1: top pick match 0%, first 3 designs 50%'
	);
	// Two points: every figure is printed beside its point.
	await expect(dialog.getByTestId('trend').locator('text.value')).toHaveText([
		'50%',
		'0%',
		'33%',
		'0%'
	]);
	await expect(dialog).toContainText('Top pick match');
	await expect(dialog).not.toContainText('Evaluation number along the bottom');
	await expect(dialog.getByTestId('evaluation-earlier')).toHaveCount(0);
	await expect(dialog.getByTestId('not-charted')).toHaveCount(0);
	await expect(dialog.getByRole('button', { name: 'Run blind evaluation' })).toHaveCount(0);
	await expect(dialog.getByRole('link', { name: 'Evaluation 1', exact: true })).toHaveAttribute(
		'href',
		'/taste/evaluations/1'
	);
	await dialog.getByRole('link', { name: 'All 4 results' }).click();
	await expect(page).toHaveURL('/taste/evaluations/2');
});

test('a cancelled or failed evaluation is never the headline, and stays reachable', async ({
	page
}) => {
	await resetBackend({ evaluations: 'stopped' });
	await page.goto('/taste');
	const card = page.getByTestId('evaluation-card');
	await expect(card).toContainText('blind evaluation 2 ·');
	await expect(card.getByTestId('figure-change')).toHaveText('No change since evaluation 1');
	await card.getByRole('button', { name: 'Details' }).click();
	const dialog = page.getByTestId('evaluation-dialog');
	await expect(dialog).toContainText('blind evaluation 2 ·');
	// The trend draws only the two that succeeded; the others are listed under it.
	await expect(dialog.getByTestId('trend').locator('circle')).toHaveCount(4);
	await expect(dialog.getByTestId('not-charted')).toHaveText(
		'Not charted: evaluation 3 (canceled), evaluation 4 (failed)'
	);
	await expect(
		dialog.getByTestId('not-charted').getByRole('link', { name: 'evaluation 3 (canceled)' })
	).toHaveAttribute('href', '/taste/evaluations/3');
	await dialog.getByRole('link', { name: /^All \d+ results$/ }).click();
	await expect(page).toHaveURL('/taste/evaluations/2');
	await page.goto('/taste/evaluations/3');
	await expect(page.getByTestId('evaluation-summary')).toContainText('Blind evaluation 3');
	await expect(page.getByTestId('evaluation-summary')).toContainText('Canceled:');
});

test('the results page lists every poster, filters, and opens a masked run', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await page.goto('/taste/evaluations/2');
	const summary = page.getByTestId('evaluation-summary');
	await expect(summary).toContainText('Blind evaluation 2');
	await expect(summary).toContainText('weighted scorer');
	await expect(summary).not.toContainText('ranked by the');
	await expect(summary.getByTestId('outcome-bar')).toHaveAttribute(
		'aria-label',
		'Designs 2–3: 1, Gated: 1, Not on TMDB: 1'
	);
	await expect(summary.getByTestId('evaluation-feedback')).toHaveText(
		'From reviews: 1 poster, 1 top pick match'
	);
	const rows = page.getByTestId('evaluation-result');
	await expect(rows).toHaveCount(4);
	await expect(rows.nth(0)).toContainText('Arrival');
	await expect(rows.nth(0).getByRole('link', { name: /Arrival/ })).toHaveAttribute(
		'href',
		'/movies/3'
	);
	await expect(rows.nth(0).getByTestId('outcome-badge')).toHaveText('Excess text');
	await expect(rows.nth(0).getByTestId('outcome-badge')).toHaveAttribute('title', 'Text gate');
	await expect(rows.nth(1).getByTestId('outcome-badge')).toHaveText('Top pick');
	await expect(rows.nth(1)).toContainText('Answer');
	await expect(rows.nth(2).getByTestId('outcome-badge')).toHaveText('Design 2 of 2');
	await expect(rows.nth(2)).toContainText('Matched by: similarity 0.97');
	await expect(rows.nth(2)).not.toContainText('Picked by hand');
	await expect(rows.nth(3).getByTestId('outcome-badge')).toHaveText('Not on TMDB');
	await expect(rows.nth(3)).toContainText('Closest similarity: 0.81');
	await expect(rows.nth(2).getByAltText('The blind pick for Heat')).toBeVisible();
	await expect(rows.nth(3)).toContainText('Run replaced');

	await page.getByLabel('Outcome').selectOption('ranked');
	await expect(rows).toHaveCount(2);
	await page.getByLabel('Source').selectOption('seed');
	await expect(rows).toHaveCount(1);
	await page.getByLabel('Outcome').selectOption('failed');
	await expect(page.getByText('No matches.')).toBeVisible();
	await page.getByLabel('Outcome').selectOption('');

	await page.getByLabel('Source').selectOption('');
	await expect(rows).toHaveCount(4);
	await rows.filter({ hasText: 'Heat' }).getByRole('link', { name: 'Run 20' }).click();
	await expect(page).toHaveURL('/review/20');
	await expect(page.getByText('Blind evaluation run: read-only.', { exact: false })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Keep the top pick' })).toHaveCount(0);
	await expect(page.getByTestId('answers')).toHaveCount(0);
});

test('running an evaluation asks first, then follows it to its end', async ({ page }) => {
	// The fake keeps the evaluation running until it is released, so what the page shows
	// while it runs is checked against that state, not against the fake's clock.
	await resetBackend({ hold: true });
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Run blind evaluation', exact: true }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Run blind evaluation?');
	await expect(dialog).toContainText(
		'Movies: 59 · Estimated time: ~20 min · Re-downloads candidates from TMDB. Posters, answers, and profile are unchanged.'
	);
	await dialog.getByRole('button', { name: 'Run evaluation' }).click();
	await expect(page.getByTestId('evaluation-progress')).toContainText('Evaluation 1 running:');
	await expect(
		page.getByRole('button', { name: 'Run blind evaluation', exact: true })
	).toBeDisabled();
	await releaseJobs();
	await expect(page.getByTestId('evaluation-card').getByTestId('outcome-bar')).toBeVisible({
		timeout: 10_000
	});
	await expect(page.getByTestId('evaluation-progress')).toHaveCount(0);
	await expect(page.getByTestId('figure-top-pick')).toBeVisible();
	await page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('evaluation-dialog').getByTestId('outcome-legend')).toBeVisible();
	expect(await receivedBodies('/api/taste/evaluations')).toEqual([{}]);
});

test('the confirmation asks first, and Escape closes only it', async ({ page }) => {
	await resetBackend();
	await page.goto('/taste');
	const panel = page.getByTestId('evaluation-card');
	await panel.getByRole('button', { name: 'Run blind evaluation', exact: true }).click();
	const confirm = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await expect(confirm).toBeVisible();
	await expect(confirm.getByRole('button', { name: 'Run evaluation' })).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(confirm).toHaveCount(0);
	await expect(panel).toBeVisible();
	expect(await receivedBodies('/api/taste/evaluations')).toEqual([]);
});

test('while the confirmation is busy, Escape does not close it', async ({ page }) => {
	// The evaluation stays running until the end of the test, so its line can be read.
	await resetBackend({ hold: true });
	// Hold the browser's request to queue the evaluation, so the confirmation stays busy.
	let release: () => void = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/api/taste/evaluations', async (route) => {
		if (route.request().method() !== 'POST') return route.continue();
		await held;
		await route.continue();
	});
	await page.goto('/taste');
	const panel = page.getByTestId('evaluation-card');
	await panel.getByRole('button', { name: 'Run blind evaluation', exact: true }).click();
	const confirm = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await confirm.getByRole('button', { name: 'Run evaluation' }).click();
	await expect(confirm).toContainText('Working…');
	await page.keyboard.press('Escape');
	await expect(confirm).toBeVisible();
	release();
	await expect(confirm).toHaveCount(0);
	await expect(panel.getByTestId('evaluation-progress')).toContainText('Evaluation 1 running:');
	expect(await receivedBodies('/api/taste/evaluations')).toEqual([{}]);
});

test('an evaluation in progress shows its progress and its results so far', async ({ page }) => {
	await resetBackend({ evaluations: 'running' });
	await page.goto('/taste');
	const progress = 'Evaluation 3 running: 1 of 4 movies · 1 running';
	const panel = page.getByTestId('evaluation-card');
	await expect(panel.getByTestId('evaluation-progress')).toContainText(progress);
	await expect(panel.getByTestId('evaluation-progress')).not.toContainText('with a result');
	await expect(
		panel.getByRole('button', { name: 'Run blind evaluation', exact: true })
	).toBeDisabled();
	await expect(panel.getByTestId('outcome-bar')).toBeVisible();
	await panel.getByRole('button', { name: 'Details' }).click();
	const dialog = page.getByTestId('evaluation-dialog');
	await expect(dialog.getByTestId('evaluation-progress')).toContainText(progress);
	await expect(dialog.getByTestId('outcome-legend')).toBeVisible();
	await page.keyboard.press('Escape');
	await panel.getByRole('link', { name: 'View results' }).click();
	await expect(page.getByTestId('evaluation-summary')).toContainText('Running:');
	await expect(page.getByTestId('evaluation-result')).toHaveCount(1);
});

test('an active residual says what it leans on and how much better it does', async ({ page }) => {
	await resetBackend({ residual: 'active' });
	await page.goto('/taste');
	const tile = page.getByTestId('card-learning');
	await expect(tile).toContainText('In use');
	await expect(tile).toContainText('Accuracy: 62% → 81%');
	await expect(tile.getByRole('progressbar')).toHaveCount(0);
	await tile.click();
	await expect(page.getByTestId('residual-state')).toHaveText('In use');
	// In use, and the last training is the one in use: the reason adds nothing.
	await expect(page.getByTestId('residual-why')).toHaveCount(0);
	const residual = page.getByTestId('residual');
	await expect(residual.getByTestId('last-training')).toContainText(/^Training 4 · \w{3} \d+$/);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(
		'Agreement with your order, 6 held-out movies'
	);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(/Without\s*62%/);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(/With\s*81%/);
	await expect(residual).not.toContainText('It needs feedback');
	// In use: the two counts, without bars or the minimums.
	await expect(residual.getByTestId('residual-counts')).toHaveText(
		/Movies with answers:\s*30\s*Poster pairs compared:\s*840/
	);
	await expect(residual.getByRole('progressbar')).toHaveCount(0);
	await expect(residual).not.toContainText('of 25');
	await expect(residual).not.toContainText('of 200');
	await expect(residual).toContainText('Top weights');
	const features = residual.getByTestId('residual-features').locator('li');
	await expect(features).toHaveCount(3);
	await expect(features.first()).toContainText('Title color');
	await expect(features.first()).toHaveAttribute('title', 'title_colorfulness');
	await expect(features.first()).toContainText('+2.40');
	await expect(features.nth(1)).toContainText('Taste match');
	await expect(features.nth(1)).toContainText('-0.30');
	await expect(residual).not.toContainText('more is better');
	await expect(residual).not.toContainText('less is better');
});

test('a training that changed nothing says why once, in plain words', async ({ page }) => {
	await resetBackend({ residual: 'refused' });
	await page.goto('/taste');
	await expect(page.getByTestId('card-learning')).toContainText('of 25 movies');
	await expect(page.getByTestId('card-learning')).toContainText('Not in use');
	await page.getByTestId('card-learning').click();
	await expect(page.getByTestId('residual-state')).toHaveText('Not in use');
	await expect(page.getByTestId('residual-why')).toHaveText(
		'The last training changed nothing (it did not beat the baseline on movies held back for checking).'
	);
	const text = (await page.getByTestId('residual').innerText()).replaceAll('\n', ' ');
	expect(text).toMatch(/Training 2 · \w{3} \d+/);
	expect(text).toContain('Movies with answers: 30 of 25');
	expect(text).toContain('Poster pairs compared: 840 of 200');
	expect(text).not.toContain('_');
	expect(text.split('changed nothing').length - 1).toBe(1);
	expect(text.split('did not beat the baseline').length - 1).toBe(1);
});

for (const width of [390, 1440]) {
	test(`the results page fits at ${width} px`, async ({ page }) => {
		await resetBackend({ evaluations: 'finished' });
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/taste/evaluations/2');
		await expect(page.getByTestId('evaluation-result')).toHaveCount(4);
		const overflow = await page.evaluate(
			() => document.documentElement.scrollWidth - document.documentElement.clientWidth
		);
		expect(overflow).toBeLessThanOrEqual(0);
	});
}
