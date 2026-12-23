import type { Page } from '@playwright/test';
import { answers, holdPosts } from './checks';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

// Requests and their answers on Taste, the taste map, and a blind evaluation: nothing is asked
// twice, an answer that comes after the page has moved on is left out, and a message about a
// failure goes once what it was about is gone.

/** Hold the next GET of `url` until the returned function is called, which waits for the page to
 *  have the answer; `change` may alter it on the way. Later ones pass. */
async function holdNext(
	page: Page,
	url: string,
	// eslint-disable-next-line @typescript-eslint/no-explicit-any
	change: (body: any) => void = () => {}
) {
	let go = () => {};
	const held = new Promise<void>((resolve) => (go = resolve));
	let done = () => {};
	const answered = new Promise<void>((resolve) => (done = resolve));
	let first = true;
	await page.route(url, async (route) => {
		if (route.request().method() !== 'GET' || !first) return route.fallback();
		first = false;
		const response = await route.fetch();
		const json = await response.json();
		change(json);
		await held;
		await route.fulfill({ response, json });
		done();
	});
	return async () => {
		go();
		await answered;
	};
}

/** Release a held POST after the page has left, and see nothing follow the job it queued. */
async function leftOut(page: Page, release: () => void, url: string) {
	const followed: string[] = [];
	await page
		.getByRole('navigation', { name: 'Main' })
		.getByRole('link', { name: 'Library' })
		.click({ force: true, noWaitAfter: true });
	await expect(page.getByTestId('library-grid')).toBeVisible();
	page.on('request', (r) => {
		if (/\/api\/jobs\/\d+$/.test(r.url())) followed.push(r.url());
	});
	const reply = page.waitForResponse(
		(r) => r.url().endsWith(url) && r.request().method() === 'POST'
	);
	release();
	expect((await reply).ok()).toBe(true);
	// Longer than a followed job waits between two reads.
	await page.waitForTimeout(2500);
	expect(followed).toEqual([]);
	expect(await page.locator('.toast').count()).toBe(0);
}

test('a rebuild answered after the page is left is not followed', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	const release = await holdPosts(page, '**/api/taste/rebuild');
	await page.goto('/taste');
	const button = page.getByRole('button', { name: 'Rebuild profile' });
	await button.click();
	await expect(button).toBeDisabled();
	await leftOut(page, release, '/api/taste/rebuild');
});

test('a map build answered after the page is left is not followed', async ({ page }) => {
	await resetBackend({ map: 'stale_idle' });
	await signIn(page);
	const release = await holdPosts(page, '**/api/taste/map');
	await page.goto('/taste/map');
	const button = page.getByTestId('map-stale').getByRole('button', { name: 'Rebuild map' });
	await button.click();
	await expect(button).toBeDisabled();
	await leftOut(page, release, '/api/taste/map');
});

test('an evaluation answered after the page is left is not followed', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	const release = await holdPosts(page, '**/api/taste/evaluations');
	await page.goto('/taste/map');
	await page.locator('main').getByRole('link', { name: 'Taste' }).click();
	await page.getByRole('button', { name: 'Run blind evaluation' }).click();
	const ask = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await ask.getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(ask).toContainText('Working…');
	// The confirmation covers the page while it waits; the browser's own Back does not wait.
	await page.goBack();
	await expect(page).toHaveURL('/taste/map');
	await leftOut(page, release, '/api/taste/evaluations');
});

test('a first build answered after the page is left is not followed', async ({ page }) => {
	await resetBackend({ profile: 'none', map: 'none' });
	await signIn(page);
	const release = await holdPosts(page, '**/api/taste/seed');
	await page.goto('/taste');
	const button = page.getByTestId('build-profile-start');
	await button.click();
	await expect(button).toBeDisabled();
	await leftOut(page, release, '/api/taste/seed');
});

test('a page that is left while it asks about the profile opens no popup elsewhere', async ({
	page
}) => {
	await resetBackend({ profile: 'none', map: 'none' });
	await signIn(page);
	await page.goto('/taste');
	await expect(page.getByTestId('build-profile-start')).toBeVisible();
	const release = await holdNext(page, '**/api/taste');
	await page.getByRole('button', { name: 'Run blind evaluation' }).click();
	await page
		.getByRole('navigation', { name: 'Main' })
		.getByRole('link', { name: 'Library' })
		.click();
	await expect(page.getByTestId('library-grid')).toBeVisible();
	await release();
	await page.waitForTimeout(300);
	expect(await page.getByRole('dialog').count()).toBe(0);
});

test('an older status that comes after a newer one is left out', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	for (const id of [12, 13]) {
		await page.goto(`/review/${id}`);
		await page.getByTestId('use-poster').click();
		await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
		await expect(page.getByTestId('answer-result')).toBeVisible();
	}
	await page.goto('/taste');
	const undo = page.getByTestId('recent-feedback').getByRole('button', { name: 'Undo' });
	await expect(undo).toHaveCount(2);
	const name = page.getByTestId('taste-status').getByText(/^Taste profile/);
	await expect(name).toHaveText('Taste profile 2');
	// Each undo reads the status again. The first read is held and tells of an older profile.
	const release = await holdNext(page, '**/api/taste', (body) => (body.profile.id = 1));
	await undo.first().click();
	await expect(undo).toHaveCount(1);
	const newer = page.waitForResponse((r) => r.url().endsWith('/api/taste'));
	await undo.click();
	await newer;
	await expect(undo).toHaveCount(0);
	await release();
	await page.waitForTimeout(300);
	await expect(name).toHaveText('Taste profile 2');
});

test('an answer that is undone cannot be undone again while the list is read', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await page.goto('/taste');
	const undo = page.getByTestId('recent-feedback').getByRole('button', { name: 'Undo' });
	await expect(undo).toBeEnabled();
	const release = await holdNext(page, '**/api/feedback?*');
	await undo.click();
	await expect(page.getByTestId('undo-note')).toContainText('Answer 1: Undone');
	await expect(undo).toBeDisabled();
	await release();
	await expect(undo).toHaveCount(0);
	await expect(page.getByTestId('undo-note')).toContainText('Answer 1: Undone');
});

test('another evaluation starts afresh, and an answer for the last one is left out', async ({
	page
}) => {
	await resetBackend({ evaluations: 'finished' });
	await signIn(page);
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/api/taste/evaluations/2/results?*outcome=ranked*', async (route) => {
		await held;
		await route.continue();
	});
	await page.goto('/taste/evaluations/2');
	const rows = page.getByTestId('evaluation-result');
	await expect(rows).toHaveCount(4);
	const outcome = page.getByLabel('Outcome');
	const reply = page.waitForResponse(/evaluations\/2\/results\?.*outcome=ranked/);
	await outcome.selectOption('ranked');
	// A link to another evaluation, followed as any link in the app is.
	await page.evaluate(() => {
		const link = Object.assign(document.createElement('a'), { href: '/taste/evaluations/1' });
		document.querySelector('main')!.append(link);
		link.click();
	});
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Blind evaluation 1');
	await expect(outcome).toHaveValue('');
	await expect(rows).toHaveCount(3);
	release();
	await (await reply).finished();
	await page.waitForTimeout(300);
	await expect(rows).toHaveCount(3);
	await expect(page.getByTestId('result-count')).toHaveText('Movies: 3');
	await expect(page.getByTestId('evaluation-facts')).toContainText('Movies: 3');
});

test('while one answer is being undone no other can be, and a failure goes with the next', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	for (const id of [12, 13]) {
		await page.goto(`/review/${id}`);
		await page.getByTestId('use-poster').click();
		await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
		await expect(page.getByTestId('answer-result')).toBeVisible();
	}
	await page.goto('/taste');
	const undo = page.getByTestId('recent-feedback').getByRole('button', { name: 'Undo' });
	await expect(undo).toHaveCount(2);
	await failNext('/api/feedback/2/revoke', 409);
	await undo.first().click();
	const failed = page.getByTestId('answers-section').getByText('Not undone: ');
	await expect(failed).toBeVisible();
	const release = await holdPosts(page, '**/api/feedback/2/revoke');
	await undo.first().click();
	await expect(failed).toHaveCount(0);
	await expect(undo.first()).toBeDisabled();
	await expect(undo.nth(1)).toBeDisabled();
	release();
	await expect(page.getByTestId('undo-note')).toContainText('Answer 2: Undone');
	await expect(undo).toHaveCount(1);
	await expect(undo).toBeEnabled();
});

test('what failed is said until it is asked again', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	await page.goto('/taste');
	const rebuild = page.getByRole('button', { name: 'Rebuild profile' });
	await failNext('/api/taste/rebuild', 503);
	await rebuild.click();
	const note = page.getByTestId('rebuild-note');
	await expect(note).toHaveText('Not queued: The fake failed this request on purpose.');
	await rebuild.click();
	await expect(note).toHaveCount(0);
	await expect(page.getByTestId('rebuild-job')).toBeVisible();

	const card = page.getByTestId('evaluation-card');
	await failNext('/api/taste/evaluations', 503);
	const ask = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await card.getByRole('button', { name: 'Run blind evaluation' }).click();
	await ask.getByRole('button', { name: 'Run blind evaluation' }).click();
	const failed = page.getByTestId('evaluation-note');
	await expect(failed).toHaveText('Not queued: The fake failed this request on purpose.');
	await card.getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(ask).toBeVisible();
	await expect(failed).toHaveCount(0);
	await ask.getByRole('button', { name: 'Cancel' }).click();
	// The first asked twice, the first time in vain, and the second once.
	expect(await receivedBodies('/api/taste/rebuild')).toHaveLength(2);
	expect(await receivedBodies('/api/taste/evaluations')).toHaveLength(1);
});

test('a job that cannot be read says so until it can', async ({ page }) => {
	await resetBackend({ hold: true });
	await signIn(page);
	let down = true;
	await page.route(/\/api\/jobs\/\d+$/, (route) =>
		down ? route.fulfill({ status: 503, json: { detail: 'No answer' } }) : route.fallback()
	);
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Rebuild profile' }).click();
	const note = page.getByTestId('rebuild-note');
	await expect(note).toHaveText('Failed to load: No answer.');
	down = false;
	await expect(note).toHaveCount(0, { timeout: 15_000 });
	await expect(page.getByTestId('rebuild-job')).toBeVisible();
});

test('the map says once why a build was refused, where it was asked', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/taste/map');
	await page.getByRole('button', { name: 'Details' }).click();
	const popup = page.getByTestId('map-details-dialog');
	const ask = page.getByRole('dialog', { name: 'Rebuild map?' });
	await failNext('/api/taste/map', 503);
	await popup.getByRole('button', { name: 'Rebuild map' }).click();
	await ask.getByRole('button', { name: 'Rebuild map' }).click();
	const note = page.getByTestId('map-note');
	await expect(note).toHaveCount(1);
	await expect(popup.getByTestId('map-note')).toHaveText(
		'Not queued: The fake failed this request on purpose.'
	);
	const release = await holdPosts(page, '**/api/taste/map');
	await popup.getByRole('button', { name: 'Rebuild map' }).click();
	const confirm = ask.getByRole('button', { name: /Rebuild map|Working/ });
	await confirm.click();
	await expect(confirm).toBeDisabled();
	await expect(note).toHaveCount(0);
	release();
	await expect(popup.getByTestId('map-rebuild-job')).toHaveText(/^Rebuild: .+ · Job \d+$/);
	await expect(popup.getByRole('button', { name: 'Rebuild map' })).toBeDisabled();
});

test('a map job that cannot be read says so on the page', async ({ page }) => {
	await resetBackend({ map: 'stale', hold: true });
	await answers(page, /\/api\/jobs\/\d+$/, () => {}, 503);
	await signIn(page);
	await page.goto('/taste/map');
	await expect(page.getByTestId('map-note')).toContainText('Failed to load: ');
});
