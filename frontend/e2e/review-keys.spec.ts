import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

// The run page's single-key shortcuts, and moving a design by keyboard. Run 12 (Film 05) shows
// six designs; the first, second, and third have variants.

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	await expect(caption(page)).toHaveText('Preview: Top pick');
});

const caption = (page: Page) => page.getByTestId('preview-caption');
const legend = (page: Page) => page.getByTestId('shortcuts-legend');

test('the shortcuts work while a button has the focus, each once', async ({ page }) => {
	const up = page.getByRole('button', { name: 'Move design 2 up' });
	await up.focus();
	await page.keyboard.press('ArrowRight');
	await expect(caption(page)).toHaveText('Preview: #2');
	await page.keyboard.press('ArrowRight');
	await expect(caption(page)).toHaveText('Preview: #3');
	await page.keyboard.press('ArrowLeft');
	await expect(caption(page)).toHaveText('Preview: #2');
	// A toggle pressed once is on: twice would leave it as it was.
	await page.keyboard.press('?');
	await expect(legend(page)).toBeVisible();
	await page.keyboard.press('?');
	await expect(legend(page)).toHaveCount(0);
	await expect(up).toBeFocused();
	await page.keyboard.press('n');
	await expect(page).toHaveURL(/\/review\/13$/);
});

test('a link keeps Enter, and lets the other shortcuts by', async ({ page }) => {
	await page.locator('main').getByRole('link', { name: 'Review' }).focus();
	await page.keyboard.press('ArrowRight');
	await expect(caption(page)).toHaveText('Preview: #2');
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/review$/);
	await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('Enter and Space press the focused button and nothing else', async ({ page }) => {
	const help = page.getByTestId('shortcuts-toggle');
	await expect(help).toHaveAccessibleName('Keyboard shortcuts');
	await help.focus();
	await page.keyboard.press('Enter');
	await expect(legend(page)).toBeVisible();
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await page.keyboard.press('Space');
	await expect(legend(page)).toHaveCount(0);
	await expect(page.getByTestId('lightbox')).toHaveCount(0);

	// "Use this poster" itself: one confirmation, and one answer once it is given.
	await page.getByTestId('use-poster').focus();
	await page.keyboard.press('Enter');
	const dialog = page.getByRole('dialog');
	await expect(dialog).toHaveCount(1);
	await dialog.getByRole('button', { name: 'Use this poster' }).focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await expect(dialog).toHaveCount(0);
	expect(await receivedBodies('/api/runs/12/feedback')).toHaveLength(1);
});

test('with nothing focused Space zooms and Enter uses the poster', async ({ page }) => {
	await page.keyboard.press('Space');
	await expect(page.getByTestId('lightbox')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(page.getByTestId('lightbox')).toHaveCount(0);
	await page.keyboard.press('Enter');
	await expect(page.getByRole('dialog', { name: 'Replace your poster?' })).toBeVisible();
});

test('the shortcuts are off in a popup and among the tabs', async ({ page }) => {
	await page.getByRole('tab', { name: /Ranked/ }).focus();
	await page.keyboard.press('?');
	await page.keyboard.press('n');
	await expect(legend(page)).toHaveCount(0);
	// The arrows are the tabs' own: they change the tab, and the preview stays.
	await page.keyboard.press('ArrowRight');
	await expect(page.getByRole('tab', { name: /Rejected/ })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	await expect(caption(page)).toHaveText('Preview: Top pick');

	// Its designs are on the Ranked tab, so the popup brings that tab back.
	await page.getByTestId('see-variants').click();
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveAttribute('aria-selected', 'true');
	const popup = page.getByTestId('design-dialog');
	await expect(popup).toBeVisible();
	for (const key of ['?', 'n', 'p', 'ArrowRight']) await page.keyboard.press(key);
	await popup.getByTestId('select-variant').focus();
	for (const key of ['?', 'n']) await page.keyboard.press(key);
	await expect(popup).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);

	await page.getByRole('button', { name: 'Dislike all' }).click();
	for (const key of ['?', 'n']) await page.keyboard.press(key);
	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(legend(page)).toHaveCount(0);
	await expect(page).toHaveURL(/\/review\/12\b/);
	await expect(caption(page)).toHaveText('Preview: Top pick');
});

test('the shortcuts are off in a text field, a select, and a group of options', async ({
	page
}) => {
	// The page has none of the three outside a popup today; the rule holds for one that comes.
	await page.evaluate(() => {
		const box = document.createElement('div');
		box.innerHTML =
			'<input aria-label="A field"><textarea aria-label="A text"></textarea>' +
			'<select aria-label="A list"><option>One</option></select>' +
			'<div role="radiogroup"><button role="radio" aria-checked="true">An option</button></div>';
		document.querySelector('main')!.append(box);
	});
	const places: Locator[] = [
		page.getByLabel('A field'),
		page.getByLabel('A text'),
		page.getByLabel('A list'),
		page.getByRole('radio', { name: 'An option' })
	];
	for (const place of places) {
		await place.focus();
		for (const key of ['?', 'n', 'p', 'ArrowRight', 'Enter', 'Space'])
			await page.keyboard.press(key);
		await expect(legend(page)).toHaveCount(0);
		await expect(page.getByRole('dialog')).toHaveCount(0);
		await expect(caption(page)).toHaveText('Preview: Top pick');
	}
	await expect(page).toHaveURL(/\/review\/12$/);
});

test('a design is moved by keyboard, said aloud, and the shortcuts wait meanwhile', async ({
	page
}) => {
	const said = page.locator('#dnd-action-aria-alert');
	const order = page.getByTestId('order-list').getByTestId('review-card');
	const handle = page
		.getByTestId('order-list')
		.locator('[data-key="s2"]')
		.getByTitle('Drag to reorder or dislike');
	await handle.focus();
	await page.keyboard.press('Enter');
	await expect(said).toHaveText(
		'Design 2: Picked up. Arrow keys move it; Tab moves it to the other list.'
	);
	await page.keyboard.press('ArrowRight');
	await expect(said).toHaveText('Design 2: Position 3');
	await expect(order.nth(2)).toHaveAttribute('data-key', 's2');
	// The arrow moved the design, not the preview, and no other key leaves the page.
	await expect(caption(page)).toHaveText('Preview: Top pick');
	await page.keyboard.press('n');
	await page.keyboard.press('?');
	await expect(legend(page)).toHaveCount(0);
	await expect(page).toHaveURL(/\/review\/12$/);
	await page.keyboard.press('Enter');
	await expect(said).toHaveText('Design 2: Dropped');
	await expect(page.getByTestId('ranking-line')).toHaveText('Ranking changed');
	// Dropped: the shortcuts are back.
	await page.keyboard.press('?');
	await expect(legend(page)).toBeVisible();
});

test('a design is moved to the disliked by keyboard', async ({ page }) => {
	const said = page.locator('#dnd-action-aria-alert');
	await page
		.getByTestId('order-list')
		.locator('[data-key="s2"]')
		.getByTitle('Drag to reorder or dislike')
		.focus();
	await page.keyboard.press('Space');
	await page.keyboard.press('Tab');
	const pile = page.getByTestId('hate-pile').getByTestId('review-card');
	await expect(pile).toHaveCount(1);
	await expect(said).toHaveText(/^Design 2: Disliked designs, position 1$/);
	// And back again, to the end of the ranking, before it is dropped there or here.
	await page.keyboard.press('Tab');
	await expect(pile).toHaveCount(0);
	await expect(said).toHaveText('Design 2: Your ranking, position 6');
	await page.keyboard.press('Tab');
	await expect(pile).toHaveCount(1);
	await page.keyboard.press('Space');
	await expect(said).toHaveText('Design 2: Dropped');
	await expect(page.getByTestId('ranking-line')).toHaveText('Disliked: 1');
});
