import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

// Run 12 (Film 05, with a poster in its folder) ranked nine and removed eight, in six
// sections: Duplicate 1215; No title found 1214; Too much other text 1210, 1211; Below the
// quality floor 1212, 1213; Could not be processed 1216 (never downloaded); Other 1217.
// Run 17 (Film 08) ranked nothing and removed 1701 for other text.
const RUN12_SHOWN = [1201, 1202, 1204, 1206, 1207, 1209];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

function preview(page: Page) {
	return page.getByTestId('preview');
}

function grid(page: Page, id: number) {
	return page.getByTestId('rejected-panel').locator(`[data-candidate="${id}"]`);
}

async function noSidewaysScroll(page: Page) {
	const sizes = await page.evaluate(() => ({
		scroll: document.documentElement.scrollWidth,
		client: document.documentElement.clientWidth
	}));
	expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
}

test('opening a run previews its top pick beside the poster in the folder', async ({ page }) => {
	await page.goto('/review/12');
	const box = preview(page);
	await expect(box.getByTestId('preview-caption')).toHaveText('Previewing · Top pick');
	await expect(box.getByAltText('The previewed poster')).toHaveAttribute(
		'src',
		'/api/runs/12/candidates/1201/image/large'
	);
	await expect(box.getByTestId('preview-deployed')).toContainText('Deployed');
	// A ranked poster shows its score, large, its bar and parts, then what was read and one
	// line of what was measured: no tag and no sentence.
	await expect(box.getByTestId('preview-score')).toContainText('0.930');
	await expect(box.getByTestId('preview-score').getByTestId('score-bar')).toBeVisible();
	await expect(box.getByTestId('preview-score').getByTestId('score-breakdown')).toBeVisible();
	await expect(box.getByTestId('evidence-tag')).toHaveCount(0);
	await expect(box.getByTestId('evidence-sentence')).toHaveCount(0);
	await expect(box.getByTestId('evidence-lines')).toHaveText('Quality 5.12 · Taste match 0.812');
	await expect(box.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	// The run's text profile is in the header, once for the run, not beside each poster.
	await expect(page.getByTestId('review-run-meta')).toContainText('Text profile: Title Only');
	await expect(box).not.toContainText('Text profile');
	// The header no longer carries the folder's poster: the preview does.
	await expect(page.getByTestId('review-poster-origin')).toHaveCount(0);
	// Ranked is the tab open, with its count; the answers are there as before.
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveAttribute('aria-selected', 'true');
	await expect(page.getByRole('tab', { name: /Ranked/ })).toContainText('9');
	await expect(page.getByRole('tab', { name: /Rejected/ })).toContainText('8');
	await expect(box.getByRole('button', { name: 'Use this poster' })).toBeVisible();
	await expect(page.getByTestId('rejected-panel')).toBeHidden();
});

test('the Rejected tab lists a section per reason, and the tab is kept in the address', async ({
	page
}) => {
	await page.goto('/review/12');
	await page.getByRole('tab', { name: /Rejected/ }).click();
	await expect(page).toHaveURL(/\/review\/12\?tab=rejected$/);
	const sections = page.getByTestId('rejected-section');
	await expect(sections.locator('h3')).toHaveText([
		/Duplicate\s*1/,
		/No title found\s*1/,
		/Too much other text\s*2/,
		/Below the quality floor\s*2/,
		/Could not be processed\s*1/,
		/Other\s*1/
	]);
	await expect(sections.first()).toContainText('The same poster as another one of this run');
	// A reason the page does not know keeps its code, so nothing is hidden.
	await expect(sections.last()).toContainText('brand_new_gate');
	// Every poster loads lazily, and the one never downloaded says so.
	await expect(page.getByTestId('rejected-panel').locator('img').first()).toHaveAttribute(
		'loading',
		'lazy'
	);
	await expect(grid(page, 1216)).toContainText('No file');
	await expect(page.getByRole('button', { name: 'Keep the top pick' })).toBeHidden();

	await page.reload();
	await expect(page.getByRole('tab', { name: /Rejected/ })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	await expect(page.getByTestId('rejected-section')).toHaveCount(6);
	await page.goBack();
	await expect(page).toHaveURL(/\/review\/12$/);
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveAttribute('aria-selected', 'true');
});

test('a rejected poster previews with its reason, the run’s numbers, and the reader’s boxes', async ({
	page
}) => {
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1211).click();
	const box = preview(page);
	await expect(box.getByTestId('preview-caption')).toHaveText('Previewing · Rejected');
	await expect(box.getByAltText('The previewed poster')).toHaveAttribute(
		'src',
		'/api/runs/12/candidates/1211/image'
	);
	await expect(box.getByTestId('evidence-tag')).toHaveText('Other text');
	await expect(box.getByTestId('evidence-sentence')).toHaveText(
		'2 pieces of text besides the title count against it; this run allows 0.'
	);
	await expect(box.getByTestId('evidence-lines')).toContainText('Counted against it 2');
	await expect(box.getByTestId('evidence-regions').locator('li')).toHaveCount(4);
	await expect(box.getByTestId('evidence-regions')).toContainText('Counted against it');
	await expect(grid(page, 1211)).toHaveAttribute('aria-pressed', 'true');
	await expect(grid(page, 1211)).toHaveAccessibleName(
		'Too much other text, poster 2 of 2: Other text'
	);
	// The boxes: the title's area, two pieces that counted, one that did not.
	const boxes = box.getByTestId('reader-boxes');
	await expect(boxes).toHaveAttribute('aria-hidden', 'true');
	await expect(boxes.locator('polygon[data-kind="title"]')).toHaveCount(1);
	await expect(boxes.locator('polygon[data-kind="counted"]')).toHaveCount(2);
	await expect(boxes.locator('polygon[data-kind="uncounted"]')).toHaveCount(1);
	// No legend: the swatch beside each piece of text is the key.
	await expect(box.getByTestId('evidence-legend')).toHaveCount(0);
	await expect(box.getByTestId('evidence-lines')).toContainText('Quality 4.90 · Taste match 0.640');
	// The switch hides the boxes and shows them again.
	const boxesSwitch = box.getByRole('switch', { name: 'Show text boxes on the poster' });
	await expect(boxesSwitch).toHaveAttribute('aria-checked', 'true');
	await boxesSwitch.click();
	await expect(boxesSwitch).toHaveAttribute('aria-checked', 'false');
	await expect(box.getByTestId('reader-boxes')).toHaveCount(0);
	await boxesSwitch.click();
	await expect(box.getByTestId('reader-boxes')).toHaveCount(1);
	// The change is said politely to a screen reader.
	await expect(box.getByTestId('preview-announce')).toHaveAttribute('aria-live', 'polite');
	await expect(box.getByTestId('preview-announce')).toHaveText('Previewing · Rejected: Other text');

	await grid(page, 1212).click();
	await expect(box.getByTestId('evidence-tag')).toHaveText('Low quality score');
	await expect(box.getByTestId('evidence-sentence')).toContainText(
		'Its quality score is 3.88, under this run’s floor of 4.5'
	);
	await expect(box.getByTestId('evidence-missing')).toContainText(
		'The taste match that lets a poster through under the floor'
	);
	await expect(box.getByTestId('reader-boxes')).toHaveCount(0);

	// Outside the other-text section no piece says whether it counted: drawn plain, keyed
	// plain, and never "Did not count".
	await grid(page, 1214).click();
	await expect(box.getByTestId('evidence-tag')).toHaveText('Title not read');
	// It names the title the run was looking for.
	await expect(box.getByTestId('evidence-lines')).toContainText('Title it looked for Film 05');
	await expect(box.getByTestId('evidence-regions')).toContainText('copper');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Did not count');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Counted against it');
	await expect(box.getByTestId('reader-boxes').locator('polygon[data-kind="text"]')).toHaveCount(1);
	await expect(box.getByTestId('evidence-legend')).toHaveCount(0);

	// A duplicate can show the poster that was kept.
	await grid(page, 1215).click();
	await box.getByRole('button', { name: 'Show the poster kept' }).click();
	await expect(box.getByTestId('preview-caption')).toHaveText('Previewing · Top pick');

	// A poster never downloaded has no picture to show.
	await grid(page, 1216).click();
	await expect(box.getByTestId('preview-no-file')).toContainText('Never downloaded');
	await expect(box.getByTestId('evidence-sentence')).toHaveText('The download from TMDB failed.');
});

test('the arrow keys move through the rejected posters in reading order', async ({ page }) => {
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1215).click();
	await page.keyboard.press('ArrowRight');
	await expect(grid(page, 1214)).toBeFocused();
	await expect(grid(page, 1214)).toHaveAttribute('aria-pressed', 'true');
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Title not read');
	await page.keyboard.press('ArrowDown');
	await expect(grid(page, 1210)).toBeFocused();
	await page.keyboard.press('ArrowLeft');
	await expect(grid(page, 1214)).toBeFocused();
	await page.keyboard.press('End');
	await expect(grid(page, 1217)).toBeFocused();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('brand_new_gate');
	await page.keyboard.press('Home');
	await expect(grid(page, 1215)).toBeFocused();
	// The tabs are real tabs too.
	await page.getByRole('tab', { name: /Rejected/ }).focus();
	await page.keyboard.press('ArrowLeft');
	await expect(page.getByRole('tab', { name: /Ranked/ })).toBeFocused();
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveAttribute('aria-selected', 'true');
});

test('one poster’s evidence failing leaves the grid usable', async ({ page }) => {
	await page.goto('/review/12?tab=rejected');
	await expect(preview(page).getByTestId('preview-score')).toContainText('0.930');
	await failNext('/api/runs/12/candidates/1213/evidence', 500, 'GET');
	await grid(page, 1213).click();
	await expect(preview(page).getByRole('alert')).toContainText('could not be loaded');
	await grid(page, 1210).click();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Other text');
	await grid(page, 1213).click();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Low quality score');
});

test('a movie with no poster in its folder shows the previewed poster alone', async ({ page }) => {
	await resetBackend({ noPoster: true });
	await page.goto('/review/12');
	await expect(page.getByRole('heading', { name: /Film 05/ })).toBeVisible();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Top pick');
	await expect(preview(page).getByTestId('preview-deployed')).toHaveCount(0);
	await expect(preview(page).locator('.rule')).toHaveCount(0);
});

test('a run that ranked nothing opens on Rejected, previewing its first removed poster', async ({
	page
}) => {
	await page.goto('/review/17');
	await expect(page.getByText('No candidate was ranked in this run')).toBeVisible();
	await expect(page.getByRole('tab', { name: /Rejected/ })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Rejected');
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Other text');
	await expect(grid(page, 1701)).toHaveAttribute('aria-pressed', 'true');
});

test('the design popup shows the evidence, and Use this poster sends the shown variant', async ({
	page
}) => {
	await page.goto('/review/12');
	await page
		.getByTestId('order-list')
		.locator('[data-key="s2"]')
		.getByTestId('open-design')
		.click();
	const dialog = page.getByTestId('design-dialog');
	const why = dialog.getByTestId('design-evidence');
	// What the reader read on the variant shown, and its one measured line.
	await expect(why.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	await expect(why.getByTestId('evidence-lines')).toHaveText('Quality 5.12 · Taste match 0.812');
	const second = page.waitForResponse((r) =>
		r.url().endsWith('/api/runs/12/candidates/1205/evidence')
	);
	await dialog.getByRole('button', { name: 'Select variant 2' }).click();
	await second;
	await expect(why.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	await dialog.getByRole('button', { name: 'Select variant 1' }).click();
	await dialog.getByTestId('use-this-one').click();
	await page
		.getByRole('dialog', { name: 'Replace your own poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
	await expect(page.getByTestId('answer-result')).toContainText('Chose r12-1202.jpg');
	const bodies = await receivedBodies('/api/runs/12/feedback');
	expect(bodies[bodies.length - 1]).toEqual({
		action: 'override',
		candidate_id: 1202,
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
	// The preview shows the poster used.
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Rank 2');
});

test('Select in the popup puts the variant in the preview and records nothing', async ({
	page
}) => {
	await page.goto('/review/12');
	await page
		.getByTestId('order-list')
		.locator('[data-key="s2"]')
		.getByTestId('open-design')
		.click();
	const dialog = page.getByTestId('design-dialog');
	await dialog.getByRole('button', { name: 'Select variant 2' }).click();
	await dialog.getByRole('button', { name: 'Select', exact: true }).click();
	await expect(dialog).toHaveCount(0);
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Rank 5');
	await expect(preview(page).getByAltText('The previewed poster')).toHaveAttribute(
		'data-candidate',
		'1205'
	);
	// Its card shows that variant and is marked; "See its 2 variants" opens the popup again.
	const card = page.getByTestId('order-list').locator('[data-key="s2"]');
	await expect(card).toHaveAttribute('data-candidate', '1205');
	await expect(card).toHaveAttribute('aria-current', 'true');
	await preview(page).getByTestId('see-variants').click();
	await expect(dialog.getByRole('heading', { name: 'Design 2' })).toBeVisible();
	await page.keyboard.press('Escape');
	expect(await receivedBodies('/api/runs/12/feedback')).toEqual([]);
});

test('a changed order that is not saved is not sent, and the preview says so', async ({ page }) => {
	await page.goto('/review/12');
	await expect(preview(page).getByTestId('ranking-note')).toHaveCount(0);
	await page
		.getByTestId('order-list')
		.locator('[data-key="s3"]')
		.getByRole('button', { name: /^Move .* up$/ })
		.click();
	await expect(preview(page).getByTestId('ranking-note')).toHaveText(
		'Your changed order is not saved, so it is not sent. Save it beside “Your order” to send it with the poster you use.'
	);
	// The "i" says what saving does, on hover and on focus.
	const tip = page.getByTestId('save-ranking-tip');
	await tip.getByRole('button', { name: 'About saving a ranking' }).focus();
	await expect(tip.getByRole('tooltip')).toBeVisible();
	await expect(tip.getByRole('tooltip')).toContainText('goes to the top of your order');
	await preview(page).getByTestId('use-poster').click();
	await page
		.getByRole('dialog', { name: 'Replace your own poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
	await expect(page.getByTestId('answer-result')).toContainText('Kept the top pick');
	const bodies = await receivedBodies('/api/runs/12/feedback');
	expect(bodies[bodies.length - 1]).toEqual({
		action: 'approval',
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
});

test('a saved ranking goes with the chosen poster, which is moved to the top', async ({ page }) => {
	await page.goto('/review/12');
	const order = page.getByTestId('order-list');
	await order
		.locator('[data-key="s2"]')
		.getByRole('button', { name: /^Hate / })
		.click();
	await page.getByTestId('save-ranking').click();
	// Edit unlocks it; saving again locks it.
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(page.getByTestId('save-ranking')).toBeVisible();
	await page.getByTestId('save-ranking').click();
	// The lone c1209, last in the order, is used: it goes first.
	await order.locator('[data-key="c1209"]').getByTestId('open-design').click();
	await preview(page).getByTestId('use-poster').click();
	const dialog = page.getByRole('dialog', { name: 'Use this poster with your ranking?' });
	await expect(dialog).toContainText('It goes to the top of your saved order.');
	await dialog.getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('with r12-1209.jpg first');
	const bodies = await receivedBodies('/api/runs/12/feedback');
	expect(bodies[bodies.length - 1]).toEqual({
		action: 'rank',
		order: [1209, 1201, 1204, 1206, 1207],
		hated: [1202],
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
});

test('a rejected poster can be previewed and nothing more', async ({ page }) => {
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1211).click();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Rejected');
	await expect(preview(page).getByTestId('use-poster')).toHaveCount(0);
	await expect(preview(page).getByTestId('see-variants')).toHaveCount(0);
	// Reject all is about the run, and stays.
	await expect(preview(page).getByRole('button', { name: 'Reject all' })).toBeVisible();
});

test('an older reader’s run lists what it read and draws no boxes', async ({ page }) => {
	await resetBackend({ oldReader: true });
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1210).click();
	const box = preview(page);
	await expect(box.getByTestId('evidence-regions').locator('li')).toHaveCount(4);
	await expect(box.getByTestId('reader-boxes')).toHaveCount(0);
	await expect(box.getByTestId('boxes-toggle')).toHaveCount(0);
	await expect(box.getByTestId('evidence-undrawable')).toHaveText(
		'This run was made by the older reader, which turned some posters before reading them, so where it read each piece of text cannot be shown on the picture.'
	);
});

test('at 390 px the preview stacks and nothing scrolls sideways', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/review/12');
	await expect(preview(page).getByTestId('preview-score')).toContainText('0.930');
	// The two posters share one row, the words below them.
	const deployed = (await preview(page).getByTestId('preview-deployed').boundingBox())!;
	const previewed = (await preview(page).getByTestId('preview-poster').boundingBox())!;
	const words = (await preview(page).getByTestId('evidence').boundingBox())!;
	expect(Math.abs(deployed.y - previewed.y)).toBeLessThan(2);
	expect(words.y).toBeGreaterThan(previewed.y + previewed.height);
	await noSidewaysScroll(page);

	await page.getByRole('tab', { name: /Rejected/ }).click();
	await noSidewaysScroll(page);
	// A click below brings the preview back into view.
	await grid(page, 1217).scrollIntoViewIfNeeded();
	await grid(page, 1217).click();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('brand_new_gate');
	await expect(preview(page)).toBeInViewport();
	await noSidewaysScroll(page);
});

test('the poster in the folder and the previewed one are the same height at every width', async ({
	page
}) => {
	for (const [width, height] of [
		[1440, 900],
		[900, 900],
		[390, 844]
	] as const) {
		await page.setViewportSize({ width, height });
		await page.goto('/review/12?tab=rejected');
		await expect(preview(page).getByTestId('preview-score')).toContainText('0.930');
		const deployed = (await preview(page)
			.getByTestId('preview-deployed')
			.locator('img')
			.boundingBox())!;
		const shown = (await preview(page).getByAltText('The previewed poster').boundingBox())!;
		expect(Math.abs(deployed.height - shown.height), `at ${width} px`).toBeLessThan(1);
		expect(Math.abs(deployed.y - shown.y), `at ${width} px`).toBeLessThan(1);
		// The previewed one is still the one marked.
		await expect(preview(page).locator('.frame')).toHaveCSS('outline-style', 'solid');
		// A poster never downloaded keeps the same height.
		await grid(page, 1216).click();
		const none = (await preview(page).getByTestId('preview-no-file').boundingBox())!;
		expect(Math.abs(none.height - deployed.height), `at ${width} px`).toBeLessThan(3);
		await noSidewaysScroll(page);
	}
});

test('a masked run shows the preview and both tabs, read-only', async ({ page }) => {
	await page.goto('/review/20');
	await expect(page.getByText(/masked run of a blind evaluation/)).toBeVisible();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Top pick');
	await expect(page.getByRole('tab')).toHaveCount(2);
	await expect(page.getByRole('button', { name: 'Keep the top pick' })).toHaveCount(0);
	// Its ranked posters preview from the read-only grid.
	await page.getByRole('button', { name: 'Preview the candidate ranked 2' }).click();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Previewing · Rank 2');
});
