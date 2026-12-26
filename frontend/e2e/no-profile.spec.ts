import { answers } from './checks';
import { expect, test, type Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { resetBackend, signIn } from './helpers';

const dialog = (page: Page) => page.getByTestId('no-profile-dialog');

/** Every run queued since the reset: the fake numbers jobs upward. */
async function runs(): Promise<number> {
	const answer = await fetch(`${FAKE_URL}/api/jobs?kind=poster_run`, {
		headers: { 'x-api-key': E2E_API_KEY }
	});
	return ((await answer.json()) as { total: number }).total;
}

test('every way to start a run says that no taste profile exists, and queues nothing', async ({
	page
}) => {
	await resetBackend({ profile: 'none', needsPoster: 2 });
	await signIn(page);
	const before = await runs();

	await page.goto('/');
	await page.getByRole('button', { name: /^Run missing/ }).click();
	await expect(dialog(page)).toContainText('No taste profile');
	await expect(dialog(page)).toContainText('Not queued. Build a taste profile first.');
	await dialog(page).getByRole('button', { name: 'Close' }).click();
	await expect(dialog(page)).toHaveCount(0);

	await page.getByTestId('toggle-select').click();
	await page.getByTestId('library-grid').getByRole('button').first().click();
	await page.getByTestId('run-selected').click();
	await expect(dialog(page)).toBeVisible();

	await page.goto('/movies/2');
	await page.getByRole('button', { name: /^Run/ }).first().click();
	await expect(dialog(page)).toBeVisible();

	await page.goto('/review');
	await page.getByTestId('rerun-all').click();
	await expect(dialog(page)).toBeVisible();

	await page.goto('/review/12');
	await page.getByTestId('rerun-movie').click();
	await expect(dialog(page)).toBeVisible();

	await page.goto('/taste');
	await page.getByRole('button', { name: 'Run blind evaluation' }).click();
	await expect(dialog(page)).toBeVisible();

	expect(await runs()).toBe(before);
	// Nothing on the way told the user to type a command.
	await expect(page.locator('body')).not.toContainText(/docker compose|marquee taste/);
});

test('the dialog leads to the Taste page, which builds the profile from the library', async ({
	page
}) => {
	await resetBackend({ profile: 'none' });
	await signIn(page);
	await page.goto('/movies/2');
	await page.getByRole('button', { name: /^Run/ }).first().click();
	await dialog(page).getByRole('button', { name: 'Open Taste' }).click();
	await expect(page).toHaveURL(/\/taste$/);

	await expect(page.getByTestId('taste-status')).toContainText('Taste profile: Not built');
	await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
	await expect(page.getByTestId('first-profile-count')).toHaveText(/^[1-9]\d*$/);
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('first-profile-status')).toHaveText(/^(Queued|Reading|Building)/);
	await expect(page.getByTestId('first-profile')).toHaveCount(0, { timeout: 15_000 });
	await expect(page.getByTestId('taste-status')).toContainText(/Taste profile\s+Up to date/);

	await page.goto('/movies/2');
	const before = await runs();
	await page.getByRole('button', { name: /^Run/ }).first().click();
	await expect.poll(runs).toBe(before + 1);
	await expect(dialog(page)).toHaveCount(0);
});

test('a profile that was lost is built again from the posters it learned from', async ({
	page
}) => {
	await resetBackend({ profile: 'lost' });
	await signIn(page);
	await page.goto('/taste');
	await expect(page.getByTestId('build-profile')).toContainText(
		'Required before any ranked run · Built from: Liked posters'
	);
	await expect(page.getByTestId('build-profile-count')).toHaveText(/^[1-9]\d*$/);
	await page.getByTestId('build-profile-start').click();
	await expect(page.getByTestId('build-profile-job')).toContainText(/^Build: .+ · Job \d+/);
	await expect(page.getByTestId('build-profile')).toHaveCount(0, { timeout: 15_000 });
});

test('a profile that cannot be built from the library says why on the page', async ({ page }) => {
	await resetBackend({ profile: 'none', posters: 0 });
	await signIn(page);
	await page.goto('/taste');
	await expect(page.getByTestId('first-profile-note')).toContainText(
		'No posters named poster found in the movie folders'
	);
	await expect(page.getByTestId('first-profile-build')).toHaveCount(0);
});

test('a rebuild with too few posters keeps its reason on the page', async ({ page }) => {
	await resetBackend({ rebuildSkipped: true });
	await signIn(page);
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Rebuild profile', exact: true }).click();
	await expect(
		page.getByText('Not rebuilt: Liked posters: 12 of 50 required · Current profile kept')
	).toBeVisible({ timeout: 10_000 });
	await expect(page.getByTestId('taste-status')).toContainText(/Taste profile\s+Up to date/);
});

test('the map’s card is read again once the first profile is built', async ({ page }) => {
	await resetBackend({ profile: 'none', map: 'none' });
	let built = false;
	await answers(page, '**/api/taste/map', (body) => {
		if (!built) body.state = 'no_profile';
	});
	await signIn(page);
	await page.goto('/taste');
	const line = page.getByTestId('taste-map-line');
	await expect(line).toHaveText('Taste profile: Not built');
	built = true;
	await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('taste-status')).toContainText(/Taste profile\s+Up to date/, {
		timeout: 15_000
	});
	await expect(line).toHaveText('Map: Not built');
});
