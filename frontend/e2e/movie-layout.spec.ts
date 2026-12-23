import type { Page } from '@playwright/test';
import { answers, fits } from './checks';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// The movie page's poster and facts: side by side where the facts have room to be read, else
// the poster above them, never as wide as the page.

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
	// Every fact the page can show, with the long words such facts have.
	await answers(page, /\/api\/movies\/5$/, (movie) => {
		movie.genres = ['Documentary', 'Science Fiction', 'Animation'];
		movie.director = 'Florian Henckel von Donnersmarck';
		movie.production_companies = ['Metro-Goldwyn-Mayer', 'Bayerischer Rundfunk', 'StudioCanal'];
	});
});

/** The words of the facts that go on in a second line. A hyphen is a place to break. */
async function brokenWords(page: Page) {
	return page.getByTestId('movie-facts').evaluate((root) => {
		const broken: string[] = [];
		const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
		const range = document.createRange();
		for (let text = walk.nextNode(); text; text = walk.nextNode()) {
			for (const word of text.textContent!.matchAll(/[^\s-]+-?/g)) {
				range.setStart(text, word.index);
				range.setEnd(text, word.index + word[0].length);
				if (new Set([...range.getClientRects()].map((line) => line.top)).size > 1)
					broken.push(word[0]);
			}
		}
		return broken;
	});
}

async function places(page: Page) {
	const poster = (await page.getByRole('img', { name: /^Poster of/ }).boundingBox())!;
	const facts = (await page.getByTestId('movie-facts').boundingBox())!;
	return { poster, facts, stacked: poster.y + poster.height <= facts.y };
}

for (const width of [721, 800, 1000]) {
	test(`at ${width} px the poster is above the facts, and no word of them is broken`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 1000 });
		await page.goto('/movies/5');
		await expect(page.getByTestId('movie-text-profile')).toContainText('Change');
		const { poster, facts, stacked } = await places(page);
		expect(stacked).toBe(true);
		expect(poster.width).toBeLessThanOrEqual(240);
		expect(poster.width).toBeGreaterThan(200);
		expect(facts.width).toBeGreaterThan(poster.width);
		expect(await brokenWords(page)).toEqual([]);
		await fits(page, page.locator('main'));
	});
}

for (const width of [1001, 1440]) {
	test(`at ${width} px the facts are beside the poster, and no word of them is broken`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 1000 });
		await page.goto('/movies/5');
		await expect(page.getByTestId('movie-text-profile')).toContainText('Change');
		const { poster, facts, stacked } = await places(page);
		expect(stacked).toBe(false);
		expect(facts.x).toBeGreaterThan(poster.x + poster.width);
		expect(poster.width).toBeGreaterThan(300);
		expect(await brokenWords(page)).toEqual([]);
	});
}
