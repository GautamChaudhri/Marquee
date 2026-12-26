import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { answers, fits, holdNext, holdPosts, open, passes } from './checks';
import { expect, test } from './fixtures';
import {
	failNext,
	holdJobs,
	lastBackendRequest,
	queueRuns,
	receivedBodies,
	releaseJobs,
	resetBackend,
	signIn
} from './helpers';

// "Review all": a pass through the Review list. The fake's list holds Film 05 (run 12), Film 06
// (13), Film 08 (17), and Heat (20), in that order; the last two have nothing to choose from.
// With `idle` nothing else is on its way. Films 40 on have never been run, and a new run's number
// is 40 or more. The end screen is shown, so motion is on.

/** A run the fake lets go finishes in under two seconds, and is read within four more. */
const ARRIVES = { timeout: 12_000 };

/** A run of the pass takes no answer until it has been in sight this long. */
const IN_SIGHT_MS = 650;

const bar = (page: Page) => page.getByTestId('pass-bar');
const place = (page: Page) => page.getByTestId('pass-place');
const next = (page: Page) => page.getByTestId('pass-next');
const skip = (page: Page) => page.getByTestId('pass-skip');
const previous = (page: Page) => page.getByTestId('previous');
const film = (page: Page) => page.getByRole('heading', { level: 1 });
const titles = (page: Page) => page.getByTestId('review-row').locator('h2');

/** The movies as the API lists them now. */
async function listed(): Promise<string[]> {
	const answer = await fetch(`${FAKE_URL}/api/review`, { headers: { 'x-api-key': E2E_API_KEY } });
	const body = (await answer.json()) as { items: { title: string }[] };
	return body.items.map((item) => item.title);
}

/** The list holds only these of its movies. */
async function only(page: Page, films: string[]) {
	await answers(page, '**/api/review', (body) => {
		body.items = body.items.filter((item: { title: string }) => films.includes(item.title));
	});
}

/** Whether the end screen was drawn at all, for however short a time, from the next page on. */
async function watchEnd(page: Page): Promise<() => boolean> {
	let seen = false;
	await page.exposeFunction('endDrawn', () => void (seen = true));
	await page.addInitScript(() => {
		new MutationObserver(() => {
			if (document.querySelector('[data-testid="pass-end"]'))
				(window as unknown as { endDrawn: () => void }).endDrawn();
		}).observe(document, { childList: true, subtree: true });
	});
	return () => seen;
}

/** The pass as the tab keeps it; null when there is none. */
const stored = (page: Page) => page.evaluate(() => sessionStorage.getItem('marquee:review-pass'));

/** Cancel the run of this movie that is queued. */
async function cancelRunOf(movieId: number) {
	const headers = { 'x-api-key': E2E_API_KEY };
	const jobs = await fetch(`${FAKE_URL}/api/jobs?state=queued`, { headers });
	const { items } = (await jobs.json()) as {
		items: { id: number; subject: { movie_id: number } | null }[];
	};
	const job = items.find((item) => item.subject?.movie_id === movieId)!;
	const answer = await fetch(`${FAKE_URL}/api/jobs/${job.id}/cancel`, { method: 'POST', headers });
	expect(answer.ok).toBe(true);
}

/** Press "Use this poster", Enter, and "Rerun" the moment this movie's page has its posters:
 *  sooner than a test could from outside. */
async function pressOnSight(page: Page, title: string) {
	await page.evaluate((title) => {
		const seen = new MutationObserver(() => {
			const button = document.querySelector<HTMLButtonElement>('[data-testid="use-poster"]');
			if (document.querySelector('h1')?.textContent?.trim() !== title) return;
			if (!button || button.disabled) return;
			seen.disconnect();
			button.click();
			document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
			if (location.search)
				document.querySelector<HTMLElement>('[data-testid="rerun-movie"]')!.click();
			document.body.dataset.pressed = title;
		});
		seen.observe(document.body, { childList: true, subtree: true, characterData: true });
	}, title);
}

/** Start a pass from the list's button. */
async function start(page: Page) {
	await signIn(page, '/review');
	await page.getByTestId('review-all').click();
	await at(page, 'Film 05', 12);
}

/** The pass has this movie open, and its posters, for long enough to answer. */
async function at(page: Page, title: string, runId: number) {
	await expect(film(page)).toHaveText(title);
	expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe(`/review/${runId}?pass=1`);
	await expect(page.getByTestId('preview')).toBeVisible();
	await page.waitForTimeout(IN_SIGHT_MS);
}

/** Use the previewed poster, saying yes to replacing the owner's own when it is asked. */
async function use(page: Page, { asks = true } = {}) {
	await page.getByTestId('use-poster').click();
	if (!asks) return;
	await page
		.getByRole('dialog', { name: 'Replace your poster?' })
		.getByRole('button', { name: 'Use this poster' })
		.click();
}

test('the button is there while two or more runs are listed, in gold', async ({ page }) => {
	await resetBackend({ idle: true });
	await signIn(page);
	let count = 1;
	await answers(page, '**/api/review', (body) => (body.items = body.items.slice(0, count)));
	await page.goto('/review');
	await expect(titles(page)).toHaveCount(1);
	await expect(page.getByTestId('rerun-all')).toBeVisible();
	await expect(page.getByTestId('review-all')).toHaveCount(0);
	count = 2;
	await page.reload();
	await expect(titles(page)).toHaveCount(2);
	await expect(page.getByTestId('review-all')).toHaveText('Review all');
	await expect(page.getByTestId('review-all')).toHaveClass(/primary/);
	await page.getByRole('button', { name: 'Gallery' }).click();
	await expect(page.getByTestId('review-all')).toBeVisible();
	// The page's one gold button.
	await expect(page.locator('main .btn.primary')).toHaveCount(1);
});

test('a pass: an answer, a skip, and a rerun each open the next movie', async ({ page }) => {
	await resetBackend({ idle: true, hold: true });
	expect(await listed()).toEqual(['Film 05', 'Film 06', 'Film 08', 'Heat']);
	await start(page);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	await expect(next(page)).toHaveText(/^\s*Next\s+Film 06 \(1956\)$/);
	await expect(previous(page)).toHaveCount(0);
	// The bar's way back takes the place of the header's own.
	const back = page.locator('main').getByRole('link', { name: 'Review' });
	await expect(back).toHaveText('Back to Review');
	await expect(back).toHaveAttribute('href', '/review');

	// Answered: the next one opens at once, and says what was recorded.
	await use(page);
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
	await expect(next(page)).toContainText('Film 08 (1958)');
	await expect(page.getByTestId('answer-result')).toHaveCount(0);
	await expect(previous(page)).toContainText(
		'Previous: Film 05 (1955) · Top pick kept · Deploying'
	);
	await releaseJobs();
	await expect(previous(page)).toContainText('Previous: Film 05 (1955) · Top pick kept · Deployed');
	expect(await receivedBodies('/api/runs/12/feedback')).toHaveLength(1);
	await holdJobs();

	// Skipped: nothing is sent, and the last answer can still be undone.
	await expect(skip(page)).toHaveAttribute(
		'title',
		'Opens the next movie. This one stays in the Review list.'
	);
	await skip(page).click();
	await at(page, 'Film 08', 17);
	await expect(place(page)).toHaveText('Review all · 3 of 4');
	expect(await receivedBodies('/api/runs/13/feedback')).toEqual([]);
	await expect(previous(page)).toContainText('Previous: Film 05 (1955) · Top pick kept · Deployed');
	await expect(previous(page).getByRole('button', { name: 'Undo' })).toBeVisible();

	// Rerun: queued, and on to the next instead of the list.
	await page.getByTestId('rerun-movie').click();
	await at(page, 'Heat', 20);
	await expect(place(page)).toHaveText('Review all · 4 of 4');
	await expect(previous(page)).toHaveText('Previous: Film 08 (1958) · Rerun queued');
	expect((await lastBackendRequest('/api/movies/8/run')).method).toBe('POST');
	// The last one: none comes next, and it can still be skipped.
	await expect(next(page)).toHaveCount(0);
	await skip(page).click();

	// The rerun's run is on its way, and is opened in the same pass, after all the others.
	await expect(page.getByTestId('pass-waiting')).toContainText('Queued: 1');
	await releaseJobs();
	await expect(film(page)).toHaveText('Film 08', ARRIVES);
	await at(page, 'Film 08', 40);
	await expect(place(page)).toHaveText('Review all · 5 of 5');
	await skip(page).click();
	const end = page.getByTestId('pass-end');
	await expect(end).toBeVisible();
	await expect(end).toContainText('Reviewed: 1 · Skipped: 3');
	await page.waitForURL((url) => url.pathname === '/review');
	await expect(titles(page)).toHaveText([/^Film 06/, /^Heat/, /^Film 08/]);
});

test('a rerun that comes to nothing: the run that was rerun is not offered again', async ({
	page
}) => {
	await resetBackend({ idle: true, hold: true });
	await start(page);
	await page.getByTestId('rerun-movie').click();
	await at(page, 'Film 06', 13);
	await skip(page).click();
	await at(page, 'Film 08', 17);
	await skip(page).click();
	await at(page, 'Heat', 20);
	await skip(page).click();
	await expect(page.getByTestId('pass-waiting')).toContainText('Queued: 1');
	await cancelRunOf(5);
	expect(await listed()).toContain('Film 05');
	await expect(page.getByTestId('pass-end')).toBeVisible(ARRIVES);
	// The rerun counts as neither.
	await expect(page.getByTestId('pass-end').getByRole('status')).toHaveText(
		'Reviewed: 0 · Skipped: 3'
	);
});

test('a second press does not answer the movie that has just opened', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await pressOnSight(page, 'Film 06');
	await use(page);
	await expect.poll(() => page.evaluate(() => document.body.dataset.pressed)).toBe('Film 06');
	await page.waitForTimeout(IN_SIGHT_MS);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	expect(await receivedBodies('/api/runs/13/feedback')).toEqual([]);
	expect(await lastBackendRequest('/api/movies/6/run')).toEqual({});
	await at(page, 'Film 06', 13);
	// In sight for a moment, it takes an answer like any other.
	await use(page);
	await at(page, 'Film 08', 17);
	expect(await receivedBodies('/api/runs/13/feedback')).toHaveLength(1);
});

test('a run opened by itself takes an answer at once', async ({ page }) => {
	await resetBackend({ idle: true });
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(4);
	await pressOnSight(page, 'Film 06');
	await titles(page).nth(1).getByRole('link').click();
	await expect(page.getByRole('dialog', { name: 'Replace your poster?' })).toBeVisible();
});

test('Undo on the next page returns to the movie, whose run is listed again', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await use(page);
	await at(page, 'Film 06', 13);
	await expect(previous(page)).toContainText('Deployed');
	expect(await listed()).toEqual(['Film 06', 'Film 08', 'Heat']);

	await previous(page).getByRole('button', { name: 'Undo' }).click();
	await at(page, 'Film 05', 12);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	// Its poster had been written, so there is a way to put the old one back.
	await expect(previous(page)).toContainText(/^Answer \d+: Undone · Current poster: Unchanged/);
	await expect(previous(page).getByRole('link', { name: 'View poster history' })).toHaveAttribute(
		'href',
		'/movies/5'
	);
	expect(await listed()).toEqual(['Film 05', 'Film 06', 'Film 08', 'Heat']);
	// It is said there alone.
	await page.goBack();
	await at(page, 'Film 06', 13);
	await expect(previous(page)).toHaveCount(0);
	await page.goForward();
	await at(page, 'Film 05', 12);
	await expect(previous(page)).toBeVisible();
	// Moving on, the undo has been said.
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await expect(previous(page)).toHaveCount(0);
});

test('an undo that is refused says so, and the pass stays where it is', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await use(page);
	await at(page, 'Film 06', 13);
	await page.route('**/revoke', (route) =>
		route.fulfill({ status: 409, json: { detail: 'Answer already undone' } })
	);
	await previous(page).getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByText('Not undone: Answer already undone')).toBeVisible();
	await at(page, 'Film 06', 13);
	await expect(previous(page).getByRole('button', { name: 'Undo' })).toBeEnabled();
});

test('a deploy that fails turns the line bad and leads to the run', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await answers(page, /\/api\/jobs\/\d+$/, (job) =>
		Object.assign(job, { state: 'failed', error: 'movie folder not found' })
	);
	await use(page);
	await at(page, 'Film 06', 13);
	const alert = page.locator('main').getByRole('alert');
	await expect(alert).toContainText(
		'Previous: Film 05 (1955) · Not deployed: Movie folder not found'
	);
	await expect(alert.getByRole('button', { name: 'Undo' })).toBeVisible();
	await alert.getByRole('link', { name: 'Open run' }).click();
	// Its own page, still in the pass, at the place it had; and no link to where one is.
	await at(page, 'Film 05', 12);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	await expect(next(page)).toContainText('Film 06');
	await expect(alert).toBeVisible();
	await expect(alert.getByRole('link')).toHaveCount(0);
	// "Skip" goes on, and the answer stays an answer.
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
});

test('a deploy that is refused at once says why', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await answers(page, '**/api/runs/12/feedback', (body) => {
		if (!body.jobs) return;
		body.jobs.deploy = null;
		body.deploy_note = 'Poster file not found';
	});
	await use(page);
	await expect(page.locator('main').getByRole('alert')).toContainText(
		'Previous: Film 05 (1955) · Not deployed: Poster file not found'
	);
});

test('an answer that is refused stays on its page, as ever', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await failNext('/api/runs/12/feedback', 503);
	await use(page);
	const failed = page.getByRole('alert').filter({ hasText: 'Not recorded:' });
	await expect(failed).toBeVisible();
	await at(page, 'Film 05', 12);
	await expect(skip(page)).toBeEnabled();
	await failed.getByRole('button', { name: 'Try again' }).click();
	await at(page, 'Film 06', 13);
	await expect(previous(page)).toContainText('Top pick kept');
});

test('"Skip" waits while an answer is on its way', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	const release = await holdPosts(page, '**/api/runs/12/feedback');
	await use(page);
	await expect(skip(page)).toBeDisabled();
	await page.keyboard.press('n');
	await page.waitForTimeout(300);
	await at(page, 'Film 05', 12);
	release();
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
});

test.describe('a page of the pass that was left does nothing more', () => {
	/** Asked on Film 05's page, and what is held until the page is left. */
	const asks: Record<string, (page: Page) => Promise<() => Promise<void> | void>> = {
		'an answer': async (page) => {
			const release = await holdPosts(page, '**/api/runs/12/feedback');
			await use(page);
			return release;
		},
		'a skip': async (page) => {
			const release = await holdNext(page, '**/api/review');
			await skip(page).click();
			return release;
		},
		'a rerun': async (page) => {
			const release = await holdPosts(page, '**/api/movies/5/run');
			await page.getByTestId('rerun-movie').click();
			return release;
		}
	};
	const leaves: Record<string, { go: (page: Page) => Promise<void>; path: string }> = {
		'for the list': {
			go: (page) => bar(page).getByRole('link', { name: 'Back to Review' }).click(),
			path: '/review'
		},
		'for the Library': {
			go: (page) => page.getByRole('navigation').getByRole('link', { name: 'Library' }).click(),
			path: '/'
		}
	};
	for (const [what, ask] of Object.entries(asks))
		for (const [where, { go, path }] of Object.entries(leaves))
			test(`${what}, left ${where} before its reply`, async ({ page }) => {
				await resetBackend({ idle: true });
				await start(page);
				const release = await ask(page);
				await page.waitForTimeout(200);
				await go(page);
				await page.waitForURL((url) => url.pathname === path);
				await release();
				// The reply is in, and whatever it leads to had its time.
				await page.waitForTimeout(700);
				expect(new URL(page.url()).pathname).toBe(path);
				expect(await stored(page)).toBeNull();
			});
});

test('a page outside the pass ends it: the next one starts over', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await page.getByRole('navigation').getByRole('link', { name: 'Library' }).click();
	await page.waitForURL((url) => url.pathname === '/');
	await expect.poll(() => stored(page)).toBeNull();
	await page.goto('/review/all');
	await at(page, 'Film 05', 12);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	// A run opened by itself is outside it as well.
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await page.goto('/review/17');
	await expect(film(page)).toHaveText('Film 08');
	await expect(bar(page)).toHaveCount(0);
	await expect(page.locator('main').getByRole('link', { name: 'Review' })).toHaveText('Review');
	expect(await stored(page)).toBeNull();
});

test('a pass met again at its own address goes on', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await page.goto('/review/all');
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
});

test('the address of a run in a pass that is over opens the run by itself', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await bar(page).getByRole('link', { name: 'Back to Review' }).click();
	await expect(titles(page)).toHaveCount(4);
	await page.goBack();
	await expect(film(page)).toHaveText('Film 06');
	await expect.poll(() => new URL(page.url()).search).toBe('');
	await expect(bar(page)).toHaveCount(0);
	await expect(page.locator('main').getByRole('link', { name: 'Review' })).toHaveText('Review');
	expect(await stored(page)).toBeNull();
	await use(page);
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await expect(film(page)).toHaveText('Film 06');
	// Only the flag goes from the address.
	await page.goto('/review/12?tab=rejected&pass=1');
	await expect(film(page)).toHaveText('Film 05');
	await expect.poll(() => new URL(page.url()).search).toBe('?tab=rejected');
	await expect(page.getByRole('tab', { name: /Rejected/ })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	await expect(bar(page)).toHaveCount(0);
});

test('the movie that opens is read out once, with its place', async ({ page }) => {
	await resetBackend({ idle: true, hold: true });
	await start(page);
	const said = bar(page).getByRole('status');
	await expect(said).toHaveText('Review all · 1 of 4 · Film 05 (1955)');
	const region = await said.elementHandle();
	await skip(page).click();
	await expect(said).toHaveText('Review all · 2 of 4 · Film 06 (1956)');
	// The same region throughout, or its change would not be read.
	expect(await region!.evaluate((el) => el.isConnected)).toBe(true);
	// One more run to come changes the place in sight, and nothing is read again.
	await queueRuns([40]);
	await releaseJobs();
	await expect(place(page)).toHaveText('Review all · 2 of 5', { timeout: 25_000 });
	await expect(said).toHaveText('Review all · 2 of 4 · Film 06 (1956)');
});

test('the bar reads the list again after it could not', async ({ page }) => {
	await resetBackend({ idle: true, hold: true });
	// A run on its way: the list is then read every four seconds.
	await queueRuns([40]);
	await signIn(page, '/review');
	await expect(titles(page)).toHaveCount(4);
	let reads = 0;
	// The first opens the run; the second is the bar's own.
	await page.route('**/api/review', (route) =>
		++reads === 2
			? route.fulfill({ status: 503, json: { detail: 'Database: Starting' } })
			: route.fallback()
	);
	await page.getByTestId('review-all').click();
	await expect(film(page)).toHaveText('Film 05');
	await expect.poll(() => reads).toBe(2);
	await expect(place(page)).toHaveText('Review all');
	await expect(next(page)).toHaveCount(0);
	await expect(place(page)).toHaveText('Review all · 1 of 4', { timeout: 8_000 });
	await expect(next(page)).toContainText('Film 06');
});

test('a reload goes on with the pass', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await use(page);
	await at(page, 'Film 06', 13);
	await skip(page).click();
	await at(page, 'Film 08', 17);
	await page.reload();
	await at(page, 'Film 08', 17);
	await expect(place(page)).toHaveText('Review all · 3 of 4');
	await expect(previous(page)).toContainText('Previous: Film 05 (1955) · Top pick kept · Deployed');
	await skip(page).click();
	await at(page, 'Heat', 20);
	// Film 06 is listed before it, and was skipped.
	expect(await listed()).toContain('Film 06');
});

test('the browser’s Back opens the movie before, at its place', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await page.goBack();
	await at(page, 'Film 05', 12);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	// Skipped by mistake: answered now, and not met again.
	await use(page);
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
	await expect(previous(page)).toContainText('Previous: Film 05 (1955)');
	// From the first movie, Back is the list: the page that started the pass is not in between.
	await page.goBack();
	await at(page, 'Film 05', 12);
	await page.goBack();
	await expect(titles(page)).toHaveCount(3);
});

test('a run that finishes during the pass counts at once and is reached last', async ({ page }) => {
	await resetBackend({ idle: true, hold: true });
	await start(page);
	await expect(place(page)).toHaveText('Review all · 1 of 4');
	await queueRuns([40]);
	await page.reload();
	await releaseJobs();
	// Nothing on the page is touched: the number beside Review rises, and the bar with it.
	await expect(place(page)).toHaveText('Review all · 1 of 5', ARRIVES);
	for (const [title, runId] of [
		['Film 06', 13],
		['Film 08', 17],
		['Heat', 20],
		['Film 40', 40]
	] as const) {
		await skip(page).click();
		await at(page, title, runId);
	}
	await expect(place(page)).toHaveText('Review all · 5 of 5');
});

test('with no run left it waits for those on their way, and opens the one that arrives', async ({
	page
}) => {
	await resetBackend({ idle: true, hold: true });
	await start(page);
	await queueRuns([40, 41]);
	await use(page);
	for (let left = 3; left > 0; left--) {
		await expect(place(page)).toHaveText(new RegExp(`· ${5 - left} of 4$`));
		await skip(page).click();
	}
	const waiting = page.getByTestId('pass-waiting');
	await expect(waiting).toHaveText(/^\s*Waiting for runs\s+Queued: 2\s*$/);
	await expect(film(page)).toHaveText('Waiting for runs');
	expect(new URL(page.url()).pathname).toBe('/review/all');
	await expect(place(page)).toHaveText('Review all');
	await expect(skip(page)).toHaveCount(0);
	await expect(bar(page).getByRole('link', { name: 'Back to Review' })).toBeVisible();
	await expect(previous(page)).toContainText('Previous: Film 05 (1955)');
	// A reload waits on.
	await page.reload();
	await expect(waiting).toContainText('Queued: 2');

	await releaseJobs();
	await expect(film(page)).toHaveText('Film 40', ARRIVES);
	await expect(place(page)).toHaveText('Review all · 5 of 6', ARRIVES);
	expect(new URL(page.url()).search).toBe('?pass=1');
});

test('the last answer can be undone while the pass waits', async ({ page }) => {
	await resetBackend({ idle: true, hold: true });
	await start(page);
	await queueRuns([40]);
	for (const [title, runId] of [
		['Film 06', 13],
		['Film 08', 17],
		['Heat', 20]
	] as const) {
		await skip(page).click();
		await at(page, title, runId);
	}
	// Heat has nothing to choose from; Film 05 is gone back to, and answered last.
	await skip(page).click();
	await expect(page.getByTestId('pass-waiting')).toBeVisible();
	await page.goto('/review/12?pass=1');
	await at(page, 'Film 05', 12);
	await use(page);
	await expect(page.getByTestId('pass-waiting')).toContainText('Queued: 1');
	await expect(previous(page)).toContainText('Previous: Film 05 (1955) · Top pick kept');
	await previous(page).getByRole('button', { name: 'Undo' }).click();
	await at(page, 'Film 05', 12);
	await expect(previous(page)).toContainText(/^Answer \d+: Undone/);
	expect(await listed()).toContain('Film 05');
	await skip(page).click();
	await expect(page.getByTestId('pass-waiting')).toBeVisible();
	await expect(previous(page)).toHaveCount(0);
});

test('two reads that both find nothing left end the pass once', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await resetBackend({ idle: true });
	await signIn(page);
	await only(page, ['Film 05']);
	await page.goto('/review/all');
	await at(page, 'Film 05', 12);
	await skip(page).click();
	await page.waitForURL((url) => url.pathname === '/review');
	await expect(page.locator('.toast')).toHaveCount(1);

	// The same, with a second read asked for while the first is on its way.
	await page.goto('/review/all');
	await at(page, 'Film 05', 12);
	const held: (() => Promise<void>)[] = [];
	await page.route('**/api/review', async (route) => {
		if (new URL(page.url()).pathname !== '/review/all') return route.fallback();
		await new Promise<void>((go) => held.push(async () => go()));
		await route.fallback();
	});
	await skip(page).click();
	await expect.poll(() => held.length).toBe(1);
	await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
	await expect.poll(() => held.length).toBe(2);
	for (const go of held) await go();
	await page.waitForURL((url) => url.pathname === '/review');
	await expect(titles(page)).toHaveCount(1);
	await page.waitForTimeout(500);
	await expect(page.locator('.toast')).toHaveCount(1);
});

test('at the end the sign says so, and then the list, where the last answer can be undone', async ({
	page
}) => {
	await resetBackend({ idle: true });
	await only(page, ['Film 05', 'Film 06']);
	await start(page);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await use(page);
	const end = page.getByTestId('pass-end');
	await expect(end).toBeVisible();
	await expect(film(page)).toHaveText('Reviews complete');
	await expect(end.getByRole('status')).toHaveText('Reviewed: 1 · Skipped: 1');
	await expect(end.getByRole('link', { name: 'Back to Review' })).toHaveAttribute(
		'href',
		'/review'
	);
	await expect(bar(page)).toHaveCount(0);
	// By itself, a moment later.
	await page.waitForURL((url) => url.pathname === '/review', { timeout: 4_000 });
	await expect(titles(page)).toHaveText([/^Film 05/]);
	await expect(previous(page)).toContainText('Previous: Film 06 (1956) · Top pick kept · Deployed');

	// The same Undo: the pass goes on where it was.
	await previous(page).getByRole('button', { name: 'Undo' }).click();
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 2');
	expect(await listed()).toContain('Film 06');
	await skip(page).click();
	await expect(end.getByRole('status')).toHaveText('Reviewed: 0 · Skipped: 2');
	await end.getByRole('link', { name: 'Back to Review' }).click();
	await expect(titles(page)).toHaveCount(2);
	await expect(previous(page)).toHaveCount(0);
	// The pass is over: the button starts another, with every movie in it.
	await page.getByTestId('review-all').click();
	await at(page, 'Film 05', 12);
	await expect(place(page)).toHaveText('Review all · 1 of 2');
});

test('with less motion asked for there is no end screen: the list says it', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await resetBackend({ idle: true });
	await signIn(page);
	await only(page, ['Film 05', 'Film 06']);
	const ended = await watchEnd(page);
	await page.goto('/review');
	await page.getByTestId('review-all').click();
	await at(page, 'Film 05', 12);
	await skip(page).click();
	await at(page, 'Film 06', 13);
	await skip(page).click();
	await expect(titles(page)).toHaveCount(2);
	await expect(page.locator('.toast')).toHaveText(/Reviews complete · Reviewed: 0 · Skipped: 2/);
	expect(ended()).toBe(false);
});

test('the way back ends the pass', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await use(page);
	await at(page, 'Film 06', 13);
	await bar(page).getByRole('link', { name: 'Back to Review' }).click();
	await expect(titles(page)).toHaveCount(3);
	// The answer is said once more here, and "Open run" is no part of it.
	await expect(previous(page)).toContainText('Previous: Film 05 (1955) · Top pick kept');
	// Gone with the page.
	await page.getByRole('navigation').getByRole('link', { name: 'Library' }).click();
	await page
		.getByRole('navigation')
		.getByRole('link', { name: /Review/ })
		.click();
	await expect(titles(page)).toHaveCount(3);
	await expect(previous(page)).toHaveCount(0);
});

test('with nothing to review there is no pass: the list, which says so', async ({ page }) => {
	await resetBackend({ idle: true, review: 'none' });
	await signIn(page);
	const ended = await watchEnd(page);
	await page.goto('/review/all');
	await page.waitForURL((url) => url.pathname === '/review');
	await expect(page.getByText('No runs awaiting review')).toBeVisible();
	await expect(page.locator('.toast')).toHaveCount(0);
	expect(ended()).toBe(false);
});

test('a list that cannot be read is said, and "Try again" goes on', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	let down = true;
	await page.route('**/api/review', (route) =>
		down ? route.fulfill({ status: 503, json: { detail: 'Database: Starting' } }) : route.fallback()
	);
	// Skipped, the movie stays open, and "Skip" can be pressed again.
	await skip(page).click();
	const failed = page.getByRole('alert').filter({ hasText: 'Failed to load: Database: Starting' });
	await expect(failed).toBeVisible();
	await at(page, 'Film 05', 12);
	await expect(skip(page)).toBeEnabled();
	await skip(page).click();
	await expect(failed).toBeVisible();
	down = false;
	await failed.getByRole('button', { name: 'Try again' }).click();
	await at(page, 'Film 06', 13);
	await expect(failed).toHaveCount(0);
	await expect(place(page)).toHaveText('Review all · 2 of 4');

	// Answered, the movie is done with: the pass's own page says it.
	down = true;
	await use(page);
	await expect(failed).toBeVisible();
	expect(new URL(page.url()).pathname).toBe('/review/all');
	await expect(previous(page)).toContainText('Previous: Film 06 (1956)');
	down = false;
	await failed.getByRole('button', { name: 'Try again' }).click();
	await at(page, 'Film 08', 17);
	await expect(place(page)).toHaveText('Review all · 3 of 4');
});

test('the keys in a pass: n skips, p does nothing, and the legend says so', async ({ page }) => {
	await resetBackend({ idle: true });
	await start(page);
	await page.getByTestId('shortcuts-toggle').click();
	const legend = page.getByTestId('shortcuts-legend');
	await expect(legend.locator('span').filter({ hasText: /^n/ })).toHaveText('n Skip');
	await expect(legend).not.toContainText('Next or previous run');
	const reads: string[] = [];
	page.on('request', (r) => {
		if (new URL(r.url()).pathname === '/api/review') reads.push(r.url());
	});
	await page.keyboard.press('p');
	await page.waitForTimeout(300);
	await at(page, 'Film 05', 12);
	expect(reads).toEqual([]);
	await page.keyboard.press('n');
	await at(page, 'Film 06', 13);
	await expect(place(page)).toHaveText('Review all · 2 of 4');
	expect(await listed()).toHaveLength(4);
	// The tab in the address keeps the pass.
	await page.getByRole('tab', { name: /Rejected/ }).click();
	await expect(bar(page)).toBeVisible();
	// (On the tabs the keys are the tabs' own.)
	await place(page).click();
	await page.keyboard.press('n');
	await at(page, 'Film 08', 17);
});

test('a run opened from its card has no pass: today’s page', async ({ page }) => {
	await resetBackend({ idle: true });
	await signIn(page, '/review');
	await titles(page).first().getByRole('link').click();
	await expect(film(page)).toHaveText('Film 05');
	expect(new URL(page.url()).search).toBe('');
	await expect(bar(page)).toHaveCount(0);
	await expect(page.locator('main').getByRole('link', { name: 'Review' })).toHaveText('Review');
	await page.getByTestId('shortcuts-toggle').click();
	await expect(page.getByTestId('shortcuts-legend')).toContainText('n/p Next or previous run');
	await expect(page.getByTestId('preview')).toBeVisible();
	await page.keyboard.press('p');
	await expect(film(page)).toHaveText('Heat');
	await page.keyboard.press('n');
	await expect(film(page)).toHaveText('Film 05');
	await use(page);
	// It stays, with the result, Undo, and "Next run".
	const result = page.getByTestId('answer-result');
	await expect(result).toBeVisible();
	await expect(result.getByRole('button', { name: 'Undo' })).toBeVisible();
	await expect(film(page)).toHaveText('Film 05');
	await expect(previous(page)).toHaveCount(0);
	await result.getByRole('button', { name: 'Next run' }).click();
	await expect(film(page)).toHaveText('Film 06');
	await expect(bar(page)).toHaveCount(0);
});

test('an unranked pass: a poster chosen, a run dismissed', async ({ page }) => {
	await resetBackend({ idle: true, unranked: true, hold: true });
	await queueRuns([40, 41]);
	await releaseJobs();
	await expect.poll(async () => (await listed()).length, ARRIVES).toBe(7);
	await signIn(page);
	// Only the unranked ones, so the pass is theirs.
	await answers(
		page,
		'**/api/review',
		(body) =>
			(body.items = body.items.filter((i: { run_type: string }) => i.run_type === 'unranked'))
	);
	await page.goto('/review');
	await page.getByTestId('review-all').click();
	await at(page, 'Film 09', 18);
	await use(page);
	await expect(previous(page)).toContainText('Previous: Film 09 (1959) · Poster chosen · Deployed');
	await page.getByTestId('dismiss-run').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Dismiss' }).click();
	await expect(previous(page)).toContainText(
		/^Previous: Film 4[01] \(199[01]\) · Dismissed\s+Undo/
	);
	await expect(place(page)).toHaveText('Review all · 3 of 3');
});

for (const theme of ['dark', 'light'] as const)
	test(`every screen of a pass fits a phone and passes the axe check in the ${theme} theme`, async ({
		page
	}) => {
		test.setTimeout(60_000);
		await resetBackend({ idle: true, hold: true });
		await signIn(page);
		await open(page, '/review', theme);
		const main = page.locator('main');
		await page.setViewportSize({ width: 390, height: 844 });
		await expect(page.getByTestId('review-all')).toBeVisible();
		await fits(page, main);
		await page.getByTestId('review-all').click();
		await at(page, 'Film 05', 12);
		// The next movie has a line of its own there, with "Skip" at its end.
		const where = (await place(page).boundingBox())!;
		const ahead = (await next(page).boundingBox())!;
		const button = (await skip(page).boundingBox())!;
		expect(ahead.y).toBeGreaterThanOrEqual(where.y + where.height);
		expect(button.x).toBeGreaterThan(ahead.x + ahead.width);
		await use(page);
		await at(page, 'Film 06', 13);
		await expect(previous(page)).toContainText('Deploying');
		await fits(page, main);
		await passes(page, 'a run of a pass');
		await page.setViewportSize({ width: 1440, height: 900 });
		const wide = (await place(page).boundingBox())!;
		const beside = (await skip(page).boundingBox())!;
		expect(Math.abs(wide.y + wide.height / 2 - (beside.y + beside.height / 2))).toBeLessThan(3);

		await queueRuns([40]);
		for (const title of ['Film 08', 'Heat']) {
			await skip(page).click();
			await expect(film(page)).toHaveText(title);
			await expect(page.getByTestId('preview')).toBeVisible();
		}
		await page.setViewportSize({ width: 390, height: 844 });
		await skip(page).click();
		await expect(page.getByTestId('pass-waiting')).toBeVisible();
		await fits(page, main);
		// The turning mark never ends, and the check waits for what moves.
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await passes(page, 'waiting');
		await page.emulateMedia({ reducedMotion: 'no-preference' });
		// The end, held open: the page's own timer is a minute instead.
		await page.addInitScript(() => {
			const set = window.setTimeout.bind(window) as (go: TimerHandler, ms?: number) => number;
			window.setTimeout = ((go: TimerHandler, ms?: number) =>
				set(go, ms === 1500 ? 60_000 : ms)) as typeof window.setTimeout;
		});
		await page.route('**/api/review', (route) =>
			route.fulfill({ json: { items: [], running: 0, queued: 0 } })
		);
		await open(page, '/review/all', theme);
		await expect(page.getByTestId('pass-end')).toBeVisible();
		await fits(page, main);
		await passes(page, 'the end');
	});
