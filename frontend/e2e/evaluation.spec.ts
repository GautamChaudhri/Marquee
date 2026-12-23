import { answers, fits } from './checks';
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
	await expect(panel).toContainText('No blind evaluations');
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

test('a finished evaluation: the figures, the placement of the posters, and the popup', async ({
	page
}) => {
	await resetBackend({ evaluations: 'finished' });
	await page.goto('/taste');
	const card = page.getByTestId('evaluation-card');
	await expect(card).toContainText('Placement of your posters');
	await expect(card.getByTestId('figure-top-pick')).toContainText('0%');
	await expect(card.getByTestId('figure-top-pick')).toContainText('Top pick match');
	await expect(card.getByTestId('figure-change')).toHaveText('No change since evaluation 1');
	await expect(card.getByTestId('figure-first-three')).toContainText('33%');
	await expect(card.getByTestId('figure-first-three')).toContainText('First 3 designs');
	// The legend carries the counts; no "1 of 3" line repeats them.
	await expect(card).not.toContainText('1 of 3');
	await expect(card).not.toContainText('was 0%');
	const legend = 'Designs 2–3: 1, Rejected: 1, Not offered: 1';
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
		'Placement of your posters'
	);
	await expect(dialog.getByRole('heading', { level: 2 })).toHaveText(
		/^Placement of your posters\s*Evaluation 2 · \w{3} \d+ · Scorer: Weighted$/
	);
	await expect(dialog.getByTestId('head-tip')).toBeVisible();
	await expect(dialog).not.toContainText('How this is measured');
	await expect(dialog.getByTestId('evaluation-headline')).toHaveCount(0);
	const rows = dialog.getByTestId('outcome-legend').locator('.row');
	await expect(rows).toHaveCount(3);
	await expect(rows.nth(0)).toHaveText('Designs 2–3 1 33%');
	await expect(rows.nth(1)).toHaveText('Rejected 1 33%');
	await expect(rows.nth(2)).toHaveText('Not offered 1 33%');
	const gates = dialog.getByTestId('evaluation-gates').locator('li');
	await expect(gates).toHaveCount(1);
	await expect(gates.first()).toHaveText(/^Excess text\s*1$/);
	await expect(gates.first().locator('[title]')).toHaveAttribute('title', 'text_heavy');
	await expect(dialog.getByTestId('evaluation-feedback')).toHaveText(
		'From answers · Posters: 1 · Top pick match: 1'
	);
	await expect(dialog.getByTestId('trend')).toHaveAttribute(
		'aria-label',
		'Evaluation 1 · Top pick match: 0% · First 3 designs: 50%; Evaluation 2 · Top pick match: 0% · First 3 designs: 33%'
	);
	await expect(dialog.getByTestId('trend').locator('polyline')).toHaveCount(2);
	await expect(dialog.getByTestId('trend-point').first().locator('title')).toHaveText(
		'Evaluation 1 · Top pick match: 0% · First 3 designs: 50%'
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
	await expect(card.getByTestId('figure-change')).toHaveText('No change since evaluation 1');
	await card.getByRole('button', { name: 'Details' }).click();
	const dialog = page.getByTestId('evaluation-dialog');
	await expect(dialog).toContainText('Evaluation 2 ·');
	// The trend draws only the two that succeeded; the others are listed under it.
	await expect(dialog.getByTestId('trend').locator('circle')).toHaveCount(4);
	await expect(dialog.getByTestId('not-charted')).toHaveText(
		'Not charted: Evaluation 3 (Canceled), Evaluation 4 (Failed)'
	);
	await expect(
		dialog.getByTestId('not-charted').getByRole('link', { name: 'Evaluation 3 (Canceled)' })
	).toHaveAttribute('href', '/taste/evaluations/3');
	await dialog.getByRole('link', { name: /^All \d+ results$/ }).click();
	await expect(page).toHaveURL('/taste/evaluations/2');
	await page.goto('/taste/evaluations/3');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Blind evaluation 3');
	await expect(page.getByTestId('evaluation-summary')).toContainText(
		/Canceled · Movies not evaluated: \d+/
	);
});

for (const width of [1440, 390]) {
	test(`an evaluation ranked with the learned correction says so in both places, at ${width} px`, async ({
		page
	}) => {
		await resetBackend({ evaluations: 'finished' });
		await answers(page, /\/api\/taste$/, (taste) => {
			taste.evaluation.latest.scorer = 'residual';
		});
		await answers(page, /\/api\/taste\/evaluations\/2$/, (item) => {
			item.scorer = 'residual';
		});
		await page.setViewportSize({ width, height: 844 });
		await page.goto('/taste');
		await page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' }).click();
		const dialog = page.getByTestId('evaluation-dialog');
		await expect(dialog.getByRole('heading', { level: 2 })).toHaveText(
			/^Placement of your posters\s*Evaluation 2 · \w{3} \d+ · Scorer: Learned correction$/
		);
		await fits(page, dialog);
		await dialog.getByRole('link', { name: /^All \d+ results$/ }).click();
		await expect(page.getByTestId('evaluation-facts')).toHaveText(
			/^.+ [AP]M · Movies: 4 · Scorer: Learned correction · Profile: 670b7c070000$/
		);
		await fits(page, page.locator('main'));
	});
}

test('the results page lists every poster, filters, and opens a blind run', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await page.goto('/taste/evaluations/2');
	const summary = page.getByTestId('evaluation-summary');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Blind evaluation 2');
	await expect(page.getByTestId('evaluation-facts')).toHaveText(
		/^.+ [AP]M · Movies: 4 · Scorer: Weighted · Profile: 670b7c070000$/
	);
	await expect(summary.getByTestId('outcome-bar')).toHaveAttribute(
		'aria-label',
		'Designs 2–3: 1, Rejected: 1, Not offered: 1'
	);
	await expect(summary.getByTestId('evaluation-feedback')).toHaveText(
		'From answers · Posters: 1 · Top pick match: 1'
	);
	const rows = page.getByTestId('evaluation-result');
	await expect(rows).toHaveCount(4);
	await expect(rows.nth(0)).toContainText('Arrival');
	await expect(rows.nth(0).getByRole('link', { name: /Arrival/ })).toHaveAttribute(
		'href',
		'/movies/3'
	);
	await expect(rows.nth(0).getByTestId('outcome-badge')).toHaveText('Excess text');
	await expect(rows.nth(0).getByTestId('outcome-badge')).toHaveAttribute(
		'title',
		'Rejected at: Text'
	);
	await expect(rows.nth(1).getByTestId('outcome-badge')).toHaveText('Top pick');
	await expect(rows.nth(1)).toContainText('Answer');
	await expect(rows.nth(2).getByTestId('outcome-badge')).toHaveText('Design 2 of 2');
	await expect(rows.nth(2)).toContainText('Matched by: Similarity (0.97)');
	await expect(rows.nth(1)).toContainText('Matched by: File');
	await expect(rows.nth(1).locator('figcaption')).toHaveText(['Your poster', 'Top pick']);
	await expect(rows.nth(3).getByTestId('outcome-badge')).toHaveText('Not offered');
	await expect(rows.nth(3)).toContainText('Closest similarity: 0.81');
	await expect(rows.nth(2).getByAltText('Top pick for Heat')).toBeVisible();
	await expect(rows.nth(3)).toContainText('Run: Replaced');

	await page.getByLabel('Outcome').selectOption('ranked');
	await expect(rows).toHaveCount(2);
	await page.getByLabel('Learned from').selectOption('seed');
	await expect(rows).toHaveCount(1);
	await page.getByLabel('Outcome').selectOption('failed');
	await expect(page.getByText('No matches', { exact: true })).toBeVisible();
	await page.getByLabel('Outcome').selectOption('');

	await page.getByLabel('Learned from').selectOption('');
	await expect(rows).toHaveCount(4);
	await rows.filter({ hasText: 'Heat' }).getByRole('link', { name: 'Run 20' }).click();
	await expect(page).toHaveURL('/review/20');
	await expect(page.getByTestId('read-only')).toContainText('Read-only: Blind evaluation run');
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
		'Movies: 59 · Estimated time: ~20 min. Candidates are downloaded again. Posters, answers, and the taste profile are not changed.'
	);
	await dialog.getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(page.getByTestId('evaluation-progress')).toContainText(
		/^Blind evaluation 1 · Movies: \d+ of \d+/
	);
	await expect(
		page.getByRole('button', { name: 'Run blind evaluation', exact: true })
	).toBeDisabled();
	// Nothing has been measured yet, so the popup's title has no line under it.
	const details = page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' });
	await details.click();
	const popup = page.getByTestId('evaluation-dialog');
	await expect(popup.getByTestId('evaluation-progress')).toBeVisible();
	await expect(popup.getByRole('heading', { level: 2 })).toHaveText('Placement of your posters');
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);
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
	await expect(confirm.getByRole('button', { name: 'Run blind evaluation' })).toBeVisible();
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
	await confirm.getByRole('button', { name: 'Run blind evaluation' }).click();
	// The button keeps its name while it works.
	await expect(confirm.getByRole('button', { name: 'Run blind evaluation' })).toBeDisabled();
	await page.keyboard.press('Escape');
	await expect(confirm).toBeVisible();
	release();
	await expect(confirm).toHaveCount(0);
	await expect(panel.getByTestId('evaluation-progress')).toContainText(
		/^Blind evaluation 1 · Movies: \d+ of \d+/
	);
	expect(await receivedBodies('/api/taste/evaluations')).toEqual([{}]);
});

test('an evaluation in progress shows its progress and its results so far', async ({ page }) => {
	await resetBackend({ evaluations: 'running' });
	await page.goto('/taste');
	const progress = 'Blind evaluation 3 · Movies: 1 of 4 · Running: 1';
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
	await expect(page.getByTestId('evaluation-summary')).toContainText('Movies: 1 of 4 · Running: 1');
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
	await expect(residual.getByTestId('last-training')).toContainText(
		/^Last training: 4 · \w{3} \d+$/
	);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(
		'Accuracy · Held-out movies: 6'
	);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(/Without correction\s*62%/);
	await expect(residual.getByTestId('residual-accuracy')).toContainText(/With correction\s*81%/);
	await expect(residual).not.toContainText('It needs feedback');
	// In use: the two counts, without bars or the minimums.
	await expect(residual.getByTestId('residual-counts')).toHaveText(
		/Movies with answers\s*30\s*Poster pairs compared\s*840/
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
	await expect(features.nth(1)).toContainText('−0.30');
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
		'Last training: No change (No better than the ranking weights on held-out movies)'
	);
	const text = (await page.getByTestId('residual').innerText()).replaceAll('\n', ' ');
	expect(text).toMatch(/Last training: 2 · \w{3} \d+/);
	expect(text).toContain('Movies with answers: 30 of 25');
	expect(text).toContain('Poster pairs compared: 840 of 200');
	expect(text).not.toContain('_');
	expect(text.split('No change').length - 1).toBe(1);
	expect(text.split('No better than the ranking weights').length - 1).toBe(1);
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
