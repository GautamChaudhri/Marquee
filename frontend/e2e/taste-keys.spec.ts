import type { Page } from '@playwright/test';
import { answers } from './checks';
import { expect, test } from './fixtures';
import { failNext, resetBackend, signIn } from './helpers';

// Taste, the taste map, and a blind evaluation by keyboard: where the focus goes, what a held
// key does, and the order Tab follows.

/** Press a key and keep it down: every call after the first is a repeat. */
async function hold(page: Page, key: string, repeats: number) {
	for (let i = 0; i <= repeats; i++) await page.keyboard.down(key);
	await page.keyboard.up(key);
}

/** The words of what has the focus. */
const focused = (page: Page) =>
	page.evaluate(() => {
		const el = document.activeElement as HTMLElement;
		const label = el.getAttribute('aria-label') ?? el.closest('label')?.innerText;
		return (label ?? (el.innerText || el.id)).split('\n')[0]!.trim();
	});

async function find(page: Page, title: string) {
	await page.getByTestId('find-poster').fill(title);
	await page.getByTestId('find-poster').press('Enter');
	await expect(page.getByTestId('detail-title')).toHaveText(title);
}

test('a popup takes the focus and gives it back, and so does its confirmation', async ({
	page
}) => {
	await resetBackend({ evaluations: 'finished' });
	await signIn(page);
	await page.goto('/taste');
	const card = page.getByTestId('evaluation-card');
	for (const [opener, testid] of [
		[card.getByRole('button', { name: 'Details' }), 'evaluation-dialog'],
		[page.getByRole('button', { name: /^All training/ }), 'posters-dialog']
	] as const) {
		await opener.focus();
		await page.keyboard.press('Enter');
		const popup = page.getByTestId(testid);
		await expect(popup).toBeVisible();
		await expect.poll(() => popup.evaluate((el) => el.contains(document.activeElement))).toBe(true);
		await page.keyboard.press('Escape');
		await expect(popup).toHaveCount(0);
		await expect(opener).toBeFocused();
	}
	await page.goto('/taste/map');
	const details = page.getByRole('button', { name: 'Details' });
	await details.click();
	const popup = page.getByTestId('map-details-dialog');
	const rebuild = popup.getByRole('button', { name: 'Rebuild map' });
	await rebuild.click();
	const ask = page.getByRole('dialog', { name: 'Rebuild map?' });
	await expect.poll(() => ask.evaluate((el) => el.contains(document.activeElement))).toBe(true);
	await page.keyboard.press('Escape');
	await expect(ask).toHaveCount(0);
	await expect(rebuild).toBeFocused();
	await page.keyboard.press('Escape');
	await expect(details).toBeFocused();
});

test('a key held down presses a button once', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	// Four pages, each with the fake's one page of rows.
	let rows: unknown[] = [];
	await answers(page, '**/api/taste/evaluations/2/results*', (body) => {
		if (body.items.length > 0) rows = body.items;
		Object.assign(body, { items: rows, total: 200 });
	});
	await signIn(page);
	await page.goto('/taste/evaluations/2');
	const pager = page.getByRole('navigation', { name: 'Result pages' });
	const next = pager.getByRole('button', { name: 'Next' });
	await next.focus();
	await page.keyboard.down('Enter');
	await expect(pager).toContainText('Page 2 of 4');
	await expect(next).toBeEnabled();
	await next.focus();
	await page.keyboard.down('Enter');
	await page.waitForTimeout(300);
	await expect(pager).toContainText('Page 2 of 4');
	await page.keyboard.up('Enter');
	await next.press('Enter');
	await expect(pager).toContainText('Page 3 of 4');

	// A switch pressed twice would be back where it was.
	await page.goto('/taste/map');
	await page.getByRole('button', { name: '3D' }).click();
	const rotation = page.getByTestId('sway-switch');
	await expect(rotation).toHaveText('Rotation: On');
	await rotation.focus();
	await hold(page, 'Enter', 1);
	await expect(rotation).toHaveText('Rotation: Off');

	await page.goto('/taste');
	await page.getByRole('button', { name: /^All training/ }).click();
	const tile = page.getByTestId('posters-dialog').getByTestId('exemplar').nth(1);
	await tile.focus();
	await hold(page, 'Enter', 1);
	await expect(tile).toHaveAttribute('aria-pressed', 'true');
});

test('after a removal, a failed one, and an undo the focus stays by what was said', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/taste');
	await page.getByRole('button', { name: /^All training/ }).click();
	const popup = page.getByTestId('posters-dialog');
	await popup.getByTestId('exemplar').first().click();
	const remove = popup.getByTestId('stop-learning');
	const ask = page.getByRole('dialog', { name: 'Remove Heat from training posters?' });
	await failNext('/api/taste/exemplars/1/remove', 409);
	await remove.click();
	await ask.getByRole('button', { name: 'Remove from training' }).click();
	await expect(popup.getByText('Not removed: ')).toBeVisible();
	await expect(remove).toBeFocused();
	await remove.click();
	await ask.getByRole('button', { name: 'Remove from training' }).click();
	await expect(popup.getByTestId('removed-result')).toBeFocused();
	await page.keyboard.press('Escape');
	const row = page.getByTestId('recent-feedback').getByTestId('answer').first();
	await row.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByTestId('undo-note')).toBeFocused();
});

test('the search of the map: the matches by keyboard, and where the focus goes', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/taste/map');
	const field = page.getByRole('searchbox', { name: 'Search by title' });
	const list = page.getByTestId('find-match');
	await field.fill('Poster 001');
	await expect(list).toHaveCount(8);
	await page.keyboard.press('Escape');
	await expect(list).toHaveCount(0);
	await expect(page.getByTestId('map-canvas')).toHaveAttribute('data-selected', '');

	// From a row of the list, which goes with it.
	await field.fill('Poster 001');
	await list.nth(1).focus();
	await page.keyboard.press('Escape');
	await expect(list).toHaveCount(0);
	await expect(field).toBeFocused();

	await field.fill('Poster 0012');
	await expect(list).toHaveCount(1);
	await list.focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('detail-title')).toHaveText('Poster 0012');
	await expect(list).toHaveCount(0);
	await expect(field).toBeFocused();

	await field.fill('Poster 001');
	await expect(list).toHaveCount(8);
	await page.getByTestId('colour-by').focus();
	await expect(list).toHaveCount(0);

	await field.fill('no such title');
	await expect(page.getByTestId('find-none')).toHaveText('No matches');

	// The pressed row gives way to another poster's: the focus goes to that poster's name.
	await find(page, 'Poster 0012');
	await page.getByTestId('nearest').first().focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('detail-title')).not.toHaveText('Poster 0012');
	expect(
		await page.getByTestId('map-detail').evaluate((panel) => panel.contains(document.activeElement))
	).toBe(true);
});

test('Tab follows what is seen, left to right and down', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await signIn(page);
	await page.goto('/taste');
	await expect(page.getByTestId('figure-top-pick')).toBeVisible();
	await page.getByTestId('taste-status').getByRole('button', { name: 'Details' }).focus();
	const seen: string[] = [];
	for (let i = 0; i < 6; i++) {
		seen.push(await focused(page));
		await page.keyboard.press('Tab');
	}
	expect(seen).toEqual([
		'Details',
		'Rebuild profile',
		'Details',
		'Run blind evaluation',
		'Taste map',
		'All training posters: 59'
	]);

	await page.goto('/taste/map');
	await page.getByRole('button', { name: '3D' }).click();
	await page.getByRole('button', { name: '2D' }).focus();
	const steps: string[] = [];
	for (let i = 0; i < 7; i++) {
		steps.push(
			await page.evaluate(() => {
				const el = document.activeElement as HTMLElement;
				return el.dataset.testid ?? (el.innerText.trim() || el.tagName);
			})
		);
		await page.keyboard.press('Tab');
	}
	expect(steps).toEqual([
		'2D',
		'3D',
		'colour-by',
		'find-poster',
		'sway-switch',
		'Reset view',
		'CANVAS'
	]);
});

test('Run blind evaluation has the focus again after its popup, and so has a failed Undo', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await page.goto('/taste');
	const run = page.getByRole('button', { name: 'Run blind evaluation' });
	// Slow enough that the browser takes the focus from the button while it is disabled.
	let ready = true;
	const status = await page.request.get('/api/taste').then((r) => r.json());
	await expect(page.getByTestId('taste-status')).toContainText('Taste profile 2');
	await page.route('**/api/taste', async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 300));
		await route.fulfill({ json: { ...status, profile_ready: ready } });
	});
	const ask = page.getByRole('dialog', { name: 'Run blind evaluation?' });
	await run.focus();
	await page.keyboard.press('Enter');
	await expect(ask).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(ask).toHaveCount(0);
	await expect(run).toBeFocused();

	ready = false;
	await page.keyboard.press('Enter');
	const none = page.getByTestId('no-profile-dialog');
	await expect(none).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(none).toHaveCount(0);
	await expect(run).toBeFocused();

	await failNext('/api/feedback/1/revoke', 409);
	await page.route('**/api/feedback/1/revoke', async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 300));
		await route.continue();
	});
	const undo = page.getByTestId('recent-feedback').getByRole('button', { name: 'Undo' });
	await undo.focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('answers-section').getByText('Not undone: ')).toBeVisible();
	await expect(undo).toBeFocused();
});
