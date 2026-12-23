import AxeBuilder from '@axe-core/playwright';
import type { Locator, Page } from '@playwright/test';
import { expect } from './fixtures';

// Checks and arrangements the specs of several pages share.

/** Nothing in `within` is cut off without a way to reach it. Every line of text is measured
 *  where it is drawn, against each box around it that clips and against the window. What a box
 *  scrolls can be reached, but only the row of variants may scroll sideways. */
export async function fits(page: Page, within: Locator) {
	const cut = await within.evaluate((root) => {
		const wide = document.documentElement;
		const out = wide.scrollWidth > wide.clientWidth ? ['the page scrolls sideways'] : [];
		for (const el of root.querySelectorAll('*')) {
			const scrolls = /auto|scroll/.test(getComputedStyle(el).overflowX);
			if (scrolls && el.scrollWidth > el.clientWidth && !el.matches('[data-testid="variants"]'))
				out.push(`${el.className} scrolls sideways`);
		}
		const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
		const range = document.createRange();
		for (let text = walk.nextNode(); text; text = walk.nextNode()) {
			const parent = text.parentElement!;
			if (!text.textContent!.trim() || parent.closest('.sr-only, option')) continue;
			if (!parent.checkVisibility()) continue;
			// A table's headings, out of sight on purpose in its narrow form.
			const head = parent.closest('thead');
			if (head && getComputedStyle(head).clipPath === 'inset(50%)') continue;
			range.selectNodeContents(text);
			for (const line of range.getClientRects()) {
				let reached = false;
				for (let box: Element | null = parent; box && !reached; box = box.parentElement) {
					// The page's own overflow is the window's, measured below.
					if (box === document.body || box === wide) break;
					const { overflowX, overflowY } = getComputedStyle(box);
					if (/auto|scroll/.test(overflowX + overflowY)) reached = true;
					else if (/hidden|clip/.test(overflowX + overflowY)) {
						const edge = box.getBoundingClientRect();
						// A line box is a little taller than its letters.
						const over = Math.max(edge.left - line.left, line.right - edge.right);
						const past = Math.max(edge.top - line.top, line.bottom - edge.bottom);
						if (over > 1 || past > 3) out.push(`${text.textContent!.trim()} (in ${box.className})`);
					}
				}
				if (!reached && (line.left < -1 || line.right > wide.clientWidth + 1))
					out.push(text.textContent!.trim());
			}
		}
		return [...new Set(out)];
	});
	expect(cut).toEqual([]);
}

/** A popup is whole in the window, with its last action in sight. */
export async function whole(page: Page, popup: Locator, action: Locator) {
	await popup.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
	const box = (await popup.boundingBox())!;
	expect(box.y).toBeGreaterThanOrEqual(0);
	expect(box.y + box.height).toBeLessThanOrEqual(page.viewportSize()!.height);
	await expect(action).toBeInViewport({ ratio: 1 });
	await fits(page, popup);
}

/** Open a page in a theme. */
export async function open(page: Page, path: string, theme: string) {
	await page.goto(path);
	await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
}

/** What is on the screen passes the axe check. */
export async function passes(page: Page, what: string) {
	// A colour that is still changing is measured as neither the old nor the new one.
	await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
	const { violations } = await new AxeBuilder({ page }).analyze();
	expect(
		violations.map((v) => `${v.id}: ${v.nodes[0]!.html.slice(0, 120)}`),
		what
	).toEqual([]);
}

/** Hold every POST to `url` until the returned function is called; it may then fail. */
export async function holdPosts(page: Page, url: string, status?: number) {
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

/** Pass an answer of the API on with some of it changed. */
export async function answers(
	page: Page,
	url: string | RegExp,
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

/** Hold the next GET of `url` until the returned function is called, which waits for the page to
 *  have the answer; `change` may alter it on the way. Later ones pass. */
export async function holdNext(
	page: Page,
	url: string | RegExp,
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
