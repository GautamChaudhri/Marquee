import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { releaseJobs, resetBackend, signIn } from './helpers';

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

/** Say yes when using a poster asks before replacing the owner's own, then see the answer. */
async function answered(page: Page) {
	const ask = page.getByRole('dialog', { name: 'Replace your own poster?' });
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

test('the page shows its status, four figures, the outcome and map cards, posters, and answers', async ({
	page
}) => {
	await page.goto('/taste');
	// The top bar names the page; its h1 is for screen readers, and the status leads the row.
	await expect(page.getByRole('heading', { level: 1, name: 'Taste' })).toHaveClass(/sr-only/);
	await expect(page.getByTestId('taste-status')).toContainText('Up to date · built');
	await expect(page.getByTestId('rebuild-due')).toHaveCount(0);
	// Rebuild is a plain button unless a rebuild is due.
	await expect(page.getByRole('button', { name: 'Rebuild', exact: true })).not.toHaveClass(
		/primary/
	);

	await expect(page.getByTestId('card-top-pick')).toContainText('–');
	await expect(page.getByTestId('card-top-pick')).toContainText(
		'Run a blind evaluation to measure this'
	);
	await expect(page.getByTestId('card-first-three')).toContainText('–');
	await expect(page.getByTestId('card-posters')).toContainText('59');
	await expect(page.getByTestId('card-posters')).toContainText('59 liked · 0 disliked');
	const learning = page.getByTestId('card-learning');
	await expect(learning).toContainText('0');
	await expect(learning).toContainText('of 25 movies');
	await expect(learning.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');

	const outcome = page.getByTestId('evaluation-card');
	await expect(outcome).toContainText('No blind evaluation yet.');
	await expect(outcome).toContainText('Your reviews: none yet');
	await expect(page.getByTestId('pending-reviews')).toHaveText('4 runs wait · Review');
	await expect(page.getByTestId('pending-reviews')).toHaveAttribute('href', '/review');

	// The taste map's card is a link to the map, with a picture of the real layout.
	const map = page.getByTestId('taste-map-card');
	await expect(map).toContainText('Taste map');
	await expect(map).not.toContainText('Coming');
	await expect(map).toContainText('60 posters laid out by likeness');
	expect(await map.evaluate((el) => el.tagName)).toBe('A');
	await expect(map).toHaveAttribute('href', '/taste/map');
	await expect(map.getByTestId('taste-map-picture')).toHaveAttribute('data-dots', '60');

	const row = page.getByTestId('poster-row').getByTestId('exemplar');
	await expect(row.first()).toContainText('Heat');
	// The row and its link count the posters in use, as the card does: one count on the page.
	await expect(page.getByRole('button', { name: 'See all 59' })).toBeVisible();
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
	expect(names.filter((name) => /, (replaced|revoked)$/.test(name ?? ''))).toEqual([]);
	expect(await page.getByTestId('poster-row').locator('button.ended').count()).toBe(0);

	await expect(page.getByText('No feedback yet. Answer a run on the Review page.')).toBeVisible();
});

test('each figure and section opens its popup, and Escape gives focus back', async ({ page }) => {
	await page.goto('/taste');
	await opens(
		page,
		page.getByRole('button', { name: 'Details', exact: true }),
		'profile-dialog',
		async (d) => {
			await expect(d).toContainText('670b7c070000');
			await expect(d).toContainText('Active: 59 liked, 0 disliked · Superseded: 1 liked');
			await expect(d).toContainText('rebuilt from the posters it learns from');
		}
	);
	await opens(page, page.getByTestId('card-top-pick'), 'evaluation-dialog', async (d) => {
		await expect(d).toContainText('No blind evaluation yet.');
		await expect(d).toContainText('It changes nothing in your library.');
	});
	await opens(page, page.getByTestId('card-first-three'), 'evaluation-dialog', async () => {});
	await opens(
		page,
		page.getByRole('button', { name: 'More' }),
		'evaluation-dialog',
		async () => {}
	);
	await opens(page, page.getByTestId('card-posters'), 'posters-dialog', async (d) => {
		await expect(d.getByTestId('exemplar')).toHaveCount(48);
	});
	await opens(
		page,
		page.getByRole('button', { name: 'See all 59' }),
		'posters-dialog',
		async (d) => {
			await expect(d.getByRole('heading', { level: 2 })).toContainText('Posters it learns from');
			await expect(d).toContainText('59 in use');
		}
	);
	await opens(page, page.getByTestId('card-learning'), 'learning-dialog', async (d) => {
		await expect(d.getByTestId('residual-state')).toHaveText(
			'Runs rank with the weighted scorer: it has not been trained yet; a rebuild trains it.'
		);
		await expect(d.getByTestId('residual')).toContainText(
			'It needs feedback on 25 more movies and 200 more pairs (0 of 25 movies, 0 of 200 pairs).'
		);
		await expect(d.getByRole('progressbar', { name: 'Movies with answers' })).toBeVisible();
		await expect(d.getByRole('progressbar', { name: 'Pairs of posters compared' })).toBeVisible();
	});
	await opens(page, page.getByTestId('reviews-line'), 'reviews-dialog', async (d) => {
		await expect(d).toContainText('No blind review yet.');
		await expect(d).toContainText('Not enough reviews yet for a percentage (0 of 10).');
		await expect(d).toContainText('4 runs wait for a review.');
		await expect(d.getByTestId('agreement-by-month')).toHaveCount(0);
	});
});

test('the posters popup searches, filters, loads more as it scrolls, and shows a poster', async ({
	page
}) => {
	await page.goto('/taste');
	await page.getByTestId('card-posters').click();
	const dialog = page.getByTestId('posters-dialog');
	const tiles = dialog.getByTestId('exemplar');
	await expect(dialog).toContainText('Posters it learns from');
	await expect(dialog).toContainText('exemplars');
	await expect(tiles).toHaveCount(48);
	await expect(tiles.first()).toContainText('Heat');
	// The head counts the posters in use, as the page does; the All chip counts every state.
	await expect(dialog).toContainText('59 in use');
	await expect(dialog.getByTestId('chip-all')).toHaveText('All60');
	await expect(dialog.getByTestId('chip-feedback')).toHaveText('From your answers0');
	await expect(dialog.getByTestId('chip-disliked')).toHaveText('Disliked0');
	await expect(dialog.getByTestId('chip-replaced')).toHaveText('Replaced1');
	await expect(dialog.getByTestId('chip-revoked')).toHaveText('Revoked0');
	await expect(dialog.getByRole('button', { name: 'Older' })).toHaveCount(0);

	// Scrolling to the end of the grid loads the next page; then there is nothing more.
	await dialog.getByTestId('load-more').scrollIntoViewIfNeeded();
	await expect(tiles).toHaveCount(60);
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
	await expect(detail.getByTestId('poster-sentence')).toHaveText(
		'Liked. From your library. Replaced (before that was recorded).'
	);
	await expect(detail.getByRole('link', { name: 'Open the movie' })).toHaveAttribute(
		'href',
		'/movies/2'
	);
	await expect(detail.getByRole('link', { name: 'See the answer' })).toHaveCount(0);
	await expect(detail.getByRole('button', { name: /Stop learning/ })).toHaveCount(0);
	await detail.getByText('Details').click();
	await expect(detail).toContainText(/Weight\s*1\.00/);
	await expect(detail).toContainText(/Polarity\s*positive/);

	await dialog.getByTestId('chip-disliked').click();
	await expect(dialog.getByText('No poster matches.')).toBeVisible();
	await dialog.getByTestId('chip-revoked').click();
	await expect(dialog.getByText('No poster matches.')).toBeVisible();
	await dialog.getByTestId('chip-all').click();
	await expect(tiles).toHaveCount(48);

	await dialog.getByTestId('poster-search').fill('film 1');
	await expect(tiles).toHaveCount(10);
	await expect(tiles.first()).toContainText('Film 10');
	await dialog.getByTestId('poster-search').fill('nothing like it');
	await expect(dialog.getByText('No poster matches.')).toBeVisible();
	await dialog.getByTestId('poster-search').fill('');
	await expect(tiles).toHaveCount(48);
	await page.keyboard.press('Escape');

	// A poster in the page's row opens the popup on it.
	const arrival = page.getByTestId('poster-row').getByRole('button', { name: 'Arrival' });
	await arrival.click();
	await expect(dialog.getByTestId('poster-detail')).toContainText('Arrival');
	await expect(dialog.getByRole('button', { name: 'Arrival' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await page.keyboard.press('Escape');
	await expect(arrival).toBeFocused();
});

test('the load-more button works by keyboard', async ({ page }) => {
	await page.goto('/taste');
	await page.getByTestId('card-posters').click();
	const dialog = page.getByTestId('posters-dialog');
	await expect(dialog.getByTestId('exemplar')).toHaveCount(48);
	await dialog.getByRole('button', { name: 'Load more' }).focus();
	await page.keyboard.press('Enter');
	await expect(dialog.getByTestId('exemplar')).toHaveCount(60);
});

test('agreement counts blind reviews and keeps the others apart', async ({ page }) => {
	await keepPick(page, 12); // blind
	await keepPick(page, 13); // not blind
	await page.goto('/taste');
	await expect(page.getByTestId('reviews-line')).toContainText(
		'Your reviews: kept the top pick in 1 of 1'
	);
	await expect(page.getByTestId('rebuild-due')).toHaveText(
		'A rebuild is due: your answers changed the posters it learns from'
	);
	await expect(page.getByRole('button', { name: 'Rebuild', exact: true })).toHaveClass(/primary/);
	await page.getByTestId('reviews-line').click();
	const agreement = page.getByTestId('agreement');
	await expect(agreement).toContainText('You kept the top pick in 1 of 1 blind review.');
	await expect(agreement).toContainText('Your choice was in the top 3 in 1 of 1.');
	await expect(agreement).toContainText(
		'1 review (top pick kept in 1) of runs that were not blind, counted apart and never in the percentage.'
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
	await expect(rows.first()).toContainText(
		'Chose another poster · replaced your library poster in the profile'
	);
	await expect(rows.first().getByRole('link', { name: 'Film 05 (1955)' })).toHaveAttribute(
		'href',
		'/movies/5'
	);

	// The posters: Film 05's library poster replaced by answer 1, and the chosen one marked.
	await page.getByTestId('card-posters').click();
	const posters = page.getByTestId('posters-dialog');
	await expect(posters.getByTestId('chip-feedback')).toHaveText('From your answers1');
	await posters.getByTestId('chip-replaced').click();
	// Alien's seed (replaced before that was recorded) and Film 05's, replaced by the answer.
	await expect(posters.getByTestId('exemplar')).toHaveCount(2);
	await posters.getByRole('button', { name: 'Film 05, replaced' }).click();
	await expect(posters.getByTestId('poster-sentence')).toHaveText(
		'Liked. From your library. Replaced by answer 1.'
	);
	await posters.getByTestId('chip-feedback').click();
	await expect(posters.getByTestId('exemplar')).toHaveCount(1);
	await expect(posters.getByTestId('exemplar').first()).toContainText('Answer');
	await posters.getByTestId('exemplar').first().click();
	await expect(posters.getByTestId('poster-sentence')).toHaveText(
		'Liked. From answer 1. Still used.'
	);
	await expect(posters.getByRole('link', { name: 'See the answer' })).toHaveAttribute(
		'href',
		'/review/12'
	);
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: 'See all 1' }).click();
	const answers = page.getByTestId('answers-dialog');
	const all = answers.getByTestId('answer');
	await expect(all).toHaveCount(1);
	await expect(all.first()).toContainText('Answer 1 · r12-1202.jpg');
	await expect(all.first().getByRole('link', { name: 'Run 12' })).toHaveAttribute(
		'href',
		'/review/12'
	);
	await all.first().getByRole('button', { name: 'Undo' }).click();
	await expect(answers.getByText('Answer 1 on Film 05 (1955) was undone.')).toBeVisible();
	await expect(answers.getByText('The poster in the folder was not put back.')).toBeVisible();
	await expect(
		answers.getByRole('link', { name: 'Restore it from the movie’s poster history' })
	).toHaveAttribute('href', '/movies/5');
	await expect(all).toHaveCount(2);
	await expect(all.first()).toContainText('Undid answer 1 · stopped learning from 1 poster');
	await expect(all.nth(1)).toContainText('Undone by answer 2');
	await expect(all.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);
	await page.keyboard.press('Escape');

	// The page read its answers and posters again.
	await expect(rows).toHaveCount(2);
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(page.getByRole('button', { name: 'See all 2' })).toBeVisible();
});

test('Undo on the page reads the answers, the posters, and the status again', async ({ page }) => {
	await keepPick(page, 12);
	await page.goto('/taste');
	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows.first()).toContainText('Kept the top pick');
	await rows.first().getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByText('Answer 1 on Film 05 (1955) was undone.')).toBeVisible();
	await expect(rows).toHaveCount(2);
	await expect(rows.first()).toContainText('Undid answer 1');
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(rows.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);
	await expect(page.getByTestId('reviews-line')).toContainText('Your reviews: none yet');
});

test('Rebuild follows its job to the end', async ({ page }) => {
	await resetBackend({ hold: true });
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Rebuild', exact: true }).click();
	await expect(page.getByTestId('rebuild-job')).toContainText('Rebuilding… Rebuild job');
	await expect(
		page.getByTestId('rebuild-job').getByRole('link', { name: 'Activity' })
	).toBeVisible();
	await releaseJobs();
	await expect(page.getByText(/^Rebuild job \d+: Done$/)).toBeVisible({ timeout: 10_000 });
	await expect(page.getByTestId('rebuild-job')).toHaveCount(0);
	await expect(page.getByTestId('taste-status')).toContainText('Up to date');
	// Asked again: it follows that job to its end too, and says nothing about one before.
	await page.getByRole('button', { name: 'Rebuild', exact: true }).click();
	await expect(page.getByText(/^Rebuild job \d+: Done$/).last()).toBeVisible({ timeout: 10_000 });
	await expect(page.getByText('A rebuild is already')).toHaveCount(0);
});

/** Stop learning from Heat (the first poster of the popup) and see what was recorded. */
async function removeHeat(page: Page): Promise<Locator> {
	await page.goto('/taste');
	await page.getByTestId('card-posters').click();
	const dialog = page.getByTestId('posters-dialog');
	await dialog.getByTestId('exemplar').first().click();
	const detail = dialog.getByTestId('poster-detail');
	await expect(detail).toContainText('Heat');
	await detail.getByTestId('stop-learning').click();
	const confirm = page.getByRole('dialog', { name: 'Stop learning from this poster?' });
	await expect(confirm).toContainText('Marquee stops learning from this poster of Heat.');
	await expect(confirm).toContainText('The poster in the movie’s folder is not touched.');
	await expect(confirm).toContainText('you can undo this from Your answers');
	await confirm.getByRole('button', { name: 'Stop learning from this' }).click();
	await expect(confirm).toHaveCount(0);
	return dialog;
}

test('Stop learning from this: asks first, records it, and Undo brings the poster back', async ({
	page
}) => {
	const dialog = await removeHeat(page);
	const detail = dialog.getByTestId('poster-detail');
	const result = detail.getByTestId('removed-result');
	await expect(result).toContainText('Recorded as answer 1: stopped learning from Heat’s poster.');
	await expect(result).toContainText('Nothing is written to the movie’s folder.');
	await expect(result.getByTestId('removed-rebuild')).toContainText(/Taste rebuild job \d+: /);
	await expect(detail.getByTestId('poster-sentence')).toHaveText(
		'Liked. From your library. Removed by you.'
	);
	await expect(detail.getByTestId('stop-learning')).toHaveCount(0);
	// The page read its counts again: one poster fewer in use, one removed.
	await expect(dialog).toContainText('58 in use');
	await expect(dialog.getByTestId('chip-removed')).toHaveText('Removed1');
	await expect(dialog.getByTestId('exemplar').first()).toHaveAccessibleName('Heat, removed');
	await dialog.getByTestId('chip-removed').click();
	await expect(dialog.getByTestId('exemplar')).toHaveCount(1);
	await expect(dialog.getByTestId('exemplar').first()).toContainText('Heat');
	await page.keyboard.press('Escape');

	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText(
		'Stopped learning from Heat’s poster · no longer in the profile'
	);
	await rows.first().getByRole('button', { name: 'Undo' }).click();
	await expect(rows).toHaveCount(2);
	await expect(rows.first()).toContainText('Undid answer 1 · learns from 1 poster again');
	await expect(rows.nth(1)).toContainText('Undone by answer 2');
	await expect(rows.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);

	await page.getByTestId('card-posters').click();
	await expect(dialog).toContainText('59 in use');
	await expect(dialog.getByTestId('chip-removed')).toHaveText('Removed0');
	await dialog.getByTestId('exemplar').first().click();
	await expect(dialog.getByTestId('poster-sentence')).toHaveText(
		'Liked. From your library. Still used.'
	);
	await expect(dialog.getByTestId('stop-learning')).toBeVisible();
});

test('Stop learning from this says why when it is refused, and nothing changes', async ({
	page
}) => {
	await resetBackend({ minLiked: 59 });
	await page.goto('/taste');
	await page.getByTestId('card-posters').click();
	const dialog = page.getByTestId('posters-dialog');
	await dialog.getByTestId('exemplar').first().click();
	await dialog.getByTestId('stop-learning').click();
	const confirm = page.getByRole('dialog', { name: 'Stop learning from this poster?' });
	await confirm.getByRole('button', { name: 'Cancel' }).click();
	await expect(confirm).toHaveCount(0);
	await dialog.getByTestId('stop-learning').click();
	await confirm.getByRole('button', { name: 'Stop learning from this' }).click();
	await expect(dialog.getByTestId('poster-detail')).toContainText(
		'Marquee did not stop learning from it. Marquee learns from 59 liked posters and needs at least 59 to rebuild its taste profile'
	);
	await expect(dialog.getByTestId('poster-sentence')).toHaveText(
		'Liked. From your library. Still used.'
	);
	await expect(dialog).toContainText('59 in use');
	await page.keyboard.press('Escape');
	await expect(page.getByTestId('recent-feedback').getByTestId('answer')).toHaveCount(0);
});

test('Stop learning from this works at 390 px', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const dialog = await removeHeat(page);
	const detail = dialog.getByTestId('poster-detail');
	await expect(detail.getByTestId('removed-result')).toBeVisible();
	const box = (await detail.boundingBox())!;
	expect(box.x + box.width).toBeLessThanOrEqual(391);
	await expect(dialog.getByTestId('chip-removed')).toHaveText('Removed1');
});
