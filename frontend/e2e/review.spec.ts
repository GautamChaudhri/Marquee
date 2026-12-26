import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';
import { answers } from './checks';

// Run 12 (Film 05, the owner's own poster) shows six designs, in rank order:
//   s1: 1201 (rank 1, the pick) and 1203 (1B) · s2: 1202 and 1205 · s3: 1204 and 1208
//   s4: 1206 (never downloaded) · s5: 1207 · c1209 (no stack, no score breakdown)
// It kept a large copy of 1201 and 1203 only.
const RUN12_SHOWN = [1201, 1202, 1204, 1206, 1207, 1209];
const FEEDBACK = '/api/runs/12/feedback';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

function card(page: Page, key: string): Locator {
	return page.getByTestId('order-list').locator(`[data-key="${key}"]`);
}

/** Film 05's poster is the owner's own, so using another asks first: say yes. */
async function confirmReplace(page: Page) {
	await page
		.getByRole('dialog', { name: 'Replace your poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
}

/** Choose a design the way the page offers it, then say yes to replacing the owner's poster:
 *  a lone poster from the preview its card puts it in, a design with variants from its popup. */
async function useDesign(page: Page, key: string) {
	await card(page, key).getByTestId('open-design').waitFor();
	const many = (await card(page, key).getByTestId('variant-count').count()) > 0;
	await card(page, key).getByTestId('open-design').click();
	if (many) await page.getByTestId('design-dialog').getByTestId('use-this-one').click();
	else await page.getByTestId('preview').getByTestId('use-poster').click();
	await confirmReplace(page);
}

/** "Use this poster" on whatever the preview shows. */
async function usePreviewed(page: Page) {
	await page.getByTestId('preview').getByTestId('use-poster').click();
}

/** A popup rises into place as it opens; wait until it has settled before measuring it. */
async function settled(popup: Locator) {
	await popup.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
}

async function lastBody(path = FEEDBACK) {
	const bodies = await receivedBodies(path);
	return bodies[bodies.length - 1]!;
}

/** Drag a card by its handle onto a target, in small steps, as a person would. */
async function drag(page: Page, handle: Locator, target: Locator) {
	await handle.scrollIntoViewIfNeeded();
	const from = (await handle.boundingBox())!;
	const to = (await target.boundingBox())!;
	await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
	await page.mouse.down();
	await page.mouse.move(from.x + from.width / 2 + 5, from.y + from.height / 2 + 5, { steps: 5 });
	await page.mouse.move(to.x + to.width / 2, to.y + to.height / 3, { steps: 20 });
	await page.waitForTimeout(200);
	await page.mouse.up();
	await page.waitForTimeout(300);
}

test('the queue lists the runs waiting, with their pictures and marks', async ({ page }) => {
	await page.goto('/review');
	const rows = page.getByTestId('review-row');
	await expect(rows).toHaveCount(4);
	// The run that finished first is first; one the deploy policy deployed waits in its turn.
	await expect(rows.locator('h2')).toContainText(['Film 05', 'Film 06', 'Film 08', 'Heat']);
	await expect(rows.nth(1)).toContainText('Deployed by: Deploy policy');
	const film05 = rows.filter({ hasText: 'Film 05' });
	await expect(film05).toContainText('Blind');
	// Its counts alone: which run it is, and when it ran, its own page says.
	await expect(film05.getByTestId('queue-meta')).toHaveText('Designs: 6 · Posters: 9');
	const deployed = film05.getByTestId('queue-current').locator('img');
	await expect(deployed).toHaveAttribute('src', /\/api\/movies\/5\/poster\?width=160&v=/);
	await expect(deployed).toHaveAttribute(
		'srcset',
		/\/api\/movies\/5\/poster\?width=160&v=\S+ 160w, \/api\/movies\/5\/poster\?width=320&v=\S+ 320w/
	);
	const pick = film05.getByTestId('queue-design').first().locator('img');
	await expect(pick).toHaveAttribute('src', '/api/runs/12/candidates/1201/image');
	// The captions name the posters; the pictures add no second name, and their link is not
	// read out beside the title and the Review button.
	await expect(deployed).toHaveAttribute('alt', '');
	await expect(pick).toHaveAttribute('alt', '');
	await expect(film05.getByRole('link')).toHaveCount(2);
	await expect(film05.getByRole('link', { name: /^Review Film 05/ })).toHaveCount(0);
	// How many wait is the side menu's number, said once on this screen.
	await expect(page.getByRole('navigation', { name: 'Main' })).toContainText('4');
	// On the page: the menu says how many there are.
	await expect(page.getByRole('main').getByText(/Awaiting review/)).toHaveCount(0);
	await expect(page.getByText('Each answer trains the taste profile.')).toHaveCount(0);

	await film05.getByRole('link', { name: 'Review', exact: true }).click();
	await expect(page).toHaveURL(/\/review\/12$/);
	await expect(page.getByRole('heading', { name: /Film 05/ })).toBeVisible();
});

test('the list says when it fails to load, and Try again loads it', async ({ page }) => {
	await page.goto('/review');
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await failNext('/api/review', 500, 'GET');
	await page.reload();
	const failed = page.getByRole('alert').filter({ hasText: 'Failed to load:' });
	await expect(failed).toContainText('Failed to load: The fake failed this request on purpose');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await expect(failed).toHaveCount(0);
});

test('the queue’s cards stand in two columns, facts on top, and every part opens the run', async ({
	page
}) => {
	await page.goto('/review');
	const rows = page.getByTestId('review-row');
	const first = (await rows.nth(0).boundingBox())!;
	const second = (await rows.nth(1).boundingBox())!;
	expect(Math.abs(first.y - second.y)).toBeLessThan(1);
	expect(second.x).toBeGreaterThan(first.x + first.width - 1);

	// The Review button sits on the title's line, at the card's right.
	const film05 = rows.filter({ hasText: 'Film 05' });
	const heading = film05.getByRole('heading', { name: /Film 05/ });
	const button = film05.getByRole('link', { name: 'Review', exact: true });
	const title = (await heading.boundingBox())!;
	const go = (await button.boundingBox())!;
	expect(go.y).toBeLessThan(title.y + title.height);
	expect(go.x).toBeGreaterThan(title.x + title.width);

	// Below the facts, one row of small posters from the left: the current poster, then the
	// run's best designs in rank order (one poster a design, as the review page shows them).
	// Run 12 ranks six designs; the fourth was never downloaded. A card this narrow (1280 px
	// window) has six slots, so the sixth design waits for a wider card.
	const current = film05.getByTestId('queue-current');
	await expect(current.locator('figcaption')).toHaveText('Current');
	const designs = film05.getByTestId('queue-design');
	await expect(designs).toHaveCount(6);
	await expect(designs.locator('figcaption')).toHaveText([
		'Top pick',
		'#2',
		'#3',
		'#4',
		'#5',
		'#6'
	]);
	const images = ['1201', '1202', '1204', null, '1207', '1209'];
	for (const [i, id] of images.entries()) {
		if (id === null) await expect(designs.nth(i)).toContainText('File not downloaded');
		else
			await expect(designs.nth(i).locator('img')).toHaveAttribute(
				'src',
				`/api/runs/12/candidates/${id}/image`
			);
	}
	await expect(designs.filter({ visible: true })).toHaveCount(5);
	await expect(designs.nth(5)).toBeHidden();
	const card = (await film05.boundingBox())!;
	const now = (await current.boundingBox())!;
	expect(now.y).toBeGreaterThan(go.y + go.height);
	expect(now.x - card.x).toBeLessThan(20);
	expect(now.width).toBeLessThan(card.width / 5);
	for (let i = 0; i < 5; i++) {
		const box = (await designs.nth(i).boundingBox())!;
		expect(Math.abs(box.width - now.width)).toBeLessThan(1);
		expect(Math.abs(box.y - now.y)).toBeLessThan(1);
		expect(box.x).toBeGreaterThan(now.x + now.width);
	}
	const fifth = (await designs.nth(4).boundingBox())!;
	expect(fifth.x + fifth.width).toBeLessThanOrEqual(card.x + card.width);

	// A run with fewer designs shows what it has, the same size, from the same left edge; one
	// that ranked nothing shows no top pick, and says so once, in the row.
	const film06 = rows.filter({ hasText: 'Film 06' });
	await expect(film06.getByTestId('queue-design')).toHaveCount(3);
	const card06 = (await film06.boundingBox())!;
	const now06 = (await film06.getByTestId('queue-current').locator('img').boundingBox())!;
	const last06 = (await film06.getByTestId('queue-design').nth(2).boundingBox())!;
	expect(Math.abs(now06.x - card06.x - (now.x - card.x))).toBeLessThan(1);
	expect(Math.abs(last06.width - now.width)).toBeLessThan(1);
	// Two designs short of five: their two slots stay empty at the right.
	expect(card06.x + card06.width - (last06.x + last06.width)).toBeGreaterThan(2 * now.width);
	const film08 = rows.filter({ hasText: 'Film 08' });
	await expect(film08.getByTestId('queue-design')).toHaveCount(0);
	await expect(film08.getByTestId('queue-nothing')).toHaveText('No ranked posters');
	await expect(
		film08.getByRole('paragraph').filter({ hasText: 'No ranked posters' })
	).toBeVisible();
	// It ranked nothing, so there is nothing to count, and no empty line in its place.
	await expect(film08.getByTestId('queue-meta')).toHaveCount(0);

	// A wider card has room for seven slots: the sixth design shows, every poster the same
	// size, still in one row inside the card.
	await page.setViewportSize({ width: 1920, height: 900 });
	await expect(designs.filter({ visible: true })).toHaveCount(6);
	const wide = (await film05.boundingBox())!;
	const wideNow = (await current.boundingBox())!;
	const sixth = (await designs.nth(5).boundingBox())!;
	expect(Math.abs(sixth.width - wideNow.width)).toBeLessThan(1);
	expect(Math.abs(sixth.y - wideNow.y)).toBeLessThan(1);
	expect(sixth.x + sixth.width).toBeLessThanOrEqual(wide.x + wide.width);
	await page.setViewportSize({ width: 1280, height: 720 });

	for (const part of [
		current.locator('img'),
		designs.nth(0).locator('img'),
		designs.nth(2).locator('img'),
		heading.getByRole('link'),
		button
	]) {
		await page.goto('/review');
		await part.click();
		await expect(page).toHaveURL(/\/review\/12$/);
	}
});

test('the cards of one row line up, with marks or without', async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	// Marks on every other card, so each row has one with and one without.
	await answers(page, '**/api/review', (body) =>
		body.items.forEach((item: { blind: boolean; policy_deployed: boolean }, i: number) =>
			Object.assign(item, { blind: i % 2 === 0, policy_deployed: false })
		)
	);
	await page.goto('/review');
	const cards = page.getByTestId('review-row');
	await expect(cards).toHaveCount(4);
	await expect(page.getByText('Blind', { exact: true })).toHaveCount(2);
	const at = await cards.evaluateAll((els) =>
		els.map((el) => ({
			top: Math.round(el.getBoundingClientRect().top),
			height: Math.round(el.getBoundingClientRect().height),
			posters: Math.round(el.querySelector('.pictures')!.getBoundingClientRect().top)
		}))
	);
	expect(at[0]).toEqual(at[1]);
	expect(at[2]).toEqual(at[3]);
	expect(at[2]!.top).toBeGreaterThan(at[0]!.top);
});

test('the gallery shows each run’s top pick alone, opens its review, and is remembered', async ({
	page
}) => {
	await page.goto('/review');
	const views = page.getByRole('group', { name: 'View', exact: true });
	await expect(views.getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');
	await views.getByRole('button', { name: 'Gallery' }).click();
	await expect(views.getByRole('button', { name: 'Gallery' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(page.getByTestId('review-row')).toHaveCount(0);
	const tiles = page.getByTestId('review-tile');
	await expect(tiles).toHaveCount(4);
	await expect(tiles).toContainText(['Film 05', 'Film 06', 'Film 08', 'Heat']);
	await expect(tiles.nth(1)).toContainText('Deployed by: Deploy policy');
	const film05 = tiles.filter({ hasText: 'Film 05' });
	await expect(film05).toContainText('Blind');
	await expect(film05.locator('img')).toHaveCount(1);
	await expect(film05.locator('img')).toHaveAttribute('src', '/api/runs/12/candidates/1201/image');
	await expect(tiles.filter({ hasText: 'Film 08' })).toContainText('No ranked posters');
	// Read out by its title first, then its counts.
	await expect(film05.getByRole('link')).toHaveAccessibleName(
		/^Film 05\s*1955\s*Designs: 6\s*Posters: 9/
	);

	// No dot on the poster here. Under it, above the title: how many designs the run's
	// ranked posters make, and how many posters, in two different quiet colours.
	await expect(film05.getByTestId('ranked-count')).toHaveCount(0);
	const counts = film05.getByTestId('tile-counts');
	await expect(counts).toHaveText('Designs: 6 · Posters: 9');
	// A run that ranked nothing says so in its box, not again as counts of none.
	await expect(tiles.filter({ hasText: 'Film 08' }).getByTestId('tile-counts')).toHaveCount(0);
	const colour = (cls: string) => counts.locator(cls).evaluate((el) => getComputedStyle(el).color);
	expect(await colour('.designs')).not.toBe(await colour('.posters'));
	const line = (await counts.boundingBox())!;
	const frame = (await film05.locator('img').boundingBox())!;
	const name = (await film05.getByText('Film 05').boundingBox())!;
	expect(line.y).toBeGreaterThanOrEqual(frame.y + frame.height);
	expect(name.y).toBeGreaterThanOrEqual(line.y + line.height - 1);

	await page.reload();
	await expect(page.getByTestId('review-tile')).toHaveCount(4);
	await film05.click();
	await expect(page).toHaveURL(/\/review\/12$/);

	await page.goto('/review');
	await page.getByRole('button', { name: 'List' }).click();
	await expect(page.getByTestId('review-row')).toHaveCount(4);
	await page.reload();
	await expect(page.getByTestId('review-row')).toHaveCount(4);
});

test('an empty queue says so', async ({ page }) => {
	await resetBackend({ review: 'none', idle: true });
	await page.goto('/review');
	await expect(page.getByText('No runs awaiting review', { exact: true })).toBeVisible();
});

test('the panel shows one card per design, the pick marked', async ({ page }) => {
	await page.goto('/review/12');
	const cards = page.getByTestId('order-list').getByTestId('review-card');
	await expect(cards).toHaveCount(6);
	await expect(cards.first()).toContainText('Top pick');
	// The engine's order needs no sentence, and the heading no "best first".
	await expect(page.getByTestId('ranking-line')).toHaveText('');
	await expect(page.getByRole('heading', { name: 'Your ranking', exact: true })).toBeVisible();
	// One rank on a card: the design's place in the order, counted from 1 with no gaps.
	await expect(page.getByTestId('order-list').getByTestId('design-rank')).toHaveText([
		'#1',
		'#2',
		'#3',
		'#4',
		'#5',
		'#6'
	]);
	// A yellow dot counts the variants, on the designs that have more than one.
	const dots = page.getByTestId('order-list').getByTestId('variant-count');
	await expect(dots).toHaveCount(3);
	await expect(cards.first().getByTestId('variant-count')).toHaveText('Variants: 2');
	await expect(card(page, 's5').getByTestId('variant-count')).toHaveCount(0);
	// A design never downloaded cannot be disliked.
	const never = card(page, 's4');
	await expect(never).toContainText('File not downloaded');
	await expect(never.getByRole('button', { name: /^Dislike / })).toBeDisabled();
	// A card has no magnifier (that is in the popup), and its handle is at the bottom right.
	await expect(page.getByTestId('order-list').getByRole('button', { name: /^Zoom / })).toHaveCount(
		0
	);
	const grip = (await cards
		.first()
		.getByRole('button', { name: /^Drag / })
		.boundingBox())!;
	const poster = (await cards.first().locator('img').boundingBox())!;
	expect(grip.x + grip.width / 2).toBeGreaterThan(poster.x + poster.width / 2);
	expect(grip.y + grip.height / 2).toBeGreaterThan(poster.y + poster.height / 2);
	// The handle shows only while the pointer is on its poster.
	const handle = cards.first().getByRole('button', { name: /^Drag / });
	const other = cards.nth(1).getByRole('button', { name: /^Drag / });
	await page.mouse.move(0, 0);
	await expect(handle).toHaveCSS('opacity', '0');
	await cards.first().locator('img').hover();
	await expect(handle).toHaveCSS('opacity', '1');
	await expect(other).toHaveCSS('opacity', '0');
	// No card chooses a poster by itself: that is done in the popup.
	await expect(page.getByTestId('order-list').getByRole('button', { name: /^Use / })).toHaveCount(
		0
	);
	// Images are the 500 px files, lazy, with their size set.
	const image = cards.first().locator('img');
	await expect(image).toHaveAttribute('src', '/api/runs/12/candidates/1201/image');
	await expect(image).toHaveAttribute('loading', 'lazy');
	await expect(image).toHaveAttribute('width', '500');
	await expect(image).toHaveAttribute('height', '750');
});

test('every card is the same height and carries its score as a bar', async ({ page }) => {
	await page.goto('/review/12');
	const cards = page.getByTestId('order-list').getByTestId('review-card');
	await expect(cards).toHaveCount(6);
	const boxes = await cards.evaluateAll((list) =>
		list.map((el) => {
			const box = el.getBoundingClientRect();
			return { top: Math.round(box.top), height: Math.round(box.height) };
		})
	);
	// With and without variants, with and without a picture: one height, one row.
	expect(new Set(boxes.map((box) => box.height)).size).toBe(1);
	expect(new Set(boxes.map((box) => box.top)).size).toBe(1);

	// The pick's bar: four families, together as wide as its score (0.93 of the track).
	const bar = cards.first().getByTestId('score-bar');
	await expect(bar).toHaveAttribute(
		'aria-label',
		'Score breakdown: Taste: 0.37 · Appearance: 0.19 · Content: 0.23 · Metadata: 0.14'
	);
	const filled = await bar.evaluate((el) => {
		const track = el.getBoundingClientRect().width;
		const segments = [...el.children].map((child) => child.getBoundingClientRect().width);
		return { count: segments.length, share: segments.reduce((sum, w) => sum + w, 0) / track };
	});
	expect(filled.count).toBe(4);
	expect(filled.share).toBeGreaterThan(0.9);
	expect(filled.share).toBeLessThan(0.96);
	// A run that kept no breakdown for a poster shows an empty bar, at the same height.
	await expect(card(page, 'c1209').getByTestId('score-bar')).toHaveAttribute(
		'aria-label',
		'No score breakdown'
	);
	await expect(card(page, 'c1209').getByTestId('score-bar').locator('span')).toHaveCount(0);
});

test('Use this poster on the top pick asks before replacing the owner’s poster, then says what happened', async ({
	page
}) => {
	await page.goto('/review/12');
	// The preview opens on the top pick; the old answer block is gone.
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await expect(page.getByRole('button', { name: 'Keep the top pick' })).toHaveCount(0);
	await expect(page.getByTestId('deploy-checkbox')).toHaveCount(0);
	await usePreviewed(page);
	const dialog = page.getByRole('dialog', { name: 'Replace your poster?' });
	await expect(dialog).toContainText('The current poster is backed up');
	await dialog.getByRole('button', { name: 'Use this poster' }).click();

	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Answer 1 recorded · Top pick kept');
	await expect(result.getByTestId('deploy-job')).toContainText('Succeeded', { timeout: 10_000 });
	// The movie already has a liked poster, so keeping the top pick changes no exemplar.
	await expect(result).not.toContainText('Taste rebuild');
	await expect(result).toContainText('No profile changes');
	const body = await lastBody();
	expect(body).toEqual({
		action: 'approval',
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
	// The Review entry's number is read again after an answer.
	await expect(page.getByRole('navigation', { name: 'Main' })).toContainText('3');
});

test('Use this poster on another design sends that design, and always writes it', async ({
	page
}) => {
	await page.goto('/review/12');
	await useDesign(page, 's2');
	// The popup closes with the choice.
	await expect(page.getByTestId('design-dialog')).toHaveCount(0);
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Other poster chosen');
	await expect(result.getByTestId('deploy-job')).toContainText('Succeeded', { timeout: 10_000 });
	await expect(result.getByTestId('rebuild-job')).toContainText(
		/^Taste rebuild: Succeeded · Job \d+/,
		{
			timeout: 10_000
		}
	);
	await expect(result.getByTestId('exemplar-changes')).toContainText('Added');
	await expect(result.getByTestId('exemplar-changes')).toContainText('Removed');
	expect(await lastBody()).toEqual({
		action: 'override',
		candidate_id: 1202,
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
});

test('the disliked designs are a heading and a drop area, and each card prints its score as one', async ({
	page
}) => {
	await page.goto('/review/12');
	const pile = page.getByTestId('hate-pile');
	await expect(page.getByRole('heading', { name: 'Disliked designs', exact: true })).toBeVisible();
	await expect(pile).toHaveAccessibleName('Disliked designs');
	expect((await pile.boundingBox())!.height).toBeGreaterThan(40);
	await expect(page.getByText('Nothing disliked')).toHaveCount(0);
	await expect(page.getByText('designs you do not want')).toHaveCount(0);
	await expect(card(page, 's1')).toContainText('#1');
	await expect(card(page, 's1')).toContainText('Score: 0.930');
});

test('another variant of a stack can be the one its card shows and sends', async ({ page }) => {
	await page.goto('/review/12');
	const first = card(page, 's1');
	await first.getByTestId('open-design').click();
	const dialog = page.getByTestId('design-dialog');
	await expect(dialog.getByRole('heading', { name: 'Design 1' })).toBeVisible();
	// The header is the design's name alone, and the score says nothing the footer says.
	await expect(dialog.locator('header')).toHaveText('Design 1');
	await expect(dialog.getByTestId('design-scores')).not.toContainText('Variant');
	await expect(dialog.getByTestId('design-scores')).toContainText('Score: 0.930');
	// Inside the popup the variants are numbered within their design.
	const variants = dialog.getByTestId('variant');
	await expect(variants).toHaveCount(2);
	await expect(variants.nth(0)).toContainText('#1');
	await expect(variants.nth(1)).toContainText('#2');
	await expect(variants.nth(0)).toContainText('Score: 0.930');
	await expect(variants.nth(0)).toHaveAttribute('data-candidate', '1201');
	await expect(dialog.getByRole('button', { name: 'Select variant 1' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(dialog.getByTestId('design-selection')).toHaveText('Selected variant: 1 of 2');
	// The card's badge says it is the top pick; the popup does not say it again.
	await expect(dialog.getByTestId('design-detail')).not.toContainText('top pick');

	await dialog.getByRole('button', { name: 'Select variant 2' }).click();
	await expect(dialog.getByRole('button', { name: 'Select variant 2' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(dialog.getByTestId('design-selection')).toHaveText('Selected variant: 2 of 2');
	await expect(dialog.getByTestId('design-detail')).toContainText('0.890');
	// The selected variant is the one the card behind shows from now on.
	await expect(first).toHaveAttribute('data-candidate', '1203');
	// The proxy answers only after the backend has the body, so wait for that answer.
	const answered = page.waitForResponse(
		(response) =>
			response.request().method() === 'POST' && new URL(response.url()).pathname === FEEDBACK
	);
	await dialog.getByTestId('use-this-one').click();
	await confirmReplace(page);
	await answered;
	const body = await lastBody();
	expect(body.candidate_id).toBe(1203);
	expect(body.shown).toEqual([1203, 1202, 1204, 1206, 1207, 1209]);
});

test('Use this poster on the top pick from its popup keeps the top pick', async ({ page }) => {
	await page.goto('/review/12');
	await useDesign(page, 's1');
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Top pick kept');
	expect((await lastBody()).action).toBe('approval');
	expect((await lastBody()).deploy).toBe(true);
});

test('a lone poster goes into the preview without a popup, and is chosen from there', async ({
	page
}) => {
	await page.goto('/review/12');
	const dialog = page.getByTestId('design-dialog');
	await card(page, 's5').getByTestId('open-design').click();
	// No popup: the poster is in the preview, its card marked, and the preview chooses it.
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #5');
	await expect(card(page, 's5')).toHaveAttribute('aria-current', 'true');
	await expect(card(page, 's1')).not.toHaveAttribute('aria-current', 'true');
	await expect(page.getByTestId('see-variants')).toHaveCount(0);
	// Its score, part by part, the largest first.
	const rows = page.getByTestId('preview').getByTestId('score-breakdown').locator('tbody tr');
	await expect(rows).toHaveCount(4);
	await expect(rows.first()).toContainText('Taste match');
	await expect(rows.first()).toContainText('+0.32');
	await expect(rows.nth(1)).toContainText('Faces');
	// Eight lines or fewer: no button to show more.
	await expect(page.getByTestId('preview').getByTestId('score-breakdown-more')).toHaveCount(0);

	await usePreviewed(page);
	await confirmReplace(page);
	await expect(page.getByTestId('answer-result')).toContainText('Other poster chosen');
	expect((await lastBody()).candidate_id).toBe(1207);

	// A design with variants opens its popup, sized to it: the poster with its score and
	// details beside it, the variants in a row under them, and its three buttons.
	await card(page, 's1').getByTestId('open-design').click();
	const selected = dialog.getByTestId('selected-poster');
	await expect(selected).toHaveAttribute('src', '/api/runs/12/candidates/1201/image/large');
	await expect(dialog.getByTestId('poster-resolution')).toHaveText('1000 × 1500 px');
	const poster = (await selected.boundingBox())!;
	const scores = (await dialog.getByTestId('design-scores').boundingBox())!;
	const row = (await dialog.getByTestId('variants').boundingBox())!;
	const tile = (await dialog.getByTestId('variant').first().boundingBox())!;
	expect(scores.x).toBeGreaterThanOrEqual(poster.x + poster.width);
	expect(row.y).toBeGreaterThanOrEqual(poster.y + poster.height);
	expect(poster.width).toBeGreaterThan(tile.width * 1.5);
	await expect(dialog.getByRole('button', { name: 'Dislike this design' })).toHaveText('Dislike');
	await expect(dialog.getByRole('button', { name: 'Preview', exact: true })).toBeVisible();
	await expect(dialog.getByTestId('use-this-one')).toHaveText('Use this poster');
});

test('a score of more than eight parts shows the largest eight until Show all, in the popup and the preview', async ({
	page
}) => {
	await page.goto('/review/12');
	// Design 3's first variant (1204) has eleven parts; its second (1208) has four.
	const dialog = page.getByTestId('design-dialog');
	await card(page, 's3').getByTestId('open-design').click();
	const inPopup = dialog.getByTestId('score-breakdown').locator('tbody tr');
	const popupMore = dialog.getByTestId('score-breakdown-more');
	await expect(inPopup).toHaveCount(8);
	await expect(inPopup.last()).toContainText('Sharpness');
	await expect(popupMore).toHaveText('Show all 11');
	await expect(popupMore).toHaveAttribute('aria-expanded', 'false');
	await popupMore.click();
	await expect(inPopup).toHaveCount(11);
	await expect(inPopup.last()).toContainText('Learned correction');
	await expect(popupMore).toHaveText('Show fewer');
	await expect(popupMore).toHaveAttribute('aria-expanded', 'true');
	// Another variant: four lines and no button; back on the first, the list is closed again.
	await dialog.getByRole('button', { name: 'Select variant 2' }).click();
	await expect(inPopup).toHaveCount(4);
	await expect(popupMore).toHaveCount(0);
	await dialog.getByRole('button', { name: 'Select variant 1' }).click();
	await expect(inPopup).toHaveCount(8);
	await expect(popupMore).toHaveText('Show all 11');
	await dialog.getByTestId('select-variant').click();
	await expect(dialog).toHaveCount(0);

	// In the preview, the same, opened from the keyboard.
	const box = page.getByTestId('preview');
	const rows = box.getByTestId('score-breakdown').locator('tbody tr');
	const more = box.getByTestId('score-breakdown-more');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #3');
	await expect(rows).toHaveCount(8);
	await more.focus();
	await page.keyboard.press('Enter');
	await expect(rows).toHaveCount(11);
	await expect(more).toHaveAttribute('aria-expanded', 'true');
	await page.keyboard.press('Space');
	await expect(rows).toHaveCount(8);
	await expect(more).toHaveAttribute('aria-expanded', 'false');
	await more.click();
	await expect(rows).toHaveCount(11);

	// Previewing another poster closes it: back on 1204 it shows eight again.
	await card(page, 's5').getByTestId('open-design').click();
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #5');
	await expect(more).toHaveCount(0);
	await card(page, 's3').getByTestId('open-design').click();
	await dialog.getByTestId('select-variant').click();
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #3');
	await expect(rows).toHaveCount(8);
	await expect(more).toHaveText('Show all 11');
});

test('each score line’s bar follows what it added, against the largest part', async ({ page }) => {
	await page.goto('/review/12');
	await card(page, 's3').getByTestId('open-design').click();
	await page.getByTestId('design-dialog').getByTestId('select-variant').click();
	const box = page.getByTestId('preview');
	await box.getByTestId('score-breakdown-more').click();
	const rows = box.getByTestId('score-breakdown').locator('tbody tr');
	await expect(rows).toHaveCount(11);

	/** A row's bar as a share of its track, or null when it has none. */
	async function share(label: string): Promise<number | null> {
		const row = rows.filter({ has: page.getByRole('rowheader', { name: label, exact: true }) });
		const track = (await row.getByTestId('score-track').boundingBox())!;
		if ((await row.getByTestId('score-fill').count()) === 0) return null;
		const fill = (await row.getByTestId('score-fill').boundingBox())!;
		return fill.width / track.width;
	}
	// The largest part is the full width; the rest follow their numbers (0.30, 0.20, 0.03 of
	// the score), whatever their values: Title colour did best of all and adds little.
	expect(await share('Taste match')).toBeCloseTo(1, 2);
	expect(await share('Faces')).toBeCloseTo(0.2 / 0.3, 2);
	expect(await share('Title color')).toBeCloseTo(0.03 / 0.3, 2);
	await expect(rows.filter({ hasText: 'Title color' })).toContainText('+0.03');
	// Taking something away: no bar, and its number as before.
	expect(await share('Learned correction')).toBeNull();
	await expect(rows.last()).toContainText('−0.00');
});

test('a design that cannot be chosen says so, and the popup can dislike or return one', async ({
	page
}) => {
	await page.goto('/review/12');
	const dialog = page.getByTestId('design-dialog');
	const box = page.getByTestId('preview');
	// Never downloaded (a lone poster): the preview says so, and it cannot be used.
	await card(page, 's4').getByTestId('open-design').click();
	await expect(dialog).toHaveCount(0);
	await expect(box.getByTestId('preview-no-file')).toContainText('File not downloaded');
	await expect(box.getByTestId('use-poster')).toBeDisabled();
	await expect(card(page, 's4').getByRole('button', { name: /^Dislike / })).toBeDisabled();
	// A poster with no breakdown says so.
	await card(page, 'c1209').getByTestId('open-design').click();
	await expect(box.getByTestId('score-breakdown-none')).toBeVisible();

	// Disliking from the popup closes it and moves the design to the disliked.
	await card(page, 's3').getByTestId('open-design').click();
	await dialog.getByRole('button', { name: 'Dislike this design' }).click();
	await expect(dialog).toHaveCount(0);
	const pile = page.getByTestId('hate-pile').getByTestId('review-card');
	await expect(pile).toHaveCount(1);
	await expect(pile.first()).toContainText('Disliked');
	// The order closes up: no gap is left where it stood.
	await expect(page.getByTestId('order-list').getByTestId('design-rank')).toHaveText([
		'#1',
		'#2',
		'#3',
		'#4',
		'#5'
	]);
	await pile.first().getByTestId('open-design').click();
	await expect(dialog.getByRole('heading', { name: 'Disliked design 1' })).toBeVisible();
	await dialog.getByRole('button', { name: 'Return to ranking' }).click();
	await expect(dialog).toHaveCount(0);
	await expect(pile).toHaveCount(0);
});

test('the popup is a gallery: many variants fit, and a click on the backdrop closes it', async ({
	page
}) => {
	await page.goto('/review/12');
	await card(page, 's2').getByTestId('open-design').click();
	const dialog = page.getByTestId('design-dialog');
	const tiles = dialog.getByTestId('variant');
	await expect(tiles).toHaveCount(2);
	// Small posters, so a design with many variants shows a whole row of them at once.
	const gallery = (await dialog.getByTestId('variants').boundingBox())!;
	const tile = (await tiles.first().boundingBox())!;
	expect(tile.width).toBeLessThan(200);
	expect(Math.floor(gallery.width / tile.width)).toBeGreaterThanOrEqual(4);
	// Every variant keeps its magnifier and its own score bar.
	await expect(dialog.getByRole('button', { name: /^Zoom variant/ })).toHaveCount(2);
	// A magnifier shows only while the pointer is on its poster.
	const glass = dialog.getByRole('button', { name: 'Zoom variant 2' });
	await dialog.getByRole('heading').hover();
	const shown = glass.locator('..');
	await expect(shown).toHaveCSS('opacity', '0');
	await tiles.nth(1).locator('img').hover();
	await expect(shown).toHaveCSS('opacity', '1');
	await expect(dialog.getByTestId('zoom').locator('..')).toHaveCSS('opacity', '0');
	await expect(tiles.getByTestId('score-bar')).toHaveCount(2);

	await page.mouse.click(8, 8);
	await expect(dialog).toHaveCount(0);
});

test('a popup holds the page still, and a long gallery scrolls inside it', async ({ page }) => {
	await resetBackend({ review: 'many' });
	await page.goto('/review/12');
	const scrollY = () => page.evaluate(() => window.scrollY);
	const viewport = page.viewportSize()!;
	// The page itself is longer than the window and scrolls, once its cards are drawn: before
	// that there is nothing to scroll, and the wheel is turned only once.
	await expect(card(page, 's6')).toBeVisible();
	await page.mouse.move(viewport.width / 2, viewport.height / 2);
	await page.mouse.wheel(0, 200);
	await expect.poll(scrollY).toBeGreaterThan(0);
	// The preview stands above the cards: bring the card on screen first, so the click below
	// does not scroll the page to reach it.
	await card(page, 's6').getByTestId('open-design').scrollIntoViewIfNeeded();
	const before = await scrollY();

	await card(page, 's6').getByTestId('open-design').click();
	const dialog = page.getByTestId('design-dialog');
	await expect(dialog.getByTestId('variant')).toHaveCount(24);
	await expect(page.locator('html')).toHaveClass(/mq-modal-open/);
	// The whole popup is on screen, with the button that chooses a poster.
	await settled(dialog);
	const panel = (await dialog.boundingBox())!;
	expect(panel.y).toBeGreaterThanOrEqual(0);
	expect(panel.y + panel.height).toBeLessThanOrEqual(viewport.height);
	await expect(dialog.getByTestId('use-this-one')).toBeInViewport();
	// The poster and its details stand on top, the row of variants under them.
	const gallery = dialog.getByTestId('variants');
	const detail = (await dialog.getByTestId('design-detail').boundingBox())!;
	const galleryBox = (await gallery.boundingBox())!;
	expect(detail.y + detail.height).toBeLessThanOrEqual(galleryBox.y);
	// 24 variants do not fit: the row is what scrolls, sideways, and nothing else moves.
	const scroller = () =>
		gallery.evaluate((el) => ({ top: el.scrollLeft, room: el.scrollWidth - el.clientWidth }));
	expect((await scroller()).room).toBeGreaterThan(100);
	await page.mouse.move(galleryBox.x + galleryBox.width / 2, galleryBox.y + galleryBox.height / 2);
	await page.mouse.wheel(400, 0);
	await expect.poll(async () => (await scroller()).top).toBeGreaterThan(0);
	expect(await scrollY()).toBe(before);
	expect((await dialog.boundingBox())!.y).toBe(panel.y);
	await expect(dialog.getByRole('heading', { name: 'Design 6' })).toBeInViewport();
	await expect(dialog.getByTestId('use-this-one')).toBeInViewport();
	// Scrolled to its end, the row does not hand the wheel on to the page.
	await page.mouse.wheel(20_000, 0);
	await expect.poll(async () => (await scroller()).room - (await scroller()).top).toBeLessThan(2);
	await page.mouse.wheel(0, 400);
	// Nor does the wheel over the score details, or over the dimmed page.
	await page.mouse.move(detail.x + detail.width / 2, detail.y + detail.height / 2);
	await page.mouse.wheel(0, 400);
	await page.mouse.move(6, viewport.height / 2);
	await page.mouse.wheel(0, 400);
	await page.waitForTimeout(150);
	expect(await scrollY()).toBe(before);
	// The last variant can be reached and chosen from.
	await dialog.getByRole('button', { name: 'Select variant 24' }).click();
	await expect(dialog.getByTestId('design-selection')).toHaveText('Selected variant: 24 of 24');

	// Closed, the page scrolls again.
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
	await expect(page.locator('html')).not.toHaveClass(/mq-modal-open/);
	await page.mouse.move(viewport.width / 2, viewport.height / 2);
	await page.mouse.wheel(0, 200);
	await expect.poll(scrollY).toBeGreaterThan(before);
});

test('the magnifier shows one poster large and steps through its design', async ({ page }) => {
	await page.goto('/review/12');
	const lightbox = page.getByTestId('lightbox');
	const image = lightbox.getByTestId('lightbox-image');
	const caption = lightbox.getByTestId('lightbox-caption');

	const dialog = page.getByTestId('design-dialog');
	// From the popup's selected poster: the run's large copy when it kept one.
	await card(page, 's1').getByTestId('open-design').click();
	await dialog.getByTestId('zoom').click();
	await expect(image).toHaveAttribute('src', '/api/runs/12/candidates/1201/image/large');
	await expect(caption).toHaveText('Design 1 · Variant 1 of 2 · Score: 0.930 · 1000 × 1500 px');
	// The copy is 1000 by 1500 px, far taller than the window: it is scaled down to fit, whole
	// and in its own shape, and is still much larger than on its card.
	await expect(image).toHaveJSProperty('naturalHeight', 1500);
	await settled(lightbox);
	const shown = (await image.boundingBox())!;
	const viewport = page.viewportSize()!;
	expect(shown.height).toBeGreaterThan(viewport.height * 0.7);
	expect(shown.y).toBeGreaterThanOrEqual(0);
	expect(shown.y + shown.height).toBeLessThanOrEqual(viewport.height);
	expect(shown.x).toBeGreaterThanOrEqual(0);
	expect(shown.x + shown.width).toBeLessThanOrEqual(viewport.width);
	expect(shown.width / shown.height).toBeCloseTo(2 / 3, 1);
	// The caption under it is on screen too.
	const captionBox = (await caption.boundingBox())!;
	expect(captionBox.y + captionBox.height).toBeLessThanOrEqual(viewport.height);
	// The arrows, on the keyboard and on screen, go round the design's variants.
	await page.keyboard.press('ArrowRight');
	await expect(image).toHaveAttribute('data-candidate', '1203');
	await expect(caption).toHaveText('Design 1 · Variant 2 of 2 · Score: 0.890 · 1000 × 1500 px');
	await lightbox.getByRole('button', { name: 'Next variant' }).click();
	await expect(image).toHaveAttribute('data-candidate', '1201');
	await page.keyboard.press('ArrowLeft');
	await expect(image).toHaveAttribute('data-candidate', '1203');
	await page.keyboard.press('Escape');
	await expect(lightbox).toHaveCount(0);
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);

	// A run that kept no large copy shows its 500 px file, at the same size on screen, and
	// the caption gives that file's own resolution. A lone poster has no popup: the preview's
	// magnifier shows it.
	await card(page, 's5').getByTestId('open-design').click();
	await page.getByTestId('preview').getByTestId('preview-zoom').click();
	await expect(image).toHaveAttribute('src', '/api/runs/12/candidates/1207/image');
	await settled(lightbox);
	const small = (await image.boundingBox())!;
	expect(Math.abs(small.height - shown.height)).toBeLessThanOrEqual(1);
	// The fake backend's small file is 2 by 3 px.
	await expect(caption).toHaveText('Design 5 · Score: 0.810 · 2 × 3 px');
	await expect(lightbox.getByRole('button', { name: 'Next variant' })).toHaveCount(0);
	await lightbox.getByTestId('lightbox-close').click();
	await expect(lightbox).toHaveCount(0);

	// From a variant: it opens over the popup, and Escape closes one layer at a time.
	await card(page, 's2').getByTestId('open-design').click();
	await dialog.getByRole('button', { name: 'Zoom variant 2' }).click();
	await expect(image).toHaveAttribute('data-candidate', '1205');
	await page.keyboard.press('Escape');
	await expect(lightbox).toHaveCount(0);
	await expect(dialog).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
});

test('a saved ranking: reorder and dislike with buttons, save, use a poster, send the ranking', async ({
	page
}) => {
	await page.goto('/review/12');
	// Nothing to save while the order is the engine's.
	await expect(page.getByTestId('save-ranking')).toHaveCount(0);
	await card(page, 's3')
		.getByRole('button', { name: /^Move .* up$/ })
		.click();
	await expect(page.getByTestId('save-ranking')).toHaveText('Save ranking');
	await card(page, 's3')
		.getByRole('button', { name: /^Move .* up$/ })
		.click();
	await card(page, 's2')
		.getByRole('button', { name: /^Dislike / })
		.click();
	await card(page, 's5')
		.getByRole('button', { name: /^Dislike / })
		.click();
	await expect(page.getByTestId('hate-pile').getByTestId('review-card')).toHaveCount(2);
	await expect(page.getByTestId('ranking-line')).toHaveText('Ranking changed · Disliked: 2');
	// Return one and dislike it again: it goes to the end of the order, then back.
	await page
		.getByTestId('hate-pile')
		.getByRole('button', { name: 'Return disliked design 2 to ranking' })
		.click();
	await card(page, 's5')
		.getByRole('button', { name: /^Dislike / })
		.click();

	// Saved, the ranking is locked until Edit, and the preview says it goes with the poster.
	await page.getByTestId('save-ranking').click();
	await expect(page.getByTestId('ranking-saved')).toHaveText('Saved');
	await expect(card(page, 's1').getByRole('button', { name: /^Dislike / })).toBeDisabled();
	await expect(page.getByTestId('ranking-note')).toHaveCount(0);
	// The design now at the top goes in the preview (from its popup), and is used.
	await card(page, 's3').getByTestId('open-design').click();
	await page
		.getByTestId('design-dialog')
		.getByRole('button', { name: 'Preview', exact: true })
		.click();
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #1');
	await usePreviewed(page);
	const dialog = page.getByRole('dialog', { name: 'Use this poster and the saved ranking?' });
	await expect(dialog).toContainText(
		'Replaces the current poster with the selected poster. The current poster is backed up first.'
	);
	await expect(dialog).toContainText(
		'Disliked designs in ranks 1–10 are learned as disliked, 8 per movie at most.'
	);
	await dialog.getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('Ranked: 4 designs');
	expect(await lastBody()).toEqual({
		action: 'rank',
		order: [1204, 1201, 1206, 1209],
		hated: [1202, 1207],
		shown: RUN12_SHOWN,
		deploy: true,
		idempotency_key: expect.stringMatching(UUID)
	});
});

test('a design can be dragged to a new place and into the disliked designs', async ({ page }) => {
	await page.goto('/review/12');
	await drag(page, card(page, 'c1209').getByRole('button', { name: /^Drag / }), card(page, 's1'));
	await expect(page.getByTestId('order-list').getByTestId('review-card').first()).toHaveAttribute(
		'data-key',
		'c1209'
	);
	await drag(
		page,
		card(page, 's2').getByRole('button', { name: /^Drag / }),
		page.getByTestId('hate-pile')
	);
	await expect(page.getByTestId('hate-pile').getByTestId('review-card')).toHaveCount(1);
	await page.getByTestId('save-ranking').click();
	// The design dragged to the top goes in the preview and is used with the ranking.
	await card(page, 'c1209').getByTestId('open-design').click();
	await usePreviewed(page);
	await page
		.getByRole('dialog', { name: 'Use this poster and the saved ranking?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	const body = await lastBody();
	expect(body.order).toEqual([1209, 1201, 1204, 1206, 1207]);
	expect(body.hated).toEqual([1202]);
});

test('the panel works from the keyboard alone', async ({ page }) => {
	await page.goto('/review/12');
	// A design opens and closes from the keyboard, and focus comes back to its card.
	await card(page, 's2').getByTestId('open-design').focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('design-dialog')).toBeFocused();
	await page.keyboard.press('Escape');
	await expect(page.getByTestId('design-dialog')).toHaveCount(0);
	await expect(card(page, 's2').getByTestId('open-design')).toBeFocused();
	// A lone poster goes to the preview from the keyboard, with no popup.
	await card(page, 's5').getByTestId('open-design').focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('design-dialog')).toHaveCount(0);
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #5');
	await card(page, 's5')
		.getByRole('button', { name: /^Move .* up$/ })
		.focus();
	await page.keyboard.press('Enter');
	await card(page, 's2')
		.getByRole('button', { name: /^Dislike / })
		.focus();
	await page.keyboard.press('Space');
	await page.getByTestId('save-ranking').focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('ranking-saved')).toBeVisible();
	// The top pick goes back in the preview and is used, from the keyboard.
	await card(page, 's1').getByTestId('open-design').focus();
	await page.keyboard.press('Enter');
	await page
		.getByTestId('design-dialog')
		.getByRole('button', { name: 'Preview', exact: true })
		.focus();
	await page.keyboard.press('Enter');
	await page.getByTestId('use-poster').focus();
	await page.keyboard.press('Enter');
	const dialog = page.getByRole('dialog', { name: 'Use this poster and the saved ranking?' });
	await expect(dialog).toContainText('The current poster is backed up first.');
	await dialog.getByRole('button', { name: 'Use this poster' }).focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('answer-result')).toContainText('Ranked: 5 designs');
	const body = await lastBody();
	expect(body.order).toEqual([1201, 1204, 1207, 1206, 1209]);
	expect(body.hated).toEqual([1202]);
	expect(body.deploy).toBe(true);
});

test('Dislike all asks, then sends a reject with no deploy', async ({ page }) => {
	await page.goto('/review/13');
	await expect(page.getByRole('button', { name: 'None of these' })).toHaveCount(0);
	await page.getByTestId('preview').getByRole('button', { name: 'Dislike all' }).click();
	const dialog = page.getByRole('dialog', { name: 'Dislike all designs?' });
	await expect(dialog).toContainText(
		'The current poster is not changed. The 8 best-ranked designs in ranks 1–10 are learned as disliked.'
	);
	await dialog.getByRole('button', { name: 'Dislike all' }).click();
	await expect(page.getByTestId('answer-folder')).toHaveText('Current poster: Unchanged');
	expect(await lastBody('/api/runs/13/feedback')).toEqual({
		action: 'reject',
		shown: [1301, 1302, 1303],
		idempotency_key: expect.stringMatching(UUID)
	});
	// Undoing a reject never deployed anything, so no "View poster history" link appears.
	await page.getByTestId('answer-result').getByRole('button', { name: 'Undo' }).click();
	const undone = page.getByTestId('undo-result');
	await expect(undone).toContainText('Answer 1: Undone · Current poster: Unchanged');
	await expect(undone.getByRole('link', { name: 'View poster history' })).toHaveCount(0);
});

test('Undo takes the answer back and says the poster was not put back; Next run moves on', async ({
	page
}) => {
	await page.goto('/review/12');
	await usePreviewed(page);
	await confirmReplace(page);
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Answer 1 recorded');
	await result.getByRole('button', { name: 'Undo' }).click();
	const undone = page.getByTestId('undo-result');
	await expect(undone).toContainText('Answer 1: Undone · Current poster: Unchanged');
	await expect(undone.getByRole('link', { name: 'View poster history' })).toHaveAttribute(
		'href',
		'/movies/5'
	);
	await expect(result.getByRole('button', { name: 'Undo' })).toHaveCount(0);
	expect(await receivedBodies('/api/feedback/1/revoke')).toEqual([]);

	await result.getByRole('button', { name: 'Next run' }).click();
	await expect(page).toHaveURL(/\/review\/13$/);
	await expect(page.getByRole('heading', { name: /Film 06/ })).toBeVisible();
	await expect(page.getByTestId('answer-result')).toHaveCount(0);
});

test('a run already answered lists its answers, newest first, and can be answered again', async ({
	page
}) => {
	await page.goto('/review/12');
	await usePreviewed(page);
	await confirmReplace(page);
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await useDesign(page, 's2');
	await expect(page.getByTestId('answer-result')).toContainText('Answer 2 recorded');

	await page.reload();
	const events = page.getByTestId('run-events').locator('li');
	await expect(events).toHaveCount(2);
	await expect(events.first()).toContainText('Other poster chosen');
	await expect(events.nth(1)).toContainText('Top pick kept');
	// It can be answered again from the preview.
	await expect(page.getByTestId('use-poster')).toBeEnabled();

	await events.first().getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByText('Answer 2: Undone · Current poster: Unchanged')).toBeVisible();
	await expect(events).toHaveCount(3);
	await expect(events.first()).toContainText('Undo of answer 2');
	await expect(events.nth(1)).toContainText('Undone by answer 3');
	await expect(events.nth(1).getByRole('button', { name: 'Undo' })).toHaveCount(0);
	await expect(events.first().getByRole('button', { name: 'Undo' })).toHaveCount(0);
});

test('a run that cannot be answered is read-only and says why', async ({ page }) => {
	await page.goto('/review/10');
	const why = page.getByTestId('read-only');
	await expect(why).toContainText('Read-only: Not the latest completed run');
	await expect(page.getByRole('link', { name: 'Latest run: 12' })).toHaveAttribute(
		'href',
		'/review/12'
	);
	// No button that writes: the preview has no action row.
	await expect(page.getByTestId('preview-actions')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Use this poster' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Dislike all' })).toHaveCount(0);

	await page.goto('/review/16');
	await expect(why).toHaveText('Read-only: Run not completed');
	await page.goto('/review/17');
	await expect(why).toHaveText('Read-only: No ranked posters');
	await expect(page.getByRole('button', { name: 'Dislike all' })).toHaveCount(0);
	await page.goto('/review/999');
	await expect(page.getByRole('alert')).toHaveText('Run not found');
	// Trying again would not find one.
	await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0);
});

test('a request retried after a failure keeps its key; the next answer gets a new one', async ({
	page
}) => {
	await failNext(FEEDBACK, 502);
	await page.goto('/review/12');
	await usePreviewed(page);
	await confirmReplace(page);
	const failed = page.getByRole('alert').filter({ hasText: 'Not recorded:' });
	await expect(failed).toBeVisible();
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('Answer 1 recorded');

	await useDesign(page, 's2');
	await expect(page.getByTestId('answer-result')).toContainText('Answer 2 recorded');
	const bodies = await receivedBodies(FEEDBACK);
	expect(bodies).toHaveLength(3);
	expect(bodies[1]!.idempotency_key).toBe(bodies[0]!.idempotency_key);
	expect(bodies[2]!.idempotency_key).not.toBe(bodies[0]!.idempotency_key);
});

test('the movie page links its completed run to its review', async ({ page }) => {
	await page.goto('/movies/1');
	await expect(page.getByTestId('review-this-run')).toHaveAttribute('href', '/review/11');
	await expect(page.getByRole('button', { name: /keep|use this|save this|none of/i })).toHaveCount(
		0
	);
});

test('Review keyboard shortcuts step through designs and toggle the legend', async ({ page }) => {
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await page.keyboard.press('?');
	await expect(page.getByTestId('shortcuts-legend')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(page.getByTestId('shortcuts-legend')).toHaveCount(0);

	await page.keyboard.press('ArrowRight');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: #2');
	await page.keyboard.press('ArrowLeft');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
});

test('the run page is headed by its movie, which links to the movie’s page', async ({ page }) => {
	await page.goto('/review/12');
	const heading = page.getByRole('heading', { name: 'Film 05', level: 1 });
	await expect(heading.getByRole('link')).toHaveAttribute('href', '/movies/5');
	await expect(page.locator('main').getByRole('link', { name: 'Review' })).toHaveAttribute(
		'href',
		'/review'
	);
	await expect(page.locator('main')).toContainText('1955');
});

test('each confirmation has the colour of what it does', async ({ page }) => {
	await page.goto('/review/12');
	const dialog = page.getByRole('dialog');
	const confirm = (name: string) => dialog.getByRole('button', { name, exact: true });

	await usePreviewed(page);
	await expect(confirm('Use this poster')).toHaveClass(/good/);
	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await card(page, 's2').getByRole('button', { name: 'Move design 2 up' }).click();
	await page.getByTestId('save-ranking').click();
	await usePreviewed(page);
	await expect(
		page.getByRole('dialog', { name: 'Use this poster and the saved ranking?' })
	).toBeVisible();
	await expect(confirm('Use this poster')).toHaveClass(/good/);
	// Nothing is disliked, so nothing is said about it.
	await expect(dialog).not.toContainText('learned as disliked');
	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await page.getByRole('button', { name: 'Dislike all' }).click();
	await expect(confirm('Dislike all')).toHaveClass(/danger/);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	expect(await receivedBodies(FEEDBACK)).toEqual([]);

	await page.goto('/review');
	await page.getByTestId('rerun-all').click();
	await expect(confirm('Rerun all')).toHaveClass(/primary/);
});

test('one gold button at a time: Save ranking steps back for Next run', async ({ page }) => {
	await page.goto('/review/12');
	await card(page, 's2').getByRole('button', { name: 'Move design 2 up' }).click();
	await expect(page.getByTestId('save-ranking')).toHaveClass(/primary/);
	await usePreviewed(page);
	await confirmReplace(page);
	await expect(page.getByRole('button', { name: 'Next run' })).toHaveClass(/primary/);
	await expect(page.getByTestId('save-ranking')).toHaveClass(/secondary/);
});

test('why a ranking cannot be saved is on the page, and goes once it can', async ({ page }) => {
	await page.goto('/review/12');
	const problem = page.getByTestId('ranking-problem');
	await expect(card(page, 's4')).toBeVisible();
	// Design 4's file was never downloaded; at #1 it would be the poster to learn from.
	for (let place = 4; place > 1; place--) {
		await expect(problem).toHaveCount(0);
		await card(page, 's4')
			.getByRole('button', { name: `Move design ${place} up` })
			.click();
	}
	await expect(problem).toHaveText('#1: File not downloaded. Move another design to #1.');
	await expect(page.getByTestId('save-ranking')).toBeDisabled();
	await expect(page.getByTestId('save-ranking')).toHaveAccessibleDescription(
		'#1: File not downloaded. Move another design to #1.'
	);
	await card(page, 's4').getByRole('button', { name: 'Move design 1 down' }).click();
	await expect(problem).toHaveCount(0);
	await expect(page.getByTestId('save-ranking')).toBeEnabled();
});

test('with every design disliked the ranking says how to go on', async ({ page }) => {
	await page.goto('/review/13');
	const order = page.getByTestId('order-list').getByTestId('review-card');
	await expect(order).toHaveCount(3);
	for (let left = 3; left > 0; left--) {
		await page.getByRole('button', { name: 'Dislike design 1', exact: true }).click();
		await expect(order).toHaveCount(left - 1);
	}
	const empty = page.getByText('All designs are disliked. Return one to the ranking to save it.', {
		exact: true
	});
	await expect(empty).toBeVisible();
	await expect(page.getByTestId('save-ranking')).toBeDisabled();
	await page.getByRole('button', { name: 'Return disliked design 1 to ranking' }).click();
	await expect(empty).toHaveCount(0);
	await expect(page.getByTestId('save-ranking')).toBeEnabled();
});

test('an undo or a next run that fails says so where it was pressed', async ({ page }) => {
	const why = 'The fake failed this request on purpose';
	await page.goto('/review/12');
	await usePreviewed(page);
	await confirmReplace(page);
	const result = page.getByTestId('answer-result');
	await failNext('/api/feedback/1/revoke', 500);
	await result.getByRole('button', { name: 'Undo' }).click();
	const undo = result.getByRole('alert').filter({ hasText: 'Not undone:' });
	await expect(undo).toHaveText(`Not undone: ${why}`);
	await failNext('/api/review', 500, 'GET');
	await result.getByRole('button', { name: 'Next run' }).click();
	await expect(result.getByTestId('next-note')).toHaveText(`Failed to load: ${why}`);
	// Undone after all: the failure is over.
	await result.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByTestId('undo-result')).toBeVisible();
	await expect(undo).toHaveCount(0);
});

test('with no other run waiting, Next run says so', async ({ page }) => {
	await page.route('**/api/review', (route) =>
		route.fulfill({ json: { items: [], running: 0, queued: 0 } })
	);
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await page.keyboard.press('n');
	await expect(page.getByTestId('next-note')).toHaveText('No other runs awaiting review');
});

test('a run that fails to load says so and offers another try', async ({ page }) => {
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await failNext('/api/runs/12', 500, 'GET');
	await page.reload();
	const failed = page.getByRole('alert').filter({ hasText: 'Failed to load:' });
	await expect(failed).toContainText('Failed to load: The fake failed this request on purpose');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	await expect(failed).toHaveCount(0);
});

test('the poster in the preview is ringed in blue wherever it stands', async ({ page }) => {
	const ring = (box: Locator) =>
		box.evaluate((el) => {
			const probe = document.createElement('i');
			probe.style.color = 'var(--info)';
			document.body.append(probe);
			const info = getComputedStyle(probe).color;
			probe.remove();
			const { outlineStyle, outlineColor } = getComputedStyle(el);
			return outlineStyle === 'solid' && outlineColor === info;
		});
	await page.goto('/review/12');
	await expect(page.getByTestId('preview-caption')).toHaveText('Preview: Top pick');
	expect(await ring(page.getByTestId('preview-poster').locator('.frame'))).toBe(true);
	expect(await ring(card(page, 's1'))).toBe(true);
	expect(await ring(card(page, 's2'))).toBe(false);
	await page.getByRole('tab', { name: /Rejected/ }).click();
	const removed = page.getByTestId('rejected-sections').locator('.frame').first();
	await removed.getByRole('button').click();
	expect(await ring(removed)).toBe(true);
	await page.goto('/review/20');
	const second = page.getByTestId('design-card').nth(1);
	expect(await ring(second)).toBe(false);
	await second.getByRole('button').click();
	await page.getByTestId('design-dialog').getByTestId('select-variant').click();
	await expect(second).toHaveAttribute('aria-current', 'true');
	expect(await ring(second)).toBe(true);
});
