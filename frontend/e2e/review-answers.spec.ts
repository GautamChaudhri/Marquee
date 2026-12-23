import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

// An answer and the run it was made on: what stays, what is read again, and what is left out
// when another run is open by the time a reply comes. Run 12 is Film 05's, run 13 the next.

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

/** Hold every POST to `url` until the returned function is called; it may then fail. */
async function holdPosts(page: Page, url: string, status?: number) {
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route(url, async (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		await held;
		if (status) await route.fulfill({ status, json: { detail: 'No answer' } });
		else await route.continue();
	});
	return release;
}

async function usePoster(page: Page) {
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
}

const answer = (page: Page) => page.getByTestId('answer-result');
const failed = (page: Page) => page.getByRole('alert').filter({ hasText: 'Not recorded:' });

for (const status of [undefined, 503]) {
	test(`a reply that comes on the next run is left out (${status ?? 'recorded'})`, async ({
		page
	}) => {
		const release = await holdPosts(page, '**/api/runs/12/feedback', status);
		await page.goto('/review/12');
		await usePoster(page);
		await expect(page.getByTestId('use-poster')).toBeDisabled();
		await page.keyboard.press('n');
		await expect(page).toHaveURL(/\/review\/13$/);
		// Run 13 is not waiting for run 12's answer.
		await expect(page.getByTestId('use-poster')).toBeEnabled();
		const reply = page.waitForResponse(
			(r) => r.url().endsWith('/runs/12/feedback') && r.request().method() === 'POST'
		);
		release();
		await (await reply).finished();
		// Time for the page to have shown it.
		await page.waitForTimeout(300);
		await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
		await expect(answer(page)).toHaveCount(0);
		await expect(failed(page)).toHaveCount(0);
		expect(await receivedBodies('/api/runs/13/feedback')).toEqual([]);
	});
}

test('an undo that ends on the next run is left out', async ({ page }) => {
	await page.goto('/review/12');
	await usePoster(page);
	await expect(answer(page)).toBeVisible();
	const release = await holdPosts(page, '**/api/feedback/*/revoke', 503);
	await page.getByTestId('run-events').getByRole('button', { name: 'Undo' }).click();
	await page.keyboard.press('n');
	await expect(page).toHaveURL(/\/review\/13$/);
	await expect(page.getByTestId('use-poster')).toBeEnabled();
	const reply = page.waitForResponse('**/api/feedback/*/revoke');
	release();
	await (await reply).finished();
	// Time for the page to have said something about it, and one look: a message fades by itself.
	await page.waitForTimeout(300);
	expect(await page.getByText(/Not undone/).count()).toBe(0);
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
});

test('Rerun queues the movie it was pressed for', async ({ page }) => {
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/api/taste', async (route) => {
		await held;
		await route.continue();
	});
	const queued = page.waitForRequest(
		(r) => r.method() === 'POST' && /\/movies\/\d+\/run$/.test(r.url())
	);
	await page.getByTestId('rerun-movie').click();
	await page.keyboard.press('n');
	await expect(page).toHaveURL(/\/review\/13$/);
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	release();
	expect((await queued).url()).toMatch(/\/movies\/5\/run$/);
	// The run opened meanwhile is not left for the list.
	await expect(page.getByTestId('rerun-movie')).toBeEnabled();
	await expect(page).toHaveURL(/\/review\/13$/);
});

test('once the first poster is deployed, the next one replaces it', async ({ page }) => {
	await resetBackend({ hold: true });
	// The movie has no poster until its deploy job has ended.
	let deployed = false;
	await page.route('**/api/movies/5', async (route) => {
		const response = await route.fetch();
		const json = await response.json();
		if (deployed) json.poster.origin = json.poster_origin = 'marquee';
		else json.poster = json.poster_origin = null;
		await route.fulfill({ response, json });
	});
	await page.route(/\/api\/jobs\/\d+$/, async (route) => {
		const response = await route.fetch();
		const json = await response.json();
		if (deployed) json.state = 'succeeded';
		await route.fulfill({ response, json });
	});
	await page.goto('/review/12');
	const save = async () => {
		await page.getByRole('button', { name: 'Move design 1 down' }).click();
		await page.getByRole('button', { name: 'Move design 2 up' }).click();
		await page.getByRole('button', { name: 'Move design 3 up' }).click();
		await page.getByTestId('save-ranking').click();
	};
	await expect(page.getByTestId('preview-deployed')).toHaveCount(0);
	await save();
	// Nothing to replace, nothing disliked, and #1 chosen: it still says what it does.
	await page.getByTestId('use-poster').click();
	const dialog = page.getByRole('dialog', { name: 'Use this poster and the saved ranking?' });
	await expect(dialog.locator('p')).toHaveText('Deploys the selected poster to the movie folder.');
	await dialog.getByRole('button', { name: 'Use this poster' }).click();
	await expect(answer(page)).toBeVisible();
	await expect(page.getByTestId('preview-deployed')).toHaveCount(0);

	deployed = true;
	await expect(page.getByTestId('preview-deployed')).toContainText(
		'Current poster · Origin: Marquee'
	);
	await page.getByTestId('save-ranking').click();
	await page.getByTestId('use-poster').click();
	await expect(dialog).toContainText(
		'Replaces the current poster with the selected poster. The current poster is backed up first.'
	);
});

test('Edit takes a failed ranking back, and leaves the page where it is', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 600 });
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.goto('/review/12');
	await usePoster(page);
	await expect(answer(page)).toBeInViewport();
	await page.getByRole('button', { name: 'Move design 2 up' }).click();
	await page.getByTestId('save-ranking').click();
	await failNext('/api/runs/12/feedback', 503);
	await usePoster(page);
	await expect(failed(page).getByRole('button', { name: 'Try again' })).toBeInViewport();

	// Down among the posters, with the result cut off above.
	const last = page.getByTestId('order-list').getByTestId('review-card').last();
	await last.getByRole('button', { name: /^Dislike / }).scrollIntoViewIfNeeded();
	await page.evaluate(() => {
		const top = document.querySelector('[data-testid="ranking-saved"]')!.getBoundingClientRect();
		window.scrollBy(0, top.top - 80);
	});
	const line = page.getByTestId('ranking-line');
	const before = (await line.boundingBox())!.y;
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(failed(page)).toHaveCount(0);
	await expect(page.getByTestId('save-ranking')).toBeVisible();
	// Two frames: a scroll that followed the press would have been made.
	await page.evaluate(
		() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))
	);
	expect(Math.abs((await line.boundingBox())!.y - before)).toBeLessThan(12);
});

test('a re-sort takes a failed answer back', async ({ page }) => {
	await page.goto('/review/12');
	await failNext('/api/runs/12/feedback', 503);
	await usePoster(page);
	await expect(failed(page)).toBeVisible();
	await page.getByTestId('movie-text-button').click();
	const popup = page.getByTestId('movie-text');
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(failed(page)).toHaveCount(0);
});

test('View variants on the Rejected tab opens a popup that has the focus', async ({ page }) => {
	await page.goto('/review/12?tab=rejected');
	await expect(page.getByTestId('rejected-panel')).toBeVisible();
	await page.getByTestId('see-variants').click();
	const popup = page.getByTestId('design-dialog');
	await expect(popup).toBeVisible();
	expect(await popup.evaluate((el) => el.contains(document.activeElement))).toBe(true);
	await expect(page.getByTestId('ranked-panel')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);
});

test('until the movie is read, using a poster asks first', async ({ page }) => {
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/api/movies/5', async (route) => {
		await held;
		await route.continue();
	});
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await expect(page.getByRole('dialog', { name: 'Replace your poster?' })).toBeVisible();
	release();
	expect(await receivedBodies('/api/runs/12/feedback')).toEqual([]);
});
