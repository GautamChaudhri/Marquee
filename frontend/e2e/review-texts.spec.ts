import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// What the Review pages say in the states the other specs do not come to. Where the fake
// backend never answers that way, its answer is changed on the way to the page.

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

/** Pass an answer of the API on with some of it changed. */
async function answers(
	page: Page,
	url: string,
	// eslint-disable-next-line @typescript-eslint/no-explicit-any
	change: (body: any) => void,
	status?: number
) {
	await page.route(url, async (route) => {
		const response = await route.fetch();
		const json = await response.json();
		change(json);
		await route.fulfill({ response, json, status: status ?? response.status() });
	});
}

async function keepTopPick(page: Page) {
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
}

test('the keyboard help names each key', async ({ page }) => {
	await page.goto('/review/12');
	await page.getByRole('button', { name: 'Keyboard shortcuts' }).click();
	const help = page.getByRole('region', { name: 'Keyboard shortcuts' });
	await expect(help.locator('span')).toHaveText([
		'←/→ Previous or next design',
		'Space Zoom',
		'Enter Use this poster',
		'n/p Next or previous run',
		'? Show or hide shortcuts'
	]);
});

test('a card and the score say what they mean on hover', async ({ page }) => {
	await page.goto('/review/12');
	const first = page.getByTestId('order-list').getByTestId('review-card').first();
	await expect(first.getByTitle('Position in your ranking')).toHaveText('#1');
	await expect(first.getByRole('button', { name: 'View variants of design 1' })).toBeVisible();
	const score = page.getByTestId('preview-score');
	for (const [label, about] of [
		['Taste', 'Similarity to the posters you liked'],
		['Appearance', 'Aesthetic, title color, sharpness, file quality, and resolution'],
		['Content', 'Faces and minimal extra text'],
		['Metadata', 'TMDB rating, official artwork, and language']
	] as const)
		await expect(score.getByTitle(about, { exact: true })).toHaveText(label);
	// Each part of the bar says its share.
	await expect(score.getByTitle('Taste: 0.37', { exact: true })).toBeVisible();
	// Design 3's first variant has a learned part as well.
	await page
		.getByTestId('order-list')
		.getByTestId('review-card')
		.nth(2)
		.getByTestId('open-design')
		.click();
	await expect(
		page.getByTestId('design-scores').getByTitle('Correction learned from your answers')
	).toBeVisible();
	const popup = page.getByTestId('design-dialog');
	await popup.getByRole('button', { name: 'Zoom variant 2' }).click();
	await expect(page.getByTestId('lightbox-image')).toHaveAttribute('alt', 'Design 3, variant 2');
	// Beside the poster is a way out too, by the name of what it does.
	await expect(
		page.getByTestId('lightbox').getByRole('button', { name: 'Close', exact: true })
	).toHaveCount(2);
});

test('a disliked design that was never downloaded keeps the ranking from being saved', async ({
	page
}) => {
	await page.goto('/review/12');
	// Its button is off; the handle still takes it there.
	await page
		.getByTestId('order-list')
		.locator('[data-key="s4"]')
		.getByTitle('Drag to reorder or dislike')
		.focus();
	for (const key of ['Space', 'Tab', 'Space']) await page.keyboard.press(key);
	await expect(page.getByTestId('hate-pile').getByTestId('review-card')).toHaveCount(1);
	const why = "A disliked design's file was not downloaded. Return it to the ranking.";
	await expect(page.getByTestId('ranking-problem')).toHaveText(why);
	await expect(page.getByTestId('save-ranking')).toHaveAttribute('title', why);
	await expect(page.getByTestId('save-ranking')).toBeDisabled();
});

test('with every design disliked, Save ranking says one must stay', async ({ page }) => {
	await page.goto('/review/13');
	const order = page.getByTestId('order-list').getByTestId('review-card');
	await expect(order).toHaveCount(3);
	for (let left = 3; left > 0; left--) {
		await page.getByRole('button', { name: 'Dislike design 1', exact: true }).click();
		await expect(order).toHaveCount(left - 1);
	}
	await expect(page.getByTestId('save-ranking')).toHaveAttribute(
		'title',
		'At least one design must stay in the ranking.'
	);
});

test('a poster Marquee wrote, and a source that was skipped, are named', async ({ page }) => {
	await answers(page, '**/api/movies/5', (movie) => (movie.poster.origin = 'marquee'));
	await answers(page, '**/api/runs/12', (run) => {
		run.providers = { fanart: { state: 'skipped', reason: 'No project key' } };
	});
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-deployed')).toHaveText(
		/Current poster · Origin: Marquee$/
	);
	await expect(page.getByTestId('source-left-out')).toHaveText(
		'fanart.tv: Skipped (No project key)'
	);
});

test('a poster that does not load says so', async ({ page }) => {
	await page.route('**/api/movies/5/poster*', (route) => route.fulfill({ status: 404 }));
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-deployed')).toContainText('Poster not loaded');
});

test('a run with nothing rejected says so, and by source', async ({ page }) => {
	await page.goto('/review/10?tab=rejected');
	await expect(page.getByTestId('rejected-panel')).toHaveText('No rejected posters');
	await answers(page, '**/api/runs/12', (run) => {
		const ranked = run.candidates.filter((c: { group: string }) => c.group === 'ranked');
		ranked[0].provider = 'fanart';
	});
	await page.goto('/review/12?tab=rejected');
	await page.getByTestId('source-fanart').click();
	await expect(page.getByTestId('rejected-panel')).toHaveText('No rejected posters from fanart.tv');
});

test('a movie with no completed run is read-only', async ({ page }) => {
	await page.route(/\/api\/runs\?/, (route) =>
		route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 1 } })
	);
	await page.goto('/review/12');
	await expect(page.getByTestId('read-only')).toHaveText('Read-only: No completed run');
});

test('an answer sent before, and one that deployed nothing, say so', async ({ page }) => {
	await answers(
		page,
		'**/api/runs/12/feedback',
		(body) => {
			if (!body.event) return;
			body.jobs.deploy = null;
			body.deploy_note = 'not deployed: the movie has no folder';
		},
		200
	);
	await page.goto('/review/12');
	await keepTopPick(page);
	const result = page.getByRole('region', { name: 'Answer result' });
	await expect(result).toContainText('Answer 1 recorded · Top pick kept');
	await expect(result).toContainText('Already recorded · No change');
	await expect(page.getByTestId('answer-folder')).toHaveText(
		'Not deployed: the movie has no folder'
	);
});

test('all designs disliked is among the previous answers', async ({ page }) => {
	await page.goto('/review/13');
	await page.getByRole('button', { name: 'Dislike all' }).click();
	await page.getByRole('dialog').getByRole('button', { name: 'Dislike all' }).click();
	const before = page.getByRole('region', { name: 'Previous answers' });
	await expect(before.getByTestId('run-events')).toContainText('All designs disliked');
});

test('a run with no posters at all previews none', async ({ page }) => {
	await answers(page, '**/api/runs/12', (run) => (run.candidates = []));
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-no-file')).toHaveText('No poster');
	await expect(page.getByTestId('preview-poster').getByRole('img')).toHaveCount(0);
});

test('a read-only grid names its figures, and a poster with no file', async ({ page }) => {
	await answers(page, '**/api/runs/20', (run) => {
		const second = run.candidates.find((c: { rank: number }) => c.rank === 2);
		Object.assign(second, { image_url: null, large_image_url: null, stack: '2A' });
	});
	await page.goto('/review/20');
	const grid = page.getByTestId('ranked-panel');
	await expect(grid.getByTitle('Score', { exact: true }).first()).toHaveText(/^0\.\d+$/);
	await expect(grid.getByTitle('Design', { exact: true }).filter({ hasText: '2A' })).toBeVisible();
	await expect(grid.getByRole('button', { name: 'Preview poster ranked 2' })).toContainText(
		'File not downloaded'
	);
});
