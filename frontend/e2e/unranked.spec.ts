import type { Page } from '@playwright/test';
import { answers, fits, holdPosts, passes, whole } from './checks';
import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

// Unranked runs: a movie's posters by design, with nothing checked or ranked. Run 18 (Film 09)
// awaits a choice; Film 10's poster was chosen from its run 19.

const cards = (page: Page) => page.getByTestId('design-card');
const preview = (page: Page) => page.getByTestId('preview');
const previewed = (page: Page) => page.getByTestId('preview-poster').locator('img');
const badge = (page: Page) => page.getByTestId('unranked-badge');

/** The posters whose large copy the page asked for, in order. */
function largeAsked(page: Page): number[] {
	const asked: number[] = [];
	page.on('request', (request) => {
		const match = /\/api\/runs\/18\/candidates\/(\d+)\/large$/.exec(request.url());
		if (match && request.method() === 'POST') asked.push(Number(match[1]));
	});
	return asked;
}

test.beforeEach(async ({ page }) => {
	await resetBackend({ unranked: true });
	await signIn(page);
});

test('The run page shows every poster by design, and nothing a run did not do', async ({
	page
}) => {
	let evidence = 0;
	page.on('request', (r) => (evidence += Number(r.url().endsWith('/evidence'))));
	await page.goto('/review/18');
	await expect(cards(page)).toHaveCount(6);
	await expect(badge(page)).toHaveText('Unranked');
	await expect(badge(page)).toHaveAttribute('title', 'Not checked or ranked');
	await expect(page.getByTestId('review-run-meta')).toContainText('Posters: 9 · Designs: 6');

	// The design with three variants counts them; no card has a place, a score, or a mark.
	await expect(cards(page).first().getByTestId('variant-count')).toContainText('3');
	const main = page.locator('main');
	for (const words of [/Score/, /Top pick/, /#\d/, /Text profile/, /Dislike/, /Reject/, /\bRanked/])
		await expect(main.getByText(words)).toHaveCount(0);
	await expect(page.getByRole('tab')).toHaveCount(0);
	// The source is said once, in the preview, never under a card.
	await expect(cards(page).getByText(/Source:|Creator:/)).toHaveCount(0);
	await expect(page.getByTestId('boxes-toggle')).toHaveCount(0);
	await expect(page.getByTestId('evidence')).toHaveCount(0);
	expect(evidence).toBe(0);

	// The preview opens on the first poster, with its source and its size there.
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview');
	await expect(preview(page).getByTestId('preview-source')).toHaveText('Source: TMDB');
	await expect(page.getByTestId('preview-size')).toHaveText('Size: 2000 × 3000');
	await expect(page.getByRole('button', { name: 'Rerun' })).toBeVisible();
	await expect(page.getByTestId('see-variants')).toHaveText('View variants (3)');
});

test('The source filter dims the designs with no poster from it', async ({ page }) => {
	await page.goto('/review/18');
	await expect(page.getByTestId('source-tmdb')).toContainText('5');
	await page.getByTestId('source-mediux').click();
	await expect(page.locator('[data-testid="design-card"][data-dimmed]')).toHaveCount(3);
	await page.getByTestId('source-all').click();
	await expect(page.locator('[data-testid="design-card"][data-dimmed]')).toHaveCount(0);
});

test('A lone poster is previewed, and its large copy is fetched then, once', async ({ page }) => {
	const asked = largeAsked(page);
	const release = await holdPosts(page, '**/candidates/1804/large');
	await page.goto('/review/18');
	await expect(cards(page)).toHaveCount(6);
	expect(asked).toEqual([]);

	await page.getByRole('button', { name: 'Preview design 2' }).click();
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1804');
	// The 500 px file stands in until the copy is there.
	await expect(previewed(page)).toHaveAttribute('src', /1804\/image$/);
	release();
	await expect(previewed(page)).toHaveAttribute('src', /1804\/image\/large$/);

	await page.getByTestId('preview-zoom').click();
	await expect(page.getByTestId('lightbox-caption')).toHaveText('Design 2 · 1000 × 1500 px');
	await page.keyboard.press('Escape');
	await page.getByRole('button', { name: 'Preview design 4' }).click();
	await page.getByRole('button', { name: 'Preview design 2' }).click();
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1804');
	expect(asked).toEqual([1804, 1807]);
});

test('A large copy that cannot be fetched says why, and is asked for again', async ({ page }) => {
	let refuse = true;
	await page.route('**/candidates/1804/large', (route) =>
		refuse
			? route.fulfill({
					status: 409,
					json: { detail: 'Large copy not fetched: The source did not send the poster' }
				})
			: route.continue()
	);
	await page.goto('/review/18');
	await page.getByRole('button', { name: 'Preview design 2' }).click();
	const why = 'Large copy not fetched: The source did not send the poster';
	await expect(preview(page).getByText(why)).toBeVisible();
	await expect(previewed(page)).toHaveAttribute('src', /1804\/image$/);
	refuse = false;
	await preview(page).getByRole('button', { name: 'Try again' }).click();
	await expect(previewed(page)).toHaveAttribute('src', /1804\/image\/large$/);
	await expect(preview(page).getByText(why)).toHaveCount(0);
});

test('A card’s magnifier opens its design large, each variant fetched as it is seen', async ({
	page
}) => {
	const asked = largeAsked(page);
	await page.goto('/review/18');
	await cards(page).nth(2).hover();
	await page.getByRole('button', { name: 'Zoom design 3' }).click();
	const caption = page.getByTestId('lightbox-caption');
	await expect(caption).toHaveText('Design 3 · Variant 1 of 2 · 1000 × 1500 px');
	await page.keyboard.press('ArrowRight');
	await expect(caption).toHaveText('Design 3 · Variant 2 of 2 · 1000 × 1500 px');
	expect(asked).toEqual([1805, 1806]);
	// Looking is not choosing: the preview is as it was.
	await page.keyboard.press('Escape');
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1801');
});

test('A design with variants opens as a gallery to choose from', async ({ page }) => {
	await page.goto('/review/18');
	await page.getByRole('button', { name: 'View variants of design 1' }).click();
	const popup = page.getByTestId('design-dialog');
	await expect(popup.getByTestId('variant')).toHaveCount(3);
	for (const words of [/Score/, /#\d/, /Dislike/, /Detected text/])
		await expect(popup.getByText(words)).toHaveCount(0);
	await expect(popup.getByTestId('variant').getByText(/Source:|Creator:/)).toHaveCount(0);
	// Each variant with its size at the source, not that of the small copy shown.
	await expect(popup.getByTestId('design-size')).toHaveText('Size: 2000 × 3000');
	await expect(popup.getByTestId('poster-resolution')).toHaveCount(0);
	await popup.getByRole('button', { name: 'Select variant 2' }).click();
	await expect(popup.getByTestId('design-size')).toHaveText('Size: 1000 × 1500');
	await popup.getByRole('button', { name: 'Select variant 3' }).click();
	await expect(popup.getByTestId('design-source')).toHaveText('Source: Mediux · Creator: sexten');
	await popup.getByTestId('select-variant').click();
	await expect(popup).toHaveCount(0);
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1803');
	// The card now shows the variant that was picked.
	await expect(cards(page).first()).toHaveAttribute('data-candidate', '1803');

	await page.getByTestId('see-variants').click();
	await page.getByTestId('use-this-one').click();
	const confirm = page.getByRole('dialog', { name: 'Replace your poster?' });
	await confirm.getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('Poster chosen');
	expect(await receivedBodies('/api/runs/18/feedback')).toMatchObject([
		{ action: 'select', candidate_id: 1803 }
	]);
});

test('Using a poster deploys it, makes it a liked training poster, and can be undone', async ({
	page
}) => {
	await page.goto('/review/18');
	await page.getByRole('button', { name: 'Preview design 2' }).click();
	await page.getByTestId('use-poster').click();
	const confirm = page.getByRole('dialog', { name: 'Replace your poster?' });
	await confirm.getByRole('button', { name: 'Use this poster' }).click();
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Poster chosen');
	await expect(result.getByTestId('deploy-job')).toContainText('Deploy job');
	await expect(result.getByTestId('rebuild-job')).toContainText('Taste rebuild');
	await expect(result.getByTestId('exemplar-changes')).toContainText(
		'Chosen poster · Liked · Weight: 1.00'
	);
	const [body] = await receivedBodies('/api/runs/18/feedback');
	expect(Object.keys(body!).sort()).toEqual(['action', 'candidate_id', 'idempotency_key']);

	await result.getByRole('button', { name: 'Undo' }).click();
	const undone = page.getByTestId('undo-result');
	await expect(undone).toContainText('Undone');
	await expect(undone).toContainText('Taste rebuild');
	await expect(undone.getByTestId('exemplar-changes')).toContainText('Removed');
	await page.goto('/review');
	await expect(page.getByTestId('review-row').filter({ hasText: 'Film 09' })).toHaveCount(1);
});

test('Dismiss asks, takes the run off the list, and can be undone', async ({ page }) => {
	await page.goto('/review/18');
	await page.getByTestId('dismiss-run').click();
	const confirm = page.getByRole('dialog', { name: 'Dismiss this run?' });
	await expect(confirm).toContainText('The deployed poster stays.');
	await confirm.getByRole('button', { name: 'Dismiss' }).click();
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Dismissed');
	await expect(result).toContainText('Current poster: Unchanged');
	await expect(result).not.toContainText('profile');
	expect(await receivedBodies('/api/runs/18/feedback')).toMatchObject([{ action: 'dismiss' }]);

	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await page.goto('/review/18');
	await page.getByTestId('run-events').getByRole('button', { name: /Undo/ }).click();
	await expect(page.getByText(/^Answer \d+: Undone/)).toBeVisible();
	await expect(page.getByRole('link', { name: 'View poster history' })).toHaveCount(0);
	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(5);
});

test('The keys step through the designs and use the one previewed', async ({ page }) => {
	await page.goto('/review/18');
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1801');
	await page.keyboard.press('ArrowRight');
	await expect(previewed(page)).toHaveAttribute('data-candidate', '1804');
	await page.keyboard.press('Enter');
	await expect(page.getByRole('dialog', { name: 'Replace your poster?' })).toBeVisible();
});

test('Every control of the run page is reached by Tab, in the order it is seen', async ({
	page
}) => {
	await page.goto('/review/18');
	await expect(cards(page)).toHaveCount(6);
	await page.getByRole('button', { name: 'Rerun' }).focus();
	const names: string[] = [];
	for (let n = 0; n < 14; n += 1) {
		await page.keyboard.press('Tab');
		names.push(
			await page.evaluate(() => {
				const at = document.activeElement!;
				return at.getAttribute('aria-label') ?? at.textContent!.trim();
			})
		);
	}
	expect(names.slice(0, 5)).toEqual([
		'Keyboard shortcuts',
		'Zoom previewed poster',
		'Use this poster',
		'View variants (3)',
		'Dismiss'
	]);
	expect(names.slice(9)).toEqual([
		'View variants of design 1',
		'Zoom design 1',
		'Preview design 2',
		'Zoom design 2',
		'View variants of design 3'
	]);
});

test('A run with no posters can only be dismissed', async ({ page }) => {
	await answers(page, /\/api\/runs\/18$/, (run) => {
		run.candidates = [];
		run.counts = { posters: 0, designs: 0 };
	});
	await page.goto('/review/18');
	await expect(page.getByText('No posters', { exact: true })).toBeVisible();
	await expect(page.getByTestId('read-only')).toHaveCount(0);
	await expect(page.getByTestId('use-poster')).toHaveCount(0);
	await expect(page.getByTestId('dismiss-run')).toBeEnabled();
});

test('The Review list marks an unranked run and puts no words under its designs', async ({
	page
}) => {
	await page.goto('/review');
	const card = page.getByTestId('review-row').filter({ hasText: 'Film 09' });
	await expect(card.getByTestId('unranked-badge')).toHaveText('Unranked');
	await expect(card.getByTestId('queue-meta')).toHaveText('Designs: 6 · Posters: 9');
	await expect(card.getByTestId('queue-current')).toContainText('Current');
	await expect(card.getByTestId('queue-design')).toHaveCount(6);
	await expect(card.getByTestId('queue-design').locator('figcaption')).toHaveCount(0);
	// A ranked run's card is as it was.
	const ranked = page.getByTestId('review-row').filter({ hasText: 'Film 05' });
	await expect(ranked.getByTestId('unranked-badge')).toHaveCount(0);
	await expect(ranked.getByTestId('queue-design').first()).toContainText('Top pick');

	await page.getByRole('button', { name: 'Gallery' }).click();
	const tile = page.getByTestId('review-tile').filter({ hasText: 'Film 09' });
	await expect(tile.getByTestId('unranked-badge')).toBeVisible();
	await expect(tile.getByTestId('tile-counts')).toContainText('Posters: 9');
	await expect(tile.locator('img')).toHaveAttribute('src', /1801\/image$/);
});

test('The movie page marks an unranked poster, its deployment, and its latest run', async ({
	page
}) => {
	await page.goto('/movies/10');
	const about = page.locator('.poster');
	await expect(about.getByTestId('poster-source')).toHaveText('Source: Mediux · Creator: sexten');
	await expect(about.getByTestId('unranked-badge')).toBeVisible();
	const run = page.getByTestId('run-meta');
	await expect(run.getByTestId('unranked-badge')).toBeVisible();
	await expect(run).toContainText('Run time: 20 s · Posters: 2 · Designs: 2');
	await expect(page.getByTestId('design-row').getByTestId('design-card')).toHaveCount(2);
	await expect(page.getByTestId('design-row')).not.toContainText('Score');
	const history = page.getByTestId('poster-history').getByRole('listitem');
	await expect(history).toContainText('Deployed: Chosen poster');
	await expect(history.getByTestId('unranked-badge')).toBeVisible();

	// The run awaits an answer, but the poster in the folder did not come from one.
	await page.goto('/movies/9');
	await expect(page.getByTestId('run-meta').getByTestId('unranked-badge')).toBeVisible();
	await expect(badge(page)).toHaveCount(1);
});

test('Activity gives an unranked run’s posters and designs, and the stages it ran', async ({
	page
}) => {
	await page.goto('/activity');
	const row = page.getByRole('row').filter({ hasText: 'Film 09' });
	await expect(row).toContainText('Posters: 9 · Designs: 6');
	await row.getByRole('link', { name: /^Job/ }).click();
	await expect(page.getByTestId('stage-bar')).toContainText('Designs');
	await expect(page.getByTestId('stage-bar')).not.toContainText('Reading text');
});

test('The run type is saved, and turns the deploy policy’s row off while unranked', async ({
	page
}) => {
	await resetBackend();
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-ranked')).toBeChecked();
	await expect(page.getByTestId('policy-missing')).toBeEnabled();
	await page.getByText('Unranked', { exact: true }).click();
	await expect(page.getByTestId('policy-line')).toHaveText(
		'Not used: Unranked runs have no top pick'
	);
	await expect(page.getByTestId('policy-missing')).toBeDisabled();
	await page.getByRole('button', { name: 'About run types' }).focus();
	await expect(page.getByRole('tooltip').filter({ hasText: 'grouped by design' })).toBeVisible();
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	expect(await receivedBodies('/api/settings')).toEqual([{ run_type: 'unranked' }]);

	await page.reload();
	await expect(page.getByTestId('run-type-unranked')).toBeChecked();
	await page.getByText('Ranked', { exact: true }).click();
	await expect(page.getByTestId('policy-line')).toHaveText(
		'Posters written: Only after an answer in Review'
	);
});

test('Without a taste profile an unranked run starts', async ({ page }) => {
	await resetBackend({ unranked: true, profile: 'none' });
	await page.goto('/movies/2');
	await page.getByRole('button', { name: 'Run', exact: true }).click();
	await expect(page.getByTestId('run-job')).toBeVisible();
	await expect(page.getByTestId('no-profile-dialog')).toHaveCount(0);
});

for (const width of [1440, 800, 390]) {
	test(`Everything about an unranked run fits at ${width} px`, async ({ page }) => {
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await page.setViewportSize({ width, height: 844 });
		for (const path of ['/review', '/review/18', '/movies/10', '/settings?tab=automation']) {
			await page.goto(path);
			await expect(
				path.startsWith('/settings') ? page.getByTestId('run-type') : badge(page).first()
			).toBeVisible();
			await fits(page, page.locator('main'));
		}
		await page.goto('/review/18');
		await page.getByRole('button', { name: 'View variants of design 1' }).click();
		await whole(page, page.getByTestId('design-dialog'), page.getByTestId('use-this-one'));
	});
}

for (const theme of ['dark', 'light'] as const) {
	test(`An unranked run's screens pass the axe check in the ${theme} theme`, async ({ page }) => {
		await page.emulateMedia({ reducedMotion: 'reduce' });
		// Saved, so every page opens in it.
		if (theme === 'light') await page.getByTestId('theme-toggle').click();
		await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
		await page.goto('/review');
		await expect(page.getByTestId('review-row')).toHaveCount(5);
		await passes(page, 'the list');
		await page.getByRole('button', { name: 'Gallery' }).click();
		await expect(badge(page)).toBeVisible();
		await passes(page, 'the gallery');
		await page.goto('/review/18');
		await expect(cards(page)).toHaveCount(6);
		await passes(page, 'the run');
		await page.getByRole('button', { name: 'View variants of design 1' }).click();
		await passes(page, 'a design');
		await page.getByTestId('design-dialog').getByTestId('zoom').click();
		await expect(page.getByTestId('lightbox-image')).toBeVisible();
		await passes(page, 'a poster large');
		await page.goto('/movies/10');
		await expect(page.getByTestId('design-row')).toBeVisible();
		await passes(page, 'the movie');
		await page.goto('/settings?tab=automation');
		await expect(page.getByTestId('policy-line')).toHaveText(/^Not used/);
		await passes(page, 'the settings');
	});
}
