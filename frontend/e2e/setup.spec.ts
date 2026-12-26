import AxeBuilder from '@axe-core/playwright';
import { expect, test } from './fixtures';
import { APP_URL, E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { failNext, holdJobs, receivedBodies, releaseJobs, resetBackend } from './helpers';

async function makeAccount(page: import('@playwright/test').Page) {
	await page.goto('/setup?step=account');
	await page.getByLabel('Username').fill('projectionist');
	await page.getByLabel('Password', { exact: true }).fill('a long password');
	await page.getByLabel('Confirm password').fill('a long password');
	await page.getByRole('button', { name: 'Create account' }).click();
	await expect(page).toHaveURL(/\/setup\?step=library$/);
}

const board = (page: import('@playwright/test').Page) => page.getByTestId('reader-board');

test('setup walks from Welcome to the library', async ({ page }) => {
	await resetBackend({ setup: 'fresh' });
	await page.goto('/');
	await expect(board(page)).toHaveText('Setup');
	await expect(page.getByTestId('setup-check')).toHaveCount(5);
	await expect(page.getByTestId('setup-check').first()).toContainText('Database');
	await page.getByTestId('setup-begin').click();
	// As tall as the fields above it, and as sign-in's button.
	await expect(page.getByRole('button', { name: 'Create account' })).toHaveCSS('height', '40px');
	await makeAccount(page);

	// Radarr and the folders are in place: the step only shows them.
	await expect(page.getByTestId('radarr-status')).toHaveText('Connected');
	await expect(page.getByTestId('library-folders')).toBeVisible();
	// The folder status keeps to one line in setup's narrower card.
	await page.setViewportSize({ width: 1440, height: 900 });
	const status = page.getByTestId('folder-status').first();
	await expect(status).toContainText('62 of 62 · Writable');
	expect((await status.boundingBox())!.height).toBeLessThan(24);
	await expect(page.getByTestId('setup-note')).toHaveCount(0);
	await page.getByTestId('setup-next').click();

	await expect(board(page)).toHaveText('Step 3 of 5: Poster sources');
	await expect(page.getByTestId('tmdb-status')).toHaveText('Connected');
	await expect(page.getByRole('heading', { name: 'Optional sources' })).toBeVisible();
	await expect(page.getByTestId('connection-mediux')).toBeVisible();
	await page.getByTestId('setup-next').click();

	await expect(board(page)).toHaveText('Step 4 of 5: Posters');
	await page.getByTestId('poster-name-row').getByText('Movie file name').click();
	await page.getByTestId('run-new-movies').click();
	await page.getByTestId('setup-next').click();
	// A new file name asks first, as on the Automation tab.
	const confirm = page.getByRole('dialog', { name: 'Change the poster file name?' });
	await confirm.getByRole('button', { name: 'Save' }).click();
	await expect(board(page)).toHaveText('Step 5 of 5: First sync');
	// Saved through the Automation tab's own route, with what changed only.
	expect(await receivedBodies('/api/settings')).toContainEqual({
		poster_file_name: '{filename}',
		run_new_movies: true
	});

	// Nothing has synced yet, so setup cannot finish.
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Not run');
	await expect(page.getByTestId('setup-open')).toBeDisabled();
	await expect(page.getByTestId('setup-note')).toHaveText('Missing: Library sync');
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await expect(page.getByTestId('setup-movies')).toHaveText(/^\d+$/);
	await expect(page.getByTestId('setup-posters')).toHaveText(/^\d+$/);
	await expect(page.getByTestId('api-key-card')).toBeVisible();
	await expect(page.getByTestId('api-key-card')).not.toContainText(E2E_API_KEY);

	await page.getByTestId('setup-open').click();
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
	// Setup is over: its page sends the browser to the library.
	await page.goto('/setup');
	await expect(page).toHaveURL(/\/$/);
});

test('Welcome waits for the database and the worker, and names each fix', async ({ page }) => {
	await resetBackend({ setup: 'fresh', checks: 'problems' });
	await page.goto('/setup');
	const rows = page.getByTestId('setup-check');
	await expect(rows.nth(1)).toContainText('Not running. Restart the Marquee container.');
	await expect(rows.nth(2)).toContainText('Missing. Restart the Marquee container.');
	await expect(page.getByTestId('setup-begin')).toBeDisabled();
});

test('a step waits for its own needs, and a reload resumes where setup stands', async ({
	page
}) => {
	await resetBackend({ setup: 'incomplete', connections: 'not_set', folders: 'none' });
	await page.goto('/');
	await page.getByLabel('Username').fill('owner');
	await page.getByLabel('Password').fill('e2e-only-password-not-a-secret');
	await page.getByRole('button', { name: 'Sign in' }).click();
	// The first step not done, whatever the address asked for.
	await expect(page).toHaveURL(/\/setup\?step=library$/);
	await page.goto('/setup?step=sync');
	await expect(page).toHaveURL(/\/setup\?step=library$/);
	await expect(page.getByTestId('setup-note')).toHaveText(
		'Missing: Radarr connection, library folders'
	);
	await expect(page.getByTestId('setup-next')).toBeDisabled();
	// The folders card waits for Radarr, since it lists Radarr's folders.
	await expect(page.getByTestId('library-folders')).toHaveCount(0);

	await page.getByTestId('radarr-address').fill('http://radarr.example:7878');
	await page.getByTestId('radarr-key').fill('a-radarr-key-for-tests');
	await page.getByTestId('radarr-test').click();
	await page.getByTestId('radarr-save').click();
	await expect(page.getByTestId('radarr-status')).toHaveText('Connected');
	await expect(page.getByTestId('setup-note')).toHaveText('Missing: Library folders');

	const card = page.getByTestId('library-folders');
	await card.getByTestId('folders-detect').click();
	await card.getByTestId('save').click();
	await expect(page.getByTestId('setup-note')).toHaveCount(0);
	await page.getByTestId('setup-next').click();
	await expect(board(page)).toHaveText('Step 3 of 5: Poster sources');

	// A reload stays on the step; Back goes to the one before.
	await page.reload();
	await expect(board(page)).toHaveText('Step 3 of 5: Poster sources');
	await page.getByTestId('setup-back').click();
	await expect(board(page)).toHaveText('Step 2 of 5: Library');
	await page.goBack();
	await expect(board(page)).toHaveText('Step 3 of 5: Poster sources');
});

test('leaving a step with a card not saved asks first', async ({ page }) => {
	await resetBackend({ setup: 'fresh' });
	await makeAccount(page);
	await page.getByTestId('radarr-edit').click();
	await page.getByTestId('radarr-key').fill('a-radarr-key-for-tests');
	await page.getByTestId('setup-back').click();
	const dialog = page.getByRole('dialog', { name: 'Discard changes?' });
	await expect(dialog).toBeVisible();
	await dialog.getByRole('button', { name: 'Keep editing' }).click();
	await expect(board(page)).toHaveText('Step 2 of 5: Library');
	await page.getByTestId('setup-back').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Discard' }).click();
	await expect(board(page)).toHaveText('Step 1 of 5: Account');
});

test('sign-in carries the sign in its small form', async ({ page }) => {
	await resetBackend();
	await page.goto('/signin');
	await expect(board(page)).toHaveText('Sign in');
	await expect(page.getByRole('heading', { name: 'Marquee', level: 1 })).toBeVisible();
});

for (const theme of ['dark', 'light'] as const) {
	test(`every setup page passes the axe check in the ${theme} theme, and none scrolls sideways`, async ({
		page
	}) => {
		await resetBackend({ setup: 'fresh' });
		// Light at a phone's width, dark at a desktop's.
		await page.setViewportSize(
			theme === 'light' ? { width: 390, height: 900 } : { width: 1440, height: 900 }
		);
		await page.context().addCookies([{ name: 'marquee_theme', value: theme, url: APP_URL }]);
		const found: string[] = [];
		const check = async (name: string) => {
			await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
			// Measured once the sign's chase and the cards' rise have ended.
			await page.waitForFunction(() =>
				document.getAnimations().every((a) => a.playState !== 'running')
			);
			const result = await new AxeBuilder({ page }).analyze();
			const wide = await page.evaluate(
				() => document.documentElement.scrollWidth > window.innerWidth
			);
			if (wide) found.push(`${name}: scrolls sideways`);
			for (const v of result.violations)
				found.push(`${name}: ${v.id} ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
		};
		await page.goto('/setup');
		await expect(page.getByTestId('setup-check')).toHaveCount(5);
		await check('welcome');
		await page.goto('/setup?step=account');
		await check('account');
		await page.getByLabel('Username').fill('projectionist');
		await page.getByLabel('Password', { exact: true }).fill('a long password');
		await page.getByLabel('Confirm password').fill('a long password');
		await page.getByRole('button', { name: 'Create account' }).click();
		await expect(board(page)).toHaveText('Step 2 of 5: Library');
		await fetch(`${FAKE_URL}/api/settings`, {
			method: 'PUT',
			headers: { 'content-type': 'application/json', 'x-api-key': E2E_API_KEY },
			body: JSON.stringify({ theme })
		});
		for (const step of ['library', 'sources', 'posters', 'sync']) {
			await page.goto(`/setup?step=${step}`);
			await expect(page.getByTestId('setup-next').or(page.getByTestId('setup-open'))).toBeVisible();
			await check(step);
		}
		await page.context().clearCookies();
		await page.context().addCookies([{ name: 'marquee_theme', value: theme, url: APP_URL }]);
		await page.goto('/signin');
		await check('signin');
		expect(found).toEqual([]);
	});
}

async function signedInAtSync(page: import('@playwright/test').Page) {
	await page.goto('/signin');
	await page.getByLabel('Username').fill('owner');
	await page.getByLabel('Password').fill('e2e-only-password-not-a-secret');
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page).toHaveURL(/\/setup\?step=/);
	await page.goto('/setup?step=sync');
	await expect(board(page)).toHaveText('Step 5 of 5: First sync');
}

/** Say that the library's posters are the owner's own choices: enough of them build a profile. */
async function handPicked(page: import('@playwright/test').Page) {
	await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
}

test('the first taste profile is built from the library posters once the sync is done', async ({
	page
}) => {
	await resetBackend({ setup: 'incomplete' });
	await signedInAtSync(page);
	const panel = page.getByTestId('first-profile');
	await expect(panel.getByTestId('first-profile-status')).toHaveText('Not built');
	await expect(panel).toContainText('Requires: Library sync');
	await expect(panel.getByTestId('first-profile-build')).toHaveCount(0);

	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await handPicked(page);
	await expect(panel.getByTestId('first-profile-count')).toHaveText(/^\d+$/);
	const count = Number(await panel.getByTestId('first-profile-count').textContent());
	await panel.getByTestId('first-profile-build').click();

	// The wall fills as the posters are read, then the profile is built.
	await expect(panel.getByTestId('first-profile-read')).toHaveText(`${count} of ${count}`, {
		timeout: 15_000
	});
	await expect(panel.getByTestId('first-profile-wall').locator('img')).toHaveCount(
		Math.min(count, 32)
	);
	await expect(panel.getByTestId('first-profile-status')).toHaveText('Built', { timeout: 15_000 });
	await expect(panel.getByTestId('first-profile-build')).toHaveCount(0);

	// A reload finds it built and offers nothing more.
	await page.reload();
	await expect(page.getByTestId('first-profile').getByTestId('first-profile-status')).toHaveText(
		'Built'
	);
	await expect(page.getByTestId('setup-open')).toBeEnabled();
});

test('a refused sync or build says so once, and can be asked again', async ({ page }) => {
	const why = 'Not queued: The fake failed this request on purpose';
	await resetBackend({ setup: 'incomplete' });
	await signedInAtSync(page);
	await failNext('/api/sync', 409);
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-note')).toHaveText(why);
	expect(await page.getByText(why).count()).toBe(1);
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-note')).toHaveCount(0);
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });

	await handPicked(page);
	await failNext('/api/taste/seed', 409);
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('first-profile-refused')).toHaveText(why);
	expect(await page.getByText(why).count()).toBe(1);
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('first-profile-refused')).toHaveCount(0);
});

test('a reload while the profile is being built follows the same job', async ({ page }) => {
	await resetBackend({ setup: 'incomplete' });
	await signedInAtSync(page);
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await handPicked(page);
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('first-profile-status')).not.toHaveText('Not built');
	await page.reload();
	await expect(page.getByTestId('first-profile-status')).toHaveText('Built', { timeout: 15_000 });
	const jobs = (await (
		await fetch(`${FAKE_URL}/api/jobs?kind=taste_seed`, {
			headers: { 'x-api-key': E2E_API_KEY }
		})
	).json()) as { items: unknown[] };
	expect(jobs.items).toHaveLength(1);
});

/** Queue a job past the page, as another tab would. */
async function queue(path: '/api/sync' | '/api/taste/seed') {
	const answer = await fetch(`${FAKE_URL}${path}`, {
		method: 'POST',
		headers: { 'x-api-key': E2E_API_KEY }
	});
	expect(answer.status).toBe(202);
}

test('"Try again" after a failed load follows the sync already under way', async ({ page }) => {
	await resetBackend({ setup: 'incomplete', hold: true });
	await signedInAtSync(page);
	// The page has read the system: the failure below is for the reload.
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Not run');
	await queue('/api/sync');
	await failNext('/api/system', 500, 'GET');
	await page.reload();
	await expect(page.getByRole('alert')).toContainText('Failed to load:');
	await page.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Queued');
	await releaseJobs();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await expect(page.getByTestId('setup-open')).toBeEnabled();
});

test('"Try again" after a failed load follows the taste profile already being built', async ({
	page
}) => {
	await resetBackend({ setup: 'incomplete' });
	await signedInAtSync(page);
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await holdJobs();
	await queue('/api/taste/seed');
	await failNext('/api/taste/seed/preview', 500, 'GET');
	await page.reload();
	const panel = page.getByTestId('first-profile');
	await expect(panel.getByRole('alert')).toContainText('Failed to load:');
	await panel.getByRole('button', { name: 'Try again' }).click();
	await expect(panel.getByTestId('first-profile-status')).toHaveText('Queued');
	await releaseJobs();
	await expect(panel.getByTestId('first-profile-status')).toHaveText('Built', { timeout: 15_000 });
});

test('only the way on is gold: an optional source saves with a plain button', async ({ page }) => {
	await resetBackend({ setup: 'incomplete' });
	await signedInAtSync(page);
	await page.goto('/setup?step=sources');
	const fanart = page.getByTestId('connection-fanart');
	await expect(fanart.getByTestId('fanart-save')).not.toHaveClass(/primary/);
	await expect(page.getByTestId('setup-next')).toHaveClass(/primary/);
	// Runs cannot ask fanart.tv before it has a key, so there is nothing to switch.
	await expect(fanart.getByTestId('fanart-unused')).toHaveText('—');
	await expect(fanart.getByRole('switch')).toHaveCount(0);
	await fanart.getByTestId('fanart-key').fill('project-key-0a1b');
	await fanart.getByTestId('fanart-test').click();
	await fanart.getByTestId('fanart-save').click();
	const used = fanart.getByRole('switch', { name: 'Used in runs' });
	await expect(used).toBeVisible();
	await expect(fanart.getByTestId('fanart-unused')).toHaveCount(0);
	await fanart.getByTestId('fanart-edit').click();
	await expect(used).toBeVisible();
	await expect(fanart.getByTestId('fanart-save')).not.toHaveClass(/primary/);
});

test('with no poster in the library the reason is shown, and setup still finishes', async ({
	page
}) => {
	await resetBackend({ setup: 'incomplete', posters: 0 });
	await signedInAtSync(page);
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', { timeout: 15_000 });
	await expect(page.getByTestId('first-profile-note')).toContainText(
		'No posters named poster found in the movie folders.'
	);
	await expect(page.getByTestId('jump-start-start')).toBeVisible();
	await expect(page.getByTestId('first-profile-build')).toHaveCount(0);
	await page.getByTestId('setup-open').click();
	await expect(page).toHaveURL(/\/$/);
});
