import type { Locator, Page } from '@playwright/test';
import { answers, open, passes } from './checks';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// The movie page's Latest run shows the designs on the Review page's own cards, without what
// answers the review. Film 05's run 12 has six designs (see review.spec.ts).

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
	// The fake knows run 12 as Film 05's on the Review page alone.
	await answers(page, /\/api\/movies\/5$/, (movie) => (movie.latest_run_id = 12));
});

const row = (page: Page) => page.getByTestId('design-row');
const cards = (within: Locator) => within.getByTestId('design-card');

/** More designs than any window has room for in one row. */
async function manyDesigns(page: Page) {
	await answers(page, /\/api\/runs\/12$/, (run) => {
		const second = run.candidates.find((c: { rank: number }) => c.rank === 2);
		for (let n = 0; n < 12; n += 1)
			run.candidates.push({ ...second, id: 9000 + n, rank: 50 + n, stack: `${50 + n}A` });
	});
}

/** What a card looks like, but for the buttons under it. */
async function look(card: Locator) {
	return card.evaluate((el) => {
		const { borderTopColor, borderTopLeftRadius, padding } = getComputedStyle(el);
		const frame = el.querySelector('.frame')!.getBoundingClientRect();
		return {
			words: [...el.children]
				.filter((part) => !part.matches('.buttons'))
				.map((part) => part.textContent!.replace(/\s+/g, ' ').trim()),
			segments: el.querySelectorAll('[data-testid="score-bar"] .seg').length,
			width: Math.round(el.getBoundingClientRect().width * 10) / 10,
			poster: [Math.round(frame.width), Math.round(frame.height)],
			style: [borderTopColor, borderTopLeftRadius, padding]
		};
	});
}

for (const width of [1440, 800, 390])
	test(`at ${width} px the latest run's cards are the Review page's own`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/review/12');
		const ranking = page.getByTestId('order-list').getByTestId('review-card');
		await expect(ranking).toHaveCount(6);
		const wanted = [await look(ranking.nth(0)), await look(ranking.nth(1))];
		expect(wanted[0]!.words.join(' ')).toMatch(/Variants: 2 ?Top pick #1 ?Score: 0\.\d{3}/);
		await page.goto('/movies/5');
		await expect(cards(row(page))).toHaveCount(6);
		expect([await look(cards(row(page)).nth(0)), await look(cards(row(page)).nth(1))]).toEqual(
			wanted
		);
		const sideways = await page.evaluate(
			() => document.documentElement.scrollWidth > document.documentElement.clientWidth
		);
		expect(sideways).toBe(false);
	});

test('the latest run is a way into the review, not a place to work', async ({ page }) => {
	await page.goto('/movies/5');
	const strip = row(page);
	await expect(cards(strip).first()).toHaveAccessibleName('Design 1');
	await expect(cards(strip).first()).toContainText('Score: ');
	await expect(cards(strip).first().getByTestId('poster-source')).toHaveText('Source: TMDB');
	// No button, no handle, no second link read out; the keyboard passes the row by.
	await expect(strip.getByRole('button')).toHaveCount(0);
	await expect(strip.getByRole('link')).toHaveCount(0);
	await expect(strip.locator('button, input, [tabindex="0"]')).toHaveCount(0);
	await page.getByTestId('review-this-run').focus();
	await page.keyboard.press('Tab');
	expect(await strip.evaluate((el) => el.contains(document.activeElement))).toBe(false);

	// A click anywhere on it opens the review: on a poster, under one, and between two.
	const box = (await strip.boundingBox())!;
	const first = (await cards(strip).first().boundingBox())!;
	for (const at of [
		{ x: 60, y: 60 },
		{ x: 60, y: box.height - 12 },
		{ x: first.x + first.width + 4 - box.x, y: 100 }
	]) {
		await page.goto('/movies/5');
		await expect(cards(strip)).toHaveCount(6);
		await strip.click({ position: at });
		await expect(page).toHaveURL('/review/12');
	}
});

test('a run that did not complete leads nowhere', async ({ page }) => {
	await answers(page, /\/api\/runs\/12$/, (run) => (run.state = 'failed'));
	await page.goto('/movies/5');
	await expect(cards(row(page))).toHaveCount(6);
	await expect(page.getByTestId('review-this-run')).toHaveCount(0);
	await expect(page.getByTestId('design-row-link')).toHaveCount(0);
});

test('the latest run is one row, which fades out where it is cut off', async ({ page }) => {
	const strip = row(page);
	const fades = () => strip.evaluate((el) => getComputedStyle(el).maskImage !== 'none');
	const oneRow = () =>
		strip.evaluate((el) => {
			const card = el.querySelector('[data-testid="design-card"]')!.getBoundingClientRect();
			const box = el.getBoundingClientRect();
			return {
				tall: Math.abs(box.height - card.height) < 1,
				scrolls: /auto|scroll/.test(getComputedStyle(el).overflow)
			};
		});
	await page.setViewportSize({ width: 1440, height: 900 });
	await page.goto('/movies/5');
	await expect(cards(strip)).toHaveCount(6);
	// Six cards and room for a seventh: every card is whole.
	await expect.poll(fades).toBe(false);
	const last = (await cards(strip).last().boundingBox())!;
	const box = (await strip.boundingBox())!;
	expect(last.x + last.width).toBeLessThanOrEqual(box.x + box.width);
	expect(await oneRow()).toEqual({ tall: true, scrolls: false });
	// The same six on a narrower window do not fit, and it says so when it is made narrower.
	await page.setViewportSize({ width: 800, height: 900 });
	await expect.poll(fades).toBe(true);
	expect(await oneRow()).toEqual({ tall: true, scrolls: false });

	await manyDesigns(page);
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/movies/5');
		await expect(cards(strip)).toHaveCount(18);
		await expect.poll(fades, `${width} px`).toBe(true);
		expect(await oneRow()).toEqual({ tall: true, scrolls: false });
	}
});

for (const theme of ['dark', 'light'])
	test(`the movie page with a cut-off row passes the axe check in ${theme}`, async ({ page }) => {
		await manyDesigns(page);
		await open(page, '/movies/5', theme);
		await expect(cards(row(page))).toHaveCount(18);
		await passes(page, theme);
	});
