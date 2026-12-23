import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { releaseJobs, resetBackend, signIn } from './helpers';

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

/** Say yes when using a poster asks before replacing the owner's own, then see the answer. */
async function answered(page: Page) {
	const ask = page.getByRole('dialog', { name: 'Replace your poster?' });
	const result = page.getByTestId('answer-result');
	await expect(result.or(ask)).toBeVisible();
	if (await ask.isVisible()) await ask.getByRole('button', { name: 'Use this poster' }).click();
	await expect(result).toBeVisible();
}

/** Answer a run on the scratch-free fake: use its top pick from the preview. */
async function keepPick(page: Page, runId: number) {
	await page.goto(`/review/${runId}`);
	await page.getByTestId('preview').getByTestId('use-poster').click();
	await answered(page);
}

/** Choose design 2 of run 12 (Film 05) in place of its top pick, from its popup. */
async function chooseAnother(page: Page) {
	await page.goto('/review/12');
	await page
		.getByTestId('order-list')
		.locator('[data-key="s2"]')
		.getByTestId('open-design')
		.click();
	await page.getByTestId('design-dialog').getByTestId('use-this-one').click();
	await answered(page);
}

/** Open a popup from `opener`, run `check` on it, close it with Escape, and see focus go back. */
async function opens(
	page: Page,
	opener: Locator,
	testid: string,
	check: (d: Locator) => Promise<void>
) {
	await opener.click();
	const dialog = page.getByTestId(testid);
	await expect(dialog).toBeVisible();
	await check(dialog);
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
	await expect(opener).toBeFocused();
}

/** The posters section's one link into the Posters popup. */
function allPosters(page: Page): Locator {
	return page
		.getByTestId('posters-section')
		.getByRole('button', { name: /^All training posters: \d+$/ });
}

test('the page shows its status, the outcome and map cards, posters, and answers, each fact once', async ({
	page
}) => {
	await page.goto('/taste');
	// The top bar names the page; its h1 is for screen readers, and the status leads the row.
	await expect(page.getByRole('heading', { level: 1, name: 'Taste' })).toHaveClass(/sr-only/);
	const status = page.getByTestId('taste-status');
	// The profile's number is in its Details, not in the heading.
	await expect(status.getByText(/^Taste profile/)).toHaveText('Taste profile');
	await expect(status).toContainText('Up to date');
	await expect(status).toContainText(/Built: \w{3} \d+/);
	await expect(page.getByTestId('rebuild-due')).toHaveCount(0);
	// Rebuild profile is a plain button unless a rebuild is due.
	await expect(page.getByRole('button', { name: 'Rebuild profile', exact: true })).not.toHaveClass(
		/primary/
	);
	await expect(page.locator('header.status').getByRole('button')).toHaveText([
		'Details',
		'Rebuild profile'
	]);

	// No evaluation yet: the panel says so and offers to run one; nothing opens the popup.
	const outcome = page.getByTestId('evaluation-card');
	await expect(outcome).toContainText('No blind evaluations');
	await expect(outcome.getByTestId('figure-top-pick')).toHaveCount(0);
	await expect(outcome.getByRole('button', { name: 'Details' })).toHaveCount(0);
	await expect(outcome).not.toContainText('Your reviews');
	await expect(page.getByTestId('pending-reviews')).toHaveCount(0);
	await expect(page.getByTestId('taste-status')).not.toContainText('runs wait');

	// The answers section's two tiles.
	const reviews = page.getByTestId('card-reviews');
	await expect(reviews).toContainText('Top pick agreement');
	await expect(reviews).toContainText('–');
	await expect(reviews).toContainText('No blind reviews');
	const learning = page.getByTestId('card-learning');
	await expect(learning).toContainText('Learned correction');
	await expect(learning).toContainText('0');
	await expect(learning).toContainText('of 25 movies');
	await expect(learning).toContainText('Not in use');
	await expect(learning.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');

	// The taste map's card is a link to the map, with a picture of the real layout and no
	// line that counts the posters again.
	const map = page.getByTestId('taste-map-card');
	await expect(map).toContainText('Taste map');
	await expect(map).toContainText('Open');
	await expect(map).not.toContainText('Coming');
	await expect(map).not.toContainText('posters');
	expect(await map.evaluate((el) => el.tagName)).toBe('A');
	await expect(map).toHaveAttribute('href', '/taste/map');
	await expect(map.getByTestId('taste-map-picture')).toHaveAttribute('data-dots', '60');

	const row = page.getByTestId('poster-row').getByTestId('exemplar');
	await expect(row.first()).toContainText('Heat');
	// The section's link is the page's one count of the posters in use.
	await expect(allPosters(page)).toHaveText('All 59');
	await expect(allPosters(page)).toHaveAccessibleName('All training posters: 59');
	await expect(page.getByText('59', { exact: true })).toHaveCount(0);
	// One row only, however many fit.
	const count = await row.count();
	expect(count).toBeGreaterThan(1);
	expect(count).toBeLessThan(60);
	const tops = await row.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().top));
	expect(new Set(tops).size).toBe(1);
	// A poster from the library, still used, carries no marker; a replaced one is not in the row.
	await expect(row.first()).toHaveAccessibleName('Heat');
	await expect(row.nth(1)).toHaveAccessibleName('Arrival');
	await expect(row.filter({ hasText: 'Alien' })).toHaveCount(0);
	const names = await row.evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')));
	expect(names.filter((name) => /, (replaced|undone|removed)$/.test(name ?? ''))).toEqual([]);
	expect(await page.getByTestId('poster-row').locator('button.ended').count()).toBe(0);

	await expect(
		page.getByTestId('answers-section').getByText('No answers', { exact: true })
	).toBeVisible();
	await expect(
		page.getByTestId('answers-section').getByRole('button', { name: /^All/ })
	).toHaveCount(0);
});

test('the headings are plain words, on the page and in its popups', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await page.goto('/taste');
	await expect(page.getByTestId('figure-top-pick')).toBeVisible();
	await expect(page.getByTestId('card-learning')).toContainText('Learned correction');
	await expect(page.locator('main .term')).toHaveCount(0);
	for (const [button, popup] of [
		[allPosters(page), 'posters-dialog'],
		[page.getByTestId('card-learning'), 'learning-dialog']
	] as const) {
		await button.click();
		await expect(page.getByTestId(popup).getByRole('heading', { level: 2 })).toBeVisible();
		await expect(page.getByTestId(popup).locator('.term')).toHaveCount(0);
		await page.keyboard.press('Escape');
		await expect(page.getByTestId(popup)).toHaveCount(0);
	}
	// When the profile was last measured is one of its facts.
	await page.getByTestId('taste-status').getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('profile')).toContainText(
		/Last blind evaluation\s*\w{3} \d+, \d{4}, \d+:\d{2} [AP]M\s*Hash/
	);
});

test('each popup has one way in, and Escape gives focus back', async ({ page }) => {
	await page.goto('/taste');
	await opens(
		page,
		page.getByTestId('taste-status').getByRole('button', { name: 'Details' }),
		'profile-dialog',
		async (d) => {
			const list = d.getByTestId('profile');
			await expect(list).toContainText(/Profile\s*2/);
			await expect(list).toContainText(/Built from\s*Training posters/);
			await expect(list).toContainText(/Posters\s*Liked: 59\s*Last blind evaluation\s*None/);
			await expect(list).not.toContainText('Disliked');
			await expect(list).toContainText(/Hash\s*670b7c070000/);
			await expect(list).toContainText(/Revision\s*ffffffffffff/);
			await expect(list).not.toContainText('Superseded');
		}
	);
	await opens(page, allPosters(page), 'posters-dialog', async (d) => {
		await expect(d.getByRole('heading', { level: 2 })).toContainText('Training posters');
		await expect(d.getByTestId('exemplar')).toHaveCount(48);
		await expect(d).not.toContainText('in use');
		await expect(d.getByTestId('chip-active')).toHaveText(/^In use\s*59$/);
	});
	await opens(page, page.getByTestId('card-learning'), 'learning-dialog', async (d) => {
		await expect(d.getByTestId('head-tip')).toBeVisible();
		await expect(d.getByTestId('residual-state')).toHaveText('Not in use');
		await expect(d.getByTestId('residual-why')).toHaveText(
			'Not trained yet · Next training: Next rebuild'
		);
		await expect(d.getByTestId('last-training')).toHaveCount(0);
		await expect(d.getByTestId('residual')).toContainText(/Movies with answers:?\s*0 of 25/);
		await expect(d.getByTestId('residual')).toContainText(/Poster pairs compared:?\s*0 of 200/);
		await expect(d.getByTestId('residual')).not.toContainText('It needs feedback');
		await expect(d.getByRole('progressbar', { name: 'Movies with answers' })).toBeVisible();
		await expect(d.getByRole('progressbar', { name: 'Poster pairs compared' })).toBeVisible();
		await expect(d.getByTestId('residual-accuracy')).toHaveCount(0);
		await expect(d.getByTestId('residual-features')).toHaveCount(0);
	});
	await opens(page, page.getByTestId('card-reviews'), 'reviews-dialog', async (d) => {
		await expect(d.getByTestId('head-tip')).toBeVisible();
		await expect(d).toContainText('No blind reviews');
		await expect(d).not.toContainText('Not enough reviews');
		await expect(d).not.toContainText('runs wait');
		await expect(d.getByTestId('agreement-by-month')).toHaveCount(0);
	});
});

test('the posters popup searches, filters, loads more as it scrolls, and shows a poster', async ({
	page
}) => {
	await page.goto('/taste');
	await allPosters(page).click();
	const dialog = page.getByTestId('posters-dialog');
	const tiles = dialog.getByTestId('exemplar');
	await expect(dialog).toContainText('Training posters');
	await expect(dialog.getByTestId('poster-search')).toHaveAttribute(
		'placeholder',
		'Search by title'
	);
	await expect(tiles).toHaveCount(48);
	await expect(tiles.first()).toContainText('Heat');
	// "In use" is the first chip and the one selected; a chip that counts nothing is hidden.
	await expect(dialog.getByTestId('chip-active')).toHaveText(/^In use\s*59$/);
	await expect(dialog.getByTestId('chip-active')).toHaveAttribute('aria-pressed', 'true');
	await expect(dialog.getByTestId('chip-replaced')).toHaveText(/^Replaced\s*1$/);
	await expect(dialog.getByTestId('chip-feedback')).toHaveCount(0);
	await expect(dialog.getByTestId('chip-disliked')).toHaveCount(0);
	await expect(dialog.getByTestId('chip-revoked')).toHaveCount(0);
	await expect(dialog.getByTestId('chip-removed')).toHaveCount(0);
	await expect(dialog.getByTestId('chip-all')).toHaveCount(0);
	await expect(dialog.getByRole('button', { name: 'Older' })).toHaveCount(0);

	// Scrolling to the end of the grid loads the next page; then there is nothing more.
	await dialog.getByTestId('load-more').scrollIntoViewIfNeeded();
	await expect(tiles).toHaveCount(59);
	await expect(dialog.getByTestId('load-more')).toHaveCount(0);

	await dialog.getByTestId('chip-replaced').click();
	await expect(dialog.getByTestId('chip-replaced')).toHaveAttribute('aria-pressed', 'true');
	await expect(tiles).toHaveCount(1);
	await expect(tiles.first()).toContainText('Alien');
	// A poster no longer used is dimmed in the popup, and says so to a screen reader.
	await expect(tiles.first()).toHaveAccessibleName('Alien, replaced');
	await expect(tiles.first()).toHaveClass(/ended/);
	await tiles.first().click();
	const detail = dialog.getByTestId('poster-detail');
	await expect(detail).toContainText('Alien');
	await expect(detail).toContainText('1979');
	await expect(detail.getByTestId('poster-source')).toHaveText('Library');
	await expect(detail.getByTestId('poster-status')).toHaveText('Replaced');
	await expect(detail).not.toContainText('Disliked');
	await expect(detail.getByRole('link', { name: 'Open movie' })).toHaveAttribute(
		'href',
		'/movies/2'
	);
	await expect(detail.getByRole('link', { name: 'View in Review' })).toHaveCount(0);
	await expect(detail.getByRole('button', { name: /Remove from training/ })).toHaveCount(0);
	await detail.getByText('Details').click();
	await expect(detail).toContainText(/Weight\s*1\.00/);
	await expect(detail).not.toContainText('Polarity');

	await dialog.getByTestId('chip-active').click();
	await expect(tiles).toHaveCount(48);

	await dialog.getByTestId('poster-search').fill('film 1');
	await expect(tiles).toHaveCount(10);
	await expect(tiles.first()).toContainText('Film 10');
	await dialog.getByTestId('poster-search').fill('nothing like it');
	await expect(dialog.getByText('No matches', { exact: true })).toBeVisible();
	await dialog.getByTestId('chip-replaced').click();
	await expect(dialog.getByText('No matches', { exact: true })).toBeVisible();
	await dialog.getByTestId('chip-active').click();
	await dialog.getByTestId('poster-search').fill('');
	await expect(tiles).toHaveCount(48);
	await page.keyboard.press('Escape');

	// A poster in the page's row opens the popup on it.
	const arrival = page.getByTestId('poster-row').getByRole('button', { name: 'Arrival' });
	await arrival.click();
	await expect(dialog.getByTestId('poster-detail')).toContainText('Arrival');
	await expect(dialog.getByTestId('poster-status')).toHaveText('In use');
	await expect(dialog.getByRole('button', { name: 'Arrival' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await page.keyboard.press('Escape');
	await expect(arrival).toBeFocused();
});

test('the load-more button works by keyboard', async ({ page }) => {
	await page.goto('/taste');
	await allPosters(page).click();
	const dialog = page.getByTestId('posters-dialog');
	await expect(dialog.getByTestId('exemplar')).toHaveCount(48);
	await dialog.getByRole('button', { name: 'Load more' }).focus();
	await page.keyboard.press('Enter');
	await expect(dialog.getByTestId('exemplar')).toHaveCount(59);
});

test('agreement counts blind reviews and keeps the others apart', async ({ page }) => {
	await keepPick(page, 12); // blind
	await keepPick(page, 13); // not blind
	await page.goto('/taste');
	const reviews = page.getByTestId('card-reviews');
	await expect(reviews).toContainText('1');
	await expect(reviews).toContainText('of 1 blind review');
	await expect(page.getByTestId('rebuild-due')).toHaveText('Rebuild due');
	await expect(page.getByRole('button', { name: 'Rebuild profile', exact: true })).toHaveClass(
		/primary/
	);
	await reviews.click();
	const agreement = page.getByTestId('agreement');
	await expect(agreement.getByTestId('agreement-kept')).toContainText('Top pick kept');
	await expect(agreement.getByTestId('agreement-kept')).toContainText('1 of 1');
	await expect(agreement.getByTestId('agreement-top3')).toContainText('First 3 designs');
	await expect(agreement.getByTestId('agreement-top3')).toContainText('1 of 1');
	await expect(agreement.getByTestId('agreement-apart')).toHaveText(
		'Not blind · Top pick kept: 1 of 1'
	);
});

test('the answers say what each changed, and Undo from the popup reads everything again', async ({
	page
}) => {
	await chooseAnother(page);
	await page.goto('/taste');
	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('Film 05 (1955)');
	await expect(rows.first()).toContainText('Other poster chosen');
	await expect(rows.first().getByTestId('answer-changes')).toHaveText('Replaced library poster');
	await expect(rows.first().getByRole('link', { name: 'Film 05 (1955)' })).toHaveAttribute(
		'href',
		'/movies/5'
	);

	// The posters: Film 05's library poster replaced by answer 1, and the chosen one marked.
	await allPosters(page).click();
	const posters = page.getByTestId('posters-dialog');
	await expect(posters.getByTestId('chip-feedback')).toHaveText(/^From answers\s*1$/);
	await posters.getByTestId('chip-replaced').click();
	// Alien's seed (replaced before that was recorded) and Film 05's, replaced by the answer.
	await expect(posters.getByTestId('exemplar')).toHaveCount(2);
	await posters.getByRole('button', { name: 'Film 05, replaced' }).click();
	await expect(posters.getByTestId('poster-source')).toHaveText('Library');
	await expect(posters.getByTestId('poster-status')).toHaveText('Replaced by answer 1');
	await posters.getByTestId('chip-feedback').click();
	await expect(posters.getByTestId('exemplar')).toHaveCount(1);
	await expect(posters.getByTestId('exemplar').first()).toContainText('Answer');
	await posters.getByTestId('exemplar').first().click();
	await expect(posters.getByTestId('poster-source')).toHaveText('Answer 1');
	await expect(posters.getByTestId('poster-status')).toHaveText('In use');
	await expect(posters.getByRole('link', { name: 'View in Review' })).toHaveAttribute(
		'href',
		'/review/12'
	);
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: 'All answers: 1', exact: true }).click();
	const answers = page.getByTestId('answers-dialog');
	await expect(answers.getByRole('heading', { level: 2 })).toHaveText('Your answers');
	const all = answers.getByTestId('answer');
	await expect(all).toHaveCount(1);
	await expect(all.first()).toContainText('Answer 1');
	await expect(all.first()).not.toContainText('r12-1202.jpg');
	await expect(all.first().getByRole('link', { name: 'Run 12' })).toHaveAttribute(
		'href',
		'/review/12'
	);
	await all.first().getByRole('button', { name: 'Undo' }).click();
	await expect(answers.getByTestId('undo-note')).toContainText(
		'Answer 1: Undone · Film 05 (1955) · Current poster: Unchanged'
	);
	await expect(answers.getByRole('link', { name: 'View poster history' })).toHaveAttribute(
		'href',
		'/movies/5'
	);
	await expect(all).toHaveCount(2);
	await expect(all.first()).toContainText('Undo of answer 1');
	await expect(all.first().getByTestId('answer-changes')).toHaveText('Removed: 1');
	await expect(all.nth(1)).toContainText('Undone by answer 2');
	await expect(all.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);
	await page.keyboard.press('Escape');

	// The page read its answers and posters again.
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(page.getByRole('button', { name: 'All answers: 2', exact: true })).toBeVisible();
});

test('Undo on the page reads the answers, the posters, and the status again', async ({ page }) => {
	await keepPick(page, 12);
	await page.goto('/taste');
	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows.first()).toContainText('Top pick kept');
	await rows.first().getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByTestId('undo-note')).toContainText('Answer 1: Undone · Film 05 (1955)');
	await expect(rows).toHaveCount(2);
	await expect(rows.first()).toContainText('Undo of answer 1');
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(rows.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);
	await expect(page.getByTestId('card-reviews')).toContainText('No blind reviews');
});

test('Rebuild profile follows its job to the end', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Rebuild profile', exact: true }).click();
	await expect(page.getByTestId('taste-status')).toContainText('Rebuilding');
	await expect(page.getByTestId('rebuild-job')).toContainText(/^\s*\S.* · Job \d+\s/);
	await expect(
		page.getByTestId('rebuild-job').getByRole('link', { name: 'View in Activity' })
	).toBeVisible();
	await releaseJobs();
	await expect(page.getByText(/^Taste rebuild: Succeeded · Job \d+$/)).toBeVisible({
		timeout: 10_000
	});
	await expect(page.getByTestId('rebuild-job')).toHaveCount(0);
	await expect(page.getByTestId('taste-status')).toContainText('Up to date');
	// Asked again: it follows that job to its end too, and says nothing about one before.
	await page.getByRole('button', { name: 'Rebuild profile', exact: true }).click();
	await expect(page.getByText(/^Taste rebuild: Succeeded · Job \d+$/).last()).toBeVisible({
		timeout: 10_000
	});
	await expect(page.getByText('Rebuild already')).toHaveCount(0);
});

/** Remove Heat (the first poster of the popup) from training and see what was recorded. */
async function removeHeat(page: Page): Promise<Locator> {
	await page.goto('/taste');
	await allPosters(page).click();
	const dialog = page.getByTestId('posters-dialog');
	await dialog.getByTestId('exemplar').first().click();
	const detail = dialog.getByTestId('poster-detail');
	await expect(detail).toContainText('Heat');
	await detail.getByTestId('stop-learning').click();
	const confirm = page.getByRole('dialog', { name: 'Remove Heat from training posters?' });
	await expect(confirm).toContainText(
		'The taste profile is rebuilt without this poster. The current poster is not changed. This can be undone in Your answers.'
	);
	await confirm.getByRole('button', { name: 'Remove from training' }).click();
	await expect(confirm).toHaveCount(0);
	return dialog;
}

test('Remove from training: asks first, records it, and Undo brings the poster back', async ({
	page
}) => {
	const dialog = await removeHeat(page);
	const detail = dialog.getByTestId('poster-detail');
	const result = detail.getByTestId('removed-result');
	await expect(result).toContainText('Answer 1 recorded');
	await expect(result).not.toContainText('folder');
	await expect(result.getByTestId('removed-rebuild')).toContainText(/^Taste rebuild: .+ · Job \d+/);
	await expect(detail.getByTestId('poster-status')).toHaveText('Removed');
	await expect(detail.getByTestId('stop-learning')).toHaveCount(0);
	// The page read its counts again: one poster fewer in use, one removed.
	await expect(dialog.getByTestId('chip-active')).toHaveText(/^In use\s*58$/);
	await expect(dialog.getByTestId('chip-removed')).toHaveText(/^Removed\s*1$/);
	await expect(dialog.getByTestId('exemplar').first()).toHaveAccessibleName('Heat, removed');
	await dialog.getByTestId('chip-removed').click();
	await expect(dialog.getByTestId('exemplar')).toHaveCount(1);
	await expect(dialog.getByTestId('exemplar').first()).toContainText('Heat');
	await page.keyboard.press('Escape');

	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('Heat');
	await expect(rows.first()).toContainText('Training poster removed');
	// The words say it all: no badge repeats them.
	await expect(rows.first().getByTestId('answer-changes')).toHaveCount(0);
	await rows.first().getByRole('button', { name: 'Undo' }).click();
	await expect(rows).toHaveCount(2);
	// Undoing a `remove` answer never changed the movie folder, so no restore link is shown.
	await expect(
		page.getByTestId('answers-section').getByRole('link', { name: 'View poster history' })
	).toHaveCount(0);
	await expect(rows.first()).toContainText('Undo of answer 1');
	await expect(rows.first().getByTestId('answer-changes')).toHaveText('Restored: 1');
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(rows.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);

	await allPosters(page).click();
	await expect(dialog.getByTestId('chip-active')).toHaveText(/^In use\s*59$/);
	await expect(dialog.getByTestId('chip-removed')).toHaveCount(0);
	await dialog.getByTestId('exemplar').first().click();
	await expect(dialog.getByTestId('poster-status')).toHaveText('In use');
	await expect(dialog.getByTestId('stop-learning')).toBeVisible();
});

test('Remove from training says why when it is refused, and nothing changes', async ({ page }) => {
	await resetBackend({ minLiked: 59 });
	await page.goto('/taste');
	await allPosters(page).click();
	const dialog = page.getByTestId('posters-dialog');
	await dialog.getByTestId('exemplar').first().click();
	await dialog.getByTestId('stop-learning').click();
	const confirm = page.getByRole('dialog', { name: 'Remove Heat from training posters?' });
	await confirm.getByRole('button', { name: 'Cancel' }).click();
	await expect(confirm).toHaveCount(0);
	await dialog.getByTestId('stop-learning').click();
	await confirm.getByRole('button', { name: 'Remove from training' }).click();
	await expect(dialog.getByTestId('poster-detail')).toContainText(
		'Not removed: At least 59 liked training posters are required, and there are 59'
	);
	await expect(dialog.getByTestId('poster-status')).toHaveText('In use');
	await expect(dialog.getByTestId('chip-active')).toHaveText(/^In use\s*59$/);
	await page.keyboard.press('Escape');
	await expect(page.getByTestId('recent-feedback').getByTestId('answer')).toHaveCount(0);
});

test('Remove from training works at 390 px', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const dialog = await removeHeat(page);
	const detail = dialog.getByTestId('poster-detail');
	await expect(detail.getByTestId('removed-result')).toBeVisible();
	const box = (await detail.boundingBox())!;
	expect(box.x + box.width).toBeLessThanOrEqual(391);
	await expect(dialog.getByTestId('chip-removed')).toHaveText(/^Removed\s*1$/);
});
