import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

// Run 12 (Film 05, with a poster in its folder) ranked nine and removed eight, in six
// sections: Duplicate 1215; No title found 1214; Excess text 1210, 1211; Below the quality
// floor 1212, 1213; Processing failed 1216 (never downloaded); Other 1217.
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

/** The rejected preview's first line is the badge alone; the sentence starts under it.
 *  Measured in one go: on a narrow screen the preview may still be scrolling into view. */
async function sentenceUnderBadge(page: Page) {
	const at = await preview(page)
		.getByTestId('evidence')
		.evaluate((block) => {
			const tag = block.querySelector('[data-testid="evidence-tag"]')!;
			const sentence = block.querySelector('[data-testid="evidence-sentence"]')!;
			return {
				line: tag.parentElement!.textContent!.trim(),
				badge: tag.textContent!.trim(),
				tagBottom: tag.getBoundingClientRect().bottom,
				sentenceTop: sentence.getBoundingClientRect().top,
				tagLeft: tag.getBoundingClientRect().left,
				sentenceLeft: sentence.getBoundingClientRect().left
			};
		});
	expect(at.line).toBe(at.badge);
	expect(at.sentenceTop).toBeGreaterThanOrEqual(at.tagBottom - 1);
	expect(Math.abs(at.sentenceLeft - at.tagLeft)).toBeLessThanOrEqual(1);
}

/** The Detected text rows' left edges, in reading order. */
async function columnsOf(page: Page): Promise<{ x: number; y: number }[]> {
	return preview(page)
		.getByTestId('evidence-regions')
		.evaluate((list) =>
			[...list.querySelectorAll('li')].map((li) => {
				const rect = li.getBoundingClientRect();
				return { x: Math.round(rect.left), y: Math.round(rect.top) };
			})
		);
}

test('opening a run previews its top pick beside the poster in the folder', async ({ page }) => {
	await page.goto('/review/12');
	const box = preview(page);
	await expect(box.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await expect(box.getByAltText('Previewed poster')).toHaveAttribute(
		'src',
		'/api/runs/12/candidates/1201/image/large'
	);
	await expect(box.getByTestId('preview-deployed')).toContainText('Current poster · Origin: Yours');
	// A ranked poster shows its score, large, its bar and parts, then what was read and one
	// line of what was measured: no tag and no sentence.
	await expect(box.getByTestId('preview-score')).toContainText('Score: 0.930');
	await expect(box.getByTestId('preview-score').getByTestId('score-bar')).toBeVisible();
	await expect(box.getByTestId('preview-score').getByTestId('score-breakdown')).toBeVisible();
	await expect(box.getByTestId('evidence-tag')).toHaveCount(0);
	await expect(box.getByTestId('evidence-sentence')).toHaveCount(0);
	// The score's parts already say how it did: no line of measurements under them.
	await expect(box.getByTestId('evidence-lines')).toHaveCount(0);
	await expect(box.getByText('Detected text', { exact: true })).toBeVisible();
	// Only the title was read: one kind of swatch, no legend.
	await expect(box.getByTestId('evidence-legend')).toHaveCount(0);
	await expect(box.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	// The run's text profile is in the header, once for the run (its button names it), not beside each poster.
	await expect(page.getByTestId('movie-text-button')).toHaveText('Text profile: Title only');
	await expect(box).not.toContainText('Text profile');
	// The header line names what is true only: its run time, and Blind (run 12 is blind and
	// not reviewed). The counts are the tabs'.
	await expect(page.getByTestId('review-run-meta')).toHaveText(
		/^Run 12 · .+ · Run time: 20 s · Blind$/
	);
	// The header no longer carries the folder's poster: the preview does.
	await expect(page.getByTestId('review-poster-origin')).toHaveCount(0);
	// Ranked is the tab open, with its count; the answers are there as before.
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveAttribute('aria-selected', 'true');
	// Ranked counts designs, one per card: nine posters in six designs.
	await expect(page.getByRole('tab', { name: /Ranked/ })).toHaveText(/^Ranked\s*6$/);
	await expect(page.getByTestId('order-list').getByTestId('review-card')).toHaveCount(6);
	await expect(page.getByRole('tab', { name: /Rejected/ })).toContainText('8');
	await expect(box.getByRole('button', { name: 'Use this poster' })).toBeVisible();
	await expect(box.getByTestId('see-variants')).toHaveText('View variants (2)');
	await expect(page.getByTestId('rejected-panel')).toBeHidden();
});

test('the Rejected tab lists a section per reason, and the tab is kept in the address', async ({
	page
}) => {
	await page.goto('/review/12');
	await page.getByRole('tab', { name: /Rejected/ }).click();
	await expect(page).toHaveURL(/\/review\/12\?tab=rejected$/);
	const sections = page.getByTestId('rejected-section');
	await expect(sections.locator('h2')).toHaveText([
		/Duplicate\s*1/,
		/No title found\s*1/,
		/Excess text\s*2/,
		/Low aesthetic score\s*2/,
		/Processing failed\s*1/,
		/Other\s*1/
	]);
	// The heading and its count; no sentence under it.
	await expect(sections.first()).not.toContainText('The same poster as another one of this run');
	// A reason the page does not know keeps its code, so nothing is hidden.
	await expect(sections.last()).toContainText('brand_new_gate');
	// Every poster loads lazily, and the one never downloaded says so.
	await expect(page.getByTestId('rejected-panel').locator('img').first()).toHaveAttribute(
		'loading',
		'lazy'
	);
	await expect(grid(page, 1216)).toContainText('File not downloaded');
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
	await expect(box.getByTestId('preview-caption')).toHaveText('Preview: Rejected');
	await expect(box.getByAltText('Previewed poster')).toHaveAttribute(
		'src',
		'/api/runs/12/candidates/1211/image'
	);
	// One badge, the section's name as the Rejected tab heads it, alone on its line; the
	// sentence under it.
	await expect(box.getByTestId('evidence-tag')).toHaveText('Excess text');
	await expect(box.getByTestId('evidence-sentence')).toHaveText(
		'More text than the profile allows.'
	);
	await sentenceUnderBadge(page);
	// No lines above: the counts sum up the detected text, in one row under it.
	await expect(box.getByTestId('evidence-lines')).toHaveCount(0);
	await expect(box.getByTestId('evidence-summary').locator('.item')).toHaveText([
		'Counted: 2',
		'Allowed: 0'
	]);
	// Each row's swatch says what it is, and a legend under the heading names the kinds in use;
	// no row repeats it in words.
	const rows = box.getByTestId('evidence-regions').locator('li');
	await expect(rows).toHaveCount(4);
	await expect(rows.nth(0)).toHaveAttribute('data-kind', 'title');
	await expect(box.getByTestId('evidence-regions').locator('li[data-kind="counted"]')).toHaveCount(
		2
	);
	await expect(rows.nth(3)).toHaveAttribute('data-kind', 'uncounted');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Counted');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Not counted');
	await expect(box.getByTestId('evidence-legend').locator('li')).toHaveText([
		'Title',
		'Counted',
		'Not counted'
	]);
	await expect(rows.nth(1).getByRole('img')).toHaveAccessibleName('Counted');
	// The kind word and the reader's confidence stay on each row; a row's own note stays.
	await expect(rows.nth(1)).toContainText('“a brass and copper tale” Tagline 93%');
	await expect(rows.nth(3)).toContainText('Repeated title reading · Ignored');
	// Two columns at this width, filled down the first and then the second.
	const at = await columnsOf(page);
	expect(at[1]!.x).toBe(at[0]!.x);
	expect(at[1]!.y).toBeGreaterThan(at[0]!.y);
	expect(at[2]!.x).toBeGreaterThan(at[0]!.x);
	expect(at[3]!.x).toBe(at[2]!.x);
	await expect(grid(page, 1211)).toHaveAttribute('aria-pressed', 'true');
	await expect(grid(page, 1211)).toHaveAccessibleName('Excess text, poster 2 of 2');
	// The boxes: the title's area, two pieces that counted, one that did not.
	const boxes = box.getByTestId('reader-boxes');
	await expect(boxes).toHaveAttribute('aria-hidden', 'true');
	await expect(boxes.locator('polygon[data-kind="title"]')).toHaveCount(1);
	await expect(boxes.locator('polygon[data-kind="counted"]')).toHaveCount(2);
	await expect(boxes.locator('polygon[data-kind="uncounted"]')).toHaveCount(1);
	// The switch hides the boxes and shows them again.
	const boxesSwitch = box.getByRole('switch', { name: 'Show text boxes' });
	await expect(boxesSwitch).toHaveAttribute('aria-checked', 'true');
	await boxesSwitch.click();
	await expect(boxesSwitch).toHaveAttribute('aria-checked', 'false');
	await expect(box.getByTestId('reader-boxes')).toHaveCount(0);
	await boxesSwitch.click();
	await expect(box.getByTestId('reader-boxes')).toHaveCount(1);
	// The change is said politely to a screen reader.
	await expect(box.getByTestId('preview-announce')).toHaveAttribute('aria-live', 'polite');
	await expect(box.getByTestId('preview-announce')).toHaveText('Preview: Rejected · Excess text');

	await grid(page, 1212).click();
	await expect(box.getByTestId('evidence-tag')).toHaveText('Low aesthetic score');
	// The sentence says what happened; its numbers are lines of their own, said once.
	await expect(box.getByTestId('evidence-sentence')).toHaveText(
		'Aesthetic score below the minimum, and the taste match is not strong enough for the lower minimum.'
	);
	await expect(box.getByTestId('evidence-lines').locator('dt')).toHaveText([
		'Aesthetic score',
		'Minimum aesthetic score'
	]);
	await expect(box.getByTestId('evidence-lines').locator('dd')).toHaveText(['3.88', '4.5']);
	await expect(box.getByTestId('evidence-missing')).toContainText(
		'Minimum for a strong taste match'
	);
	await expect(box.getByTestId('reader-boxes')).toHaveCount(0);

	// Outside the other-text section no piece says whether it counted: drawn plain, keyed
	// plain, and never "Not counted".
	await grid(page, 1214).click();
	await expect(box.getByTestId('evidence-tag')).toHaveText('No title found');
	// The badge, the title it was looking for, then the text it detected.
	await expect(box.getByTestId('evidence-lines')).toHaveText('Expected title Film 05');
	await expect(box.getByTestId('evidence-regions')).toContainText('copper');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Not counted');
	await expect(box.getByTestId('evidence-regions')).not.toContainText('Counted');
	await expect(box.getByTestId('evidence-regions').locator('li')).toHaveAttribute(
		'data-kind',
		'text'
	);
	await expect(box.getByTestId('reader-boxes').locator('polygon[data-kind="text"]')).toHaveCount(1);
	// One kind of swatch only: no legend.
	await expect(box.getByTestId('evidence-legend')).toHaveCount(0);
	await expect(box.getByTestId('evidence-summary')).toHaveCount(0);

	// A duplicate: the sentence says which kind (the same file), and it can show the poster kept.
	await grid(page, 1215).click();
	await expect(box.getByTestId('evidence-tag')).toHaveText('Duplicate');
	await expect(box.getByTestId('evidence-sentence')).toHaveText(
		'Identical file to another poster, which was kept.'
	);
	// The card keeps the case's own tag.
	await expect(grid(page, 1215)).toHaveAccessibleName(/: Same file$/);
	await box.getByRole('button', { name: 'Preview kept poster' }).click();
	await expect(box.getByTestId('preview-caption')).toHaveText('Preview: Top pick');

	// A poster never downloaded has no picture to show.
	await grid(page, 1216).click();
	await expect(box.getByTestId('preview-no-file')).toContainText('File not downloaded');
	await expect(box.getByTestId('evidence-tag')).toHaveText('Processing failed');
	await expect(box.getByTestId('evidence-sentence')).toHaveText('Download failed.');
});

test('the arrow keys move through the rejected posters in reading order', async ({ page }) => {
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1215).click();
	await page.keyboard.press('ArrowRight');
	await expect(grid(page, 1214)).toBeFocused();
	await expect(grid(page, 1214)).toHaveAttribute('aria-pressed', 'true');
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('No title found');
	await page.keyboard.press('ArrowDown');
	await expect(grid(page, 1210)).toBeFocused();
	await page.keyboard.press('ArrowLeft');
	await expect(grid(page, 1214)).toBeFocused();
	await page.keyboard.press('End');
	await expect(grid(page, 1217)).toBeFocused();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Other');
	await expect(preview(page).getByTestId('evidence-lines')).toHaveText(
		'Reason code brand_new_gate'
	);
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
	await expect(preview(page).getByRole('alert')).toContainText('Failed to load evidence:');
	await grid(page, 1210).click();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Excess text');
	await grid(page, 1213).click();
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Low aesthetic score');
});

test('a movie with no poster in its folder shows the previewed poster alone', async ({ page }) => {
	await resetBackend({ noPoster: true });
	await page.goto('/review/12');
	await expect(page.getByRole('heading', { name: /Film 05/ })).toBeVisible();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await expect(preview(page).getByTestId('preview-deployed')).toHaveCount(0);
	await expect(preview(page).locator('.rule')).toHaveCount(0);
});

test('a run that ranked nothing opens on Rejected, previewing its first removed poster', async ({
	page
}) => {
	await page.goto('/review/17');
	await expect(page.getByTestId('read-only')).toHaveText('Read-only: No ranked posters');
	await expect(page.getByRole('tab', { name: /Rejected/ })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: Rejected');
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Excess text');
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
	// What the reader read on the variant shown, under its name.
	await expect(why.getByText('Detected text', { exact: true })).toBeVisible();
	await expect(why.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	await expect(why.getByTestId('evidence-lines')).toHaveCount(0);
	const second = page.waitForResponse((r) =>
		r.url().endsWith('/api/runs/12/candidates/1205/evidence')
	);
	await dialog.getByRole('button', { name: 'Select variant 2' }).click();
	await second;
	await expect(why.getByTestId('evidence-regions')).toContainText('ZEPHYR QUILL');
	await dialog.getByRole('button', { name: 'Select variant 1' }).click();
	await dialog.getByTestId('use-this-one').click();
	await page
		.getByRole('dialog', { name: 'Replace your poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
	await expect(page.getByTestId('answer-result')).toContainText('Other poster chosen');
	const bodies = await receivedBodies('/api/runs/12/feedback');
	expect(bodies[bodies.length - 1]).toEqual({
		action: 'override',
		candidate_id: 1202,
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
	// The preview shows the poster used.
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: #2');
});

test('Preview in the popup puts the variant in the preview and records nothing', async ({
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
	await dialog.getByRole('button', { name: 'Preview', exact: true }).click();
	await expect(dialog).toHaveCount(0);
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: #2');
	await expect(preview(page).getByAltText('Previewed poster')).toHaveAttribute(
		'data-candidate',
		'1205'
	);
	// Its card shows that variant and is marked; "View variants (2)" opens the popup again.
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
		'Unsaved ranking changes are not sent.'
	);
	// The "i" says what saving does, on hover and on focus.
	const tip = page.getByTestId('save-ranking-tip');
	await tip.getByRole('button', { name: 'About saved rankings' }).focus();
	await expect(tip.getByRole('tooltip')).toBeVisible();
	await expect(tip.getByRole('tooltip')).toHaveText(
		'Sent with: Use this poster · Learned as liked: The poster used, which moves to #1 · Learned as disliked: Disliked designs in ranks 1–10, 8 per movie at most'
	);
	await preview(page).getByTestId('use-poster').click();
	await page
		.getByRole('dialog', { name: 'Replace your poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
	await expect(page.getByTestId('answer-result')).toContainText('Top pick kept');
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
		.getByRole('button', { name: /^Dislike / })
		.click();
	await page.getByTestId('save-ranking').click();
	// Edit unlocks it; saving again locks it.
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(page.getByTestId('save-ranking')).toBeVisible();
	await page.getByTestId('save-ranking').click();
	// The lone c1209, last in the order, is used: it goes first.
	await order.locator('[data-key="c1209"]').getByTestId('open-design').click();
	await preview(page).getByTestId('use-poster').click();
	const dialog = page.getByRole('dialog', { name: 'Use this poster and the saved ranking?' });
	await expect(dialog).toContainText('The selected poster becomes #1 in the saved ranking.');
	await dialog.getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('Ranked: 5 designs · Disliked: 1');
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
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: Rejected');
	await expect(preview(page).getByTestId('use-poster')).toHaveCount(0);
	await expect(preview(page).getByTestId('see-variants')).toHaveCount(0);
	// Dislike all is about the run, and stays.
	await expect(preview(page).getByRole('button', { name: 'Dislike all' })).toBeVisible();
});

/** Each Detected text row's kind and percentage sit on its text's first line, never under it,
 *  and inside the row. */
async function metaOnFirstLine(page: Page) {
	const rows = await preview(page)
		.getByTestId('evidence-regions')
		.evaluate((list) =>
			[...list.querySelectorAll('li')].map((li) => {
				const text = li.querySelector('.text')!.getClientRects()[0]!;
				const meta = li.querySelector('[data-testid="region-meta"]')!.getBoundingClientRect();
				const row = li.getBoundingClientRect();
				return {
					metaTop: meta.top,
					metaBottom: meta.bottom,
					textTop: text.top,
					textBottom: text.bottom,
					metaRight: meta.right,
					rowRight: row.right
				};
			})
		);
	for (const row of rows) {
		expect(row.metaTop).toBeLessThan(row.textBottom);
		expect(row.metaBottom).toBeGreaterThan(row.textTop);
		expect(row.metaRight).toBeLessThanOrEqual(row.rowRight + 1);
	}
	return rows.length;
}

test('a long list of detected text keeps each row’s kind and percentage on its first line', async ({
	page
}) => {
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: width === 390 ? 844 : 960 });
		await page.goto('/review/17');
		await expect(preview(page).getByTestId('evidence-regions').locator('li')).toHaveCount(18);
		expect(await metaOnFirstLine(page)).toBe(18);
		const at = await columnsOf(page);
		expect(new Set(at.map((row) => row.x)).size).toBe(width === 390 ? 1 : 2);
	}
	// A short text has its kind and percentage right after it, not pushed to the far edge.
	const short = preview(page).getByTestId('evidence-regions').locator('li').nth(6);
	await expect(short).toContainText('“PG-13” Rating 95%');
	const gap = await short.evaluate((li) => {
		const text = li.querySelector('.text')!.getBoundingClientRect();
		const meta = li.querySelector('[data-testid="region-meta"]')!.getBoundingClientRect();
		return meta.left - text.right;
	});
	expect(gap).toBeLessThan(16);
	// A note under a short text does not push its kind and percentage away from it.
	const noted = preview(page).getByTestId('evidence-regions').locator('li').nth(7);
	await expect(noted).toContainText('Repeated title reading · Ignored');
	const noteGap = await noted.evaluate((li) => {
		const text = li.querySelector('.text')!.getBoundingClientRect();
		const meta = li.querySelector('[data-testid="region-meta"]')!.getBoundingClientRect();
		return meta.left - text.right;
	});
	expect(noteGap).toBeLessThan(16);
});

test('text that did not count is grey, apart from text that counted, in the list, legend, and boxes', async ({
	page
}) => {
	await page.goto('/review/12?tab=rejected');
	await grid(page, 1211).click();
	const box = preview(page);
	const colours = await box.evaluate((root) => {
		const colour = (selector: string, property: 'borderColor' | 'stroke') =>
			getComputedStyle(root.querySelector(selector)!)[property];
		const probe = document.createElement('span');
		probe.style.color = 'var(--muted)';
		root.appendChild(probe);
		const muted = getComputedStyle(probe).color;
		probe.remove();
		return {
			muted,
			row: colour(
				'[data-testid="evidence-regions"] li[data-kind="uncounted"] .swatch',
				'borderColor'
			),
			counted: colour(
				'[data-testid="evidence-regions"] li[data-kind="counted"] .swatch',
				'borderColor'
			),
			legend: colour('[data-testid="evidence-legend"] li.uncounted .swatch', 'borderColor'),
			drawn: colour('polygon[data-kind="uncounted"]', 'stroke')
		};
	});
	expect(colours.row).toBe(colours.muted);
	expect(colours.legend).toBe(colours.muted);
	expect(colours.drawn).toBe(colours.muted);
	expect(colours.counted).not.toBe(colours.muted);
	await expect(box.getByTestId('evidence-legend').locator('li')).toHaveText([
		'Title',
		'Counted',
		'Not counted'
	]);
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
		'Text positions: Unavailable (earlier text reader)'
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
	await expect(preview(page).getByTestId('evidence-tag')).toHaveText('Other');
	await expect(preview(page)).toBeInViewport();
	await sentenceUnderBadge(page);
	// One column of detected text at this width, in reading order.
	await grid(page, 1211).scrollIntoViewIfNeeded();
	await grid(page, 1211).click();
	await expect(preview(page).getByTestId('evidence-regions').locator('li')).toHaveCount(4);
	const at = await columnsOf(page);
	expect(new Set(at.map((row) => row.x)).size).toBe(1);
	expect(at.map((row) => row.y)).toEqual([...at.map((row) => row.y)].sort((a, b) => a - b));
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
		const shown = (await preview(page).getByAltText('Previewed poster').boundingBox())!;
		expect(Math.abs(deployed.height - shown.height), `at ${width} px`).toBeLessThan(1);
		expect(Math.abs(deployed.y - shown.y), `at ${width} px`).toBeLessThan(1);
		// The previewed one is still the one marked.
		await expect(preview(page).getByTestId('preview-poster').locator('.frame')).toHaveCSS(
			'outline-style',
			'solid'
		);
		// A poster never downloaded keeps the same height.
		await grid(page, 1216).click();
		const none = (await preview(page).getByTestId('preview-no-file').boundingBox())!;
		expect(Math.abs(none.height - deployed.height), `at ${width} px`).toBeLessThan(3);
		await noSidewaysScroll(page);
	}
});

test('a masked run shows the preview and both tabs, read-only', async ({ page }) => {
	await page.goto('/review/20');
	// The link comes with a second answer, so the whole line is what to wait for.
	await expect(page.getByTestId('read-only')).toHaveText(
		'Read-only: Blind evaluation run Latest run: 11'
	);
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await expect(page.getByRole('tab')).toHaveCount(2);
	await expect(page.getByRole('button', { name: 'Keep the top pick' })).toHaveCount(0);
	// Its designs preview from their cards, one with variants through its popup.
	await page.getByRole('button', { name: 'View variants of design 2' }).click();
	await page.getByTestId('design-dialog').getByTestId('select-variant').click();
	await expect(preview(page).getByTestId('preview-caption')).toHaveText('Preview: #2');
});
