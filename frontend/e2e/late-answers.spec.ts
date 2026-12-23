import type { Page } from '@playwright/test';
import { answers, holdNext, holdPosts } from './checks';
import { expect, test } from './fixtures';
import { failNext, holdJobs, receivedBodies, releaseJobs, resetBackend, signIn } from './helpers';

// An answer that comes once its page, or what was asked for on it, is gone.

const WHY = 'The fake failed this request on purpose';
const noProfile = (page: Page) => page.getByTestId('no-profile-dialog');
const tiles = (page: Page) => page.getByTestId('movie-tile');

/** Let the page act on what it was just sent. */
const settle = (page: Page) => page.evaluate(() => new Promise((done) => setTimeout(done, 200)));

/** Go to another page of the app by a link, which loads no new document. */
async function follow(page: Page, path: string) {
	await page.evaluate((to) => {
		const link = Object.assign(document.createElement('a'), { href: to });
		document.querySelector('main')!.append(link);
		link.click();
	}, path);
	await page.waitForURL((url) => url.pathname + url.search === path);
}

test.describe('"No taste profile" opens only where a run was asked for', () => {
	const button = (page: Page, testid: string) => page.getByTestId(testid).click();
	const starts: Record<string, { path: string; start: (page: Page) => Promise<void> }> = {
		'the Library': {
			path: '/',
			start: (page) => page.getByRole('button', { name: /^Run missing/ }).click()
		},
		'a movie page': {
			path: '/movies/2',
			start: (page) => page.getByRole('button', { name: 'Run', exact: true }).click()
		},
		'the Review list': { path: '/review', start: (page) => button(page, 'rerun-all') },
		'a run page': { path: '/review/12', start: (page) => button(page, 'rerun-movie') },
		Activity: {
			path: '/activity',
			// The issue of a failed run.
			start: (page) =>
				page
					.getByTestId('issue')
					.filter({ hasText: 'Heat (1995)' })
					.getByRole('button', { name: 'Retry' })
					.click()
		},
		'the text profile popup': {
			path: '/review',
			start: async (page) => {
				await button(page, 'text-profile-button');
				await button(page, 'profile-item-textless');
				await button(page, 'activate-profile');
				await page.getByRole('button', { name: 'Apply', exact: true }).click();
			}
		}
	};
	for (const [where, { path, start }] of Object.entries(starts))
		test(`not after ${where} was left`, async ({ page }) => {
			await resetBackend({ profile: 'none', needsPoster: 2, batch: 'done' });
			await signIn(page, '/settings');
			// Over from Settings, so that Back leaves the page without loading another.
			await follow(page, path);
			const answer = await holdNext(page, '**/api/taste');
			await start(page);
			await page.evaluate(() => history.back());
			await page.waitForURL('**/settings');
			await expect(page.getByRole('tab', { name: 'General' })).toBeVisible();
			await answer();
			await settle(page);
			await expect(noProfile(page)).toHaveCount(0);
		});
});

test('Library: "Run selected" given up before its check answers asks nothing later', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	const toggle = page.getByTestId('toggle-select');
	const question = page.getByRole('dialog', { name: /selected movie/ });
	await toggle.click();
	await tiles(page).nth(0).click();
	const answer = await holdNext(page, '**/api/taste');
	await page.getByTestId('run-selected').click();
	await toggle.click();
	await answer();
	await settle(page);
	await toggle.click();
	await tiles(page).nth(1).click();
	await expect(page.getByTestId('select-bar')).toContainText('Selected: 1');
	await settle(page);
	await expect(question).toHaveCount(0);

	// Asked again, it asks.
	await page.getByTestId('run-selected').click();
	await expect(question).toHaveCount(1);
});

test('Library: "Try again" after a failed reload reads the list again, however much is shown', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	// Four movies, on one page: every page is loaded.
	await page.getByLabel('Review').selectOption('yes');
	await expect(tiles(page)).toHaveCount(4);
	await holdJobs();
	await page.getByTestId('sync-now').click();
	await expect(page.getByTestId('sync-note')).toContainText('Sync: Queued');
	await failNext('/api/movies', 500, 'GET');
	await releaseJobs();
	const failed = page.getByRole('alert').filter({ hasText: WHY });
	await expect(failed).toContainText(`Failed to load: ${WHY}`, { timeout: 10_000 });
	const again = page.waitForRequest((request) => /\/api\/movies\?.*page=1\b/.test(request.url()));
	await failed.getByRole('button', { name: 'Try again' }).click();
	await again;
	await expect(failed).toHaveCount(0);
	await expect(tiles(page)).toHaveCount(4);
});

test('a movie page keeps its own run when the one of the movie before answers late', async ({
	page
}) => {
	await resetBackend();
	await signIn(page, '/settings');
	const meta = page.getByTestId('run-meta');
	await answers(page, '**/api/movies/5', (movie) => (movie.latest_run_id = 12));
	const answer = await holdNext(page, '**/api/runs/12');
	const asked = page.waitForRequest('**/api/runs/12');
	await follow(page, '/movies/5');
	await expect(page.getByRole('heading', { name: 'Film 05' })).toBeVisible();
	await asked;
	// Straight from one movie to the other: the page itself stays, and shows another movie.
	await follow(page, '/movies/1');
	await expect(page.getByRole('heading', { name: 'Heat' })).toBeVisible();
	await expect(meta).toContainText('Run 11 ·');
	await answer();
	await settle(page);
	await expect(meta).toContainText('Run 11 ·');
});

test('a movie page queues the movie its button was pressed for', async ({ page }) => {
	await resetBackend();
	await signIn(page, '/movies/5');
	await expect(page.getByRole('heading', { name: 'Film 05' })).toBeVisible();
	const posts: string[] = [];
	page.on('request', (request) => {
		if (request.method() === 'POST') posts.push(new URL(request.url()).pathname);
	});
	const answer = await holdNext(page, '**/api/taste');
	const run = page.getByRole('button', { name: 'Run', exact: true });
	await run.click();
	await follow(page, '/movies/1');
	await expect(page.getByRole('heading', { name: 'Heat' })).toBeVisible();
	await expect(run).toBeEnabled();
	await answer();
	await settle(page);
	expect(posts).toEqual(['/api/movies/5/run']);
	// The movie opened meanwhile says nothing of it.
	await expect(run).toBeEnabled();
	await expect(page.getByTestId('run-job')).toHaveCount(0);
});

test.describe('a restore belongs to the movie it was started on', () => {
	const note = (page: Page) => page.getByTestId(/^restore-(job|note)$/);

	/** Start a restore of Heat's newest deployment. */
	async function restore(page: Page) {
		const deployments = page.getByTestId('poster-history');
		await deployments.getByRole('button', { name: 'Restore', exact: true }).first().click();
		await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click();
	}

	/** Alien's page is open and says nothing of a restore: its own can be started. */
	async function untouched(page: Page) {
		await expect(page.getByRole('heading', { name: 'Alien' })).toBeVisible();
		await expect(note(page)).toHaveCount(0);
		await expect(page.getByRole('button', { name: 'Restore', exact: true })).toBeEnabled();
	}

	for (const [what, status] of [
		['queued', undefined],
		['refused', 409]
	] as const)
		test(`${what} after another movie was opened`, async ({ page }) => {
			await resetBackend({ hold: true });
			await signIn(page, '/movies/1');
			const url = /\/api\/deployments\/\d+\/restore$/;
			const release = await holdPosts(page, url, status);
			const sent = page.waitForRequest(url);
			await restore(page);
			await sent;
			await follow(page, '/movies/2');
			await untouched(page);
			const reply = page.waitForResponse(url);
			release();
			await (await reply).finished();
			await settle(page);
			await untouched(page);
			await releaseJobs();
		});

	test('ended after another movie was opened', async ({ page }) => {
		await resetBackend({ hold: true });
		await signIn(page, '/movies/1');
		await restore(page);
		await expect(note(page)).toBeVisible();
		// The next look at the job is on its way when the page changes, and finds it ended.
		const asked = page.waitForRequest(/\/api\/jobs\/\d+$/);
		const answer = await holdNext(page, /\/api\/jobs\/\d+$/, (job) => (job.state = 'succeeded'));
		await asked;
		await follow(page, '/movies/2');
		await untouched(page);
		const reads: string[] = [];
		page.on('request', (request) => reads.push(new URL(request.url()).pathname));
		await answer();
		await settle(page);
		await untouched(page);
		expect(reads.filter((path) => /^\/api\/(movies|deployments)/.test(path))).toEqual([]);
		await expect(page.getByText('Restore: Succeeded')).toHaveCount(0);
		await releaseJobs();
	});

	test('asked about when another movie was opened', async ({ page }) => {
		await resetBackend();
		await signIn(page, '/movies/2');
		await follow(page, '/movies/1');
		const deployments = page.getByTestId('poster-history');
		await deployments.getByRole('button', { name: 'Restore', exact: true }).first().click();
		await expect(page.getByRole('dialog')).toBeVisible();
		await page.evaluate(() => history.back());
		await untouched(page);
		await expect(page.getByRole('dialog')).toHaveCount(0);
	});
});

test('Text profile: a save needs nothing more read, so it cannot be sent twice', async ({
	page
}) => {
	await resetBackend();
	await signIn(page, '/review');
	await page.getByTestId('text-profile-button').click();
	const popup = page.getByTestId('text-profiles');
	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Studio');
	// The list never answers again.
	await page.route('**/api/text-profiles', (route) =>
		route.request().method() === 'GET' ? undefined : route.fallback()
	);
	await popup.getByTestId('save-profile').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(popup.getByTestId('save-profile')).toHaveCount(0);
	await expect(popup.getByTestId('activate-profile')).toBeEnabled();
	await expect(popup.getByTestId('profile-item-custom-3')).toHaveAttribute('aria-current', 'true');
	await expect(popup.getByTestId('draft-item')).toHaveCount(0);

	// Deleted, it is gone from the list, with nothing more to read either.
	await popup.getByTestId('delete-profile').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).last().click();
	await expect(popup.getByTestId('profile-item-custom-3')).toHaveCount(0);
	await expect(popup.getByTestId('profile-title')).toHaveText('Title only');
	expect(await receivedBodies('/api/text-profiles')).toHaveLength(1);
});

test('Text profile: while "Set as active" waits, nothing else can be started in the popup', async ({
	page
}) => {
	await resetBackend();
	await signIn(page, '/review');
	await page.getByTestId('text-profile-button').click();
	const popup = page.getByTestId('text-profiles');
	await popup.getByTestId('profile-item-textless').click();
	let answer = () => {};
	const held = new Promise<void>((resolve) => (answer = resolve));
	await page.route('**/api/text-profiles/2/activate', async (route) => {
		await held;
		await route.continue();
	});
	await popup.getByTestId('activate-profile').click();
	for (const testid of ['new-profile', 'profile-item-title_only']) {
		const box = (await popup.getByTestId(testid).boundingBox())!;
		await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
	}
	await expect(popup.getByTestId('draft-item')).toHaveCount(0);
	await expect(popup.getByTestId('profile-title')).toHaveText('Textless');
	answer();
	await page.getByRole('button', { name: 'New runs only' }).click();
	await expect(popup.getByTestId('profile-item-textless')).toContainText('Active');
	// Once answered it goes on as before.
	await popup.getByTestId('new-profile').click();
	await expect(popup.getByTestId('draft-item')).toBeVisible();
});

test.describe('Movie text', () => {
	test.beforeEach(async ({ page }) => {
		await resetBackend();
		await signIn(page, '/review/12');
		await page.getByTestId('movie-text-button').click();
		await expect(page.getByTestId('movie-text')).toBeVisible();
	});

	/** Make Textless the active profile from "Edit profiles", and come back. */
	async function editActive(page: Page) {
		await page.getByTestId('edit-profiles').click();
		const profiles = page.getByTestId('text-profiles');
		await profiles.getByTestId('profile-item-textless').click();
		await profiles.getByTestId('activate-profile').click();
		await page.getByRole('button', { name: 'New runs only' }).click();
		await profiles.getByTestId('cancel-profiles').click();
	}

	test('a save needs nothing more read, so it cannot be sent twice', async ({ page }) => {
		const popup = page.getByTestId('movie-text');
		await page.route('**/api/text-profiles', () => {});
		await popup.getByTestId('profile-item-textless').click();
		await popup.getByTestId('save').click();
		await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();
		await expect(popup.getByTestId('save')).toBeDisabled();
		await expect(popup.getByTestId('profile-item-textless')).toContainText('Override');
		expect(await receivedBodies('/api/movies/5/text-settings')).toHaveLength(1);
	});

	test('a save counts the movie with the profile it now overrides with', async ({ page }) => {
		const popup = page.getByTestId('movie-text');
		await popup.getByTestId('edit-profiles').click();
		const profiles = page.getByTestId('text-profiles');
		await profiles.getByTestId('new-profile').click();
		await profiles.getByTestId('profile-name').fill('Studio');
		await profiles.getByTestId('save-profile').click();
		await expect(profiles.getByTestId('activate-profile')).toBeVisible();
		await profiles.getByTestId('cancel-profiles').click();
		await popup.getByTestId('profile-item-custom-3').click();
		await popup.getByTestId('save').click();
		await expect(popup.getByTestId('profile-item-custom-3')).toContainText('Override');
		await popup.getByTestId('edit-profiles').click();
		await profiles.getByTestId('profile-item-custom-3').click();
		await profiles.getByTestId('delete-profile').click();
		await expect(page.getByTestId('delete-overrides')).toHaveText(
			'Movies reverting to the active profile: 1'
		);
	});

	test('a re-sort shows, whatever can be read after it', async ({ page }) => {
		const popup = page.getByTestId('movie-text');
		await editActive(page);
		await expect(popup.getByTestId('run-line')).toHaveText('Run 12 · Sorted with: Title only');
		await failNext('/api/movies/5/text-settings', 500, 'GET');
		await popup.getByTestId('resort-run').click();
		await expect(page.getByText('Run 12: Re-sorted')).toBeVisible();
		await expect(popup.getByTestId('run-line')).toHaveCount(0);
		await expect(popup.getByTestId('popup-failure')).toHaveCount(0);
		// The page behind read the run again.
		await expect(page.getByTestId('review-run-meta')).not.toContainText('Text profile');
	});

	test('settings that cannot be read after "Edit profiles" say so, and are read again', async ({
		page
	}) => {
		const popup = page.getByTestId('movie-text');
		await failNext('/api/movies/5/text-settings', 500, 'GET');
		await editActive(page);
		const failure = popup.getByTestId('popup-failure');
		await expect(failure).toContainText(`Failed to load: ${WHY}`);
		await failure.getByRole('button', { name: 'Try again' }).click();
		await expect(failure).toHaveCount(0);
		await expect(popup.getByTestId('run-line')).toHaveText('Run 12 · Sorted with: Title only');
	});
});
