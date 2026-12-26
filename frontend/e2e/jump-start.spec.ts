import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import { answers, fits, holdPosts, open, passes } from './checks';
import { expect, test } from './fixtures';
import {
	failNext,
	holdJobs,
	queueRuns,
	receivedBodies,
	releaseJobs,
	resetBackend,
	signIn
} from './helpers';

// Jump start: an installation with too few hand-picked posters for a first taste profile. The
// fake needs `minLiked` of them, and queues a fifth more runs than are missing, the library's
// first movies first: Heat, Alien, Arrival, Film 05 (Moon cannot be run). `posters` is how many
// films hold a poster; Alien's was written by Marquee, so it is not the library's. A run or a
// build that is let go ends within three seconds, and is read within four more.

const ARRIVES = { timeout: 15_000 };

/** A run of a pass takes no answer until it has been in sight this long. */
const IN_SIGHT_MS = 650;

const NONE = { profile: 'none', review: 'none', idle: true } as const;

const card = (page: Page) => page.getByTestId('first-profile');
const question = (page: Page) => page.getByRole('radiogroup', { name: 'Hand-picked posters' });
const line = (page: Page) => page.getByTestId('jump-start-line');
const start = (page: Page) => page.getByTestId('jump-start-start');
const banner = (page: Page) => page.getByTestId('jump-start-banner');
const facts = (page: Page) => page.getByTestId('jump-start-facts');
const block = (page: Page) => page.getByTestId('jump-start-block');
const problem = (page: Page) => page.getByTestId('jump-start-problem');
const noneQueued = (page: Page) => page.getByTestId('jump-start-none-queued');
const rows = (page: Page) => page.getByTestId('review-row');

/** Pick an answer: the radio itself is not drawn, its label is what is pressed. */
const pick = (page: Page, answer: 'Yes' | 'No') =>
	question(page).getByText(answer, { exact: true }).click();

/** Change jump start past the page, as another tab would. */
async function elsewhere(act: 'start' | 'stop' | 'finish', body: object = {}) {
	const answer = await fetch(`${FAKE_URL}/api/jump-start/${act}`, {
		method: 'POST',
		headers: { 'x-api-key': E2E_API_KEY, 'content-type': 'application/json' },
		body: JSON.stringify(body)
	});
	expect(answer.ok, await answer.clone().text()).toBe(true);
}

/** Cancel every run that is queued, as "Cancel batch" does. */
async function cancelRuns() {
	const headers = { 'x-api-key': E2E_API_KEY };
	const found = await fetch(`${FAKE_URL}/api/jobs?kind=poster_run&state=queued&page_size=200`, {
		headers
	});
	for (const { id } of (await found.json()).items) {
		const answer = await fetch(`${FAKE_URL}/api/jobs/${id}/cancel`, { method: 'POST', headers });
		expect(answer.ok).toBe(true);
	}
}

/** What the page asks the API to change from here on. */
function writes(page: Page): string[] {
	const sent: string[] = [];
	page.on('request', (request) => {
		if (request.method() !== 'GET' && request.url().includes('/api/')) sent.push(request.url());
	});
	return sent;
}

/** Build the profile past the page, whatever is chosen. */
async function build() {
	const answer = await fetch(`${FAKE_URL}/api/taste/rebuild`, {
		method: 'POST',
		headers: { 'x-api-key': E2E_API_KEY, 'content-type': 'application/json' },
		body: '{"force":true}'
	});
	expect(answer.ok).toBe(true);
}

/** Setup's last step, with the first sync done. */
async function atLastStep(page: Page, options: Parameters<typeof resetBackend>[0]) {
	await resetBackend({ setup: 'incomplete', review: 'none', idle: true, ...options });
	await page.goto('/signin');
	await page.getByLabel('Username').fill('owner');
	await page.getByLabel('Password').fill('e2e-only-password-not-a-secret');
	await page.getByRole('button', { name: 'Sign in' }).click();
	await expect(page).toHaveURL(/\/setup\?step=/);
	await page.goto('/setup?step=sync');
	await page.getByTestId('setup-sync').click();
	await expect(page.getByTestId('setup-sync-state')).toHaveText('Succeeded', ARRIVES);
}

test.describe('setup', () => {
	test('with no library poster jump start is offered, and the app then opens on the Review list', async ({
		page
	}) => {
		await atLastStep(page, { posters: 0, minLiked: 3 });
		// Nothing to ask about, and why.
		await expect(line(page)).toHaveText('Posters to choose: 3');
		await expect(question(page)).toHaveCount(0);
		await expect(page.getByTestId('first-profile-note')).toContainText(
			'No posters named poster found in the movie folders.'
		);
		await expect(page.getByTestId('jump-start-note')).toHaveText(
			'Marquee fetches the posters of 4 movies, unranked. One is chosen for each on the Review page.'
		);
		await expect(page.getByTestId('first-profile-build')).toHaveCount(0);

		await holdJobs();
		await start(page).click();
		await expect(line(page)).toHaveText('Started · Runs queued: 4');
		// The button is gone, and what it did is where the focus is.
		await expect(start(page)).toHaveCount(0);
		await expect(line(page)).toBeFocused();
		await expect(page.getByTestId('first-profile-note')).toHaveCount(0);
		await expect(page.getByTestId('first-profile-status')).toHaveText('Not built');
		expect(await receivedBodies('/api/jump-start/start')).toEqual([{ hand_picked: null }]);
		// A reload finds it started.
		await page.reload();
		await expect(line(page)).toHaveText('Started · Runs queued: 4');

		await page.getByTestId('setup-open').click();
		await expect(page).toHaveURL(/\/review$/);
		await expect(facts(page)).toHaveText('Chosen: 0 of 3');
		await expect(page.getByTestId('pipeline')).toContainText('Queued: 4');
		await releaseJobs();
		await expect(rows(page)).toHaveCount(4, ARRIVES);
	});

	test('with library posters it asks who picked them, and offers nothing before', async ({
		page
	}) => {
		await atLastStep(page, { minLiked: 3 });
		await expect(question(page)).toBeVisible();
		await expect(card(page)).toContainText(
			'Yes: Marquee learns from the library posters · No: Written by a tool, such as Radarr or a media server'
		);
		for (const answer of ['Yes', 'No'])
			await expect(question(page).getByRole('radio', { name: answer })).not.toBeChecked();
		await expect(card(page).getByRole('button')).toHaveCount(0);

		// Enough, and the owner's: the profile is built from them.
		await pick(page, 'Yes');
		await expect(page.getByTestId('first-profile-count')).toHaveText(/^\d\d$/);
		await expect(page.getByTestId('first-profile-build')).toBeVisible();
		await expect(page.getByTestId('first-profile-later')).toBeVisible();
		await expect(line(page)).toHaveCount(0);

		// Not the owner's: none of them counts.
		await pick(page, 'No');
		await expect(line(page)).toHaveText('Posters to choose: 3');
		await expect(page.getByTestId('first-profile-build')).toHaveCount(0);
		await expect(page.getByTestId('first-profile-count')).toHaveCount(0);
		await expect(page.getByTestId('first-profile-later')).toHaveCount(0);
		await start(page).click();
		await expect(line(page)).toContainText('Started · Runs queued: ');
		// The answer stands, and is no longer to be changed.
		await expect(question(page).getByRole('radio', { name: 'No' })).toBeChecked();
		await expect(question(page).getByRole('radio', { name: 'Yes' })).toBeDisabled();
		expect(await receivedBodies('/api/jump-start/start')).toEqual([{ hand_picked: false }]);
	});

	test('a few hand-picked posters count, and are read before any run is queued', async ({
		page
	}) => {
		await atLastStep(page, { posters: 3, minLiked: 5 });
		await pick(page, 'Yes');
		await expect(line(page)).toHaveText('From the library: 2 · Posters to choose: 3');
		await holdJobs();
		await start(page).click();
		await expect(line(page)).toHaveText('Started · Reading library posters');
		expect(await receivedBodies('/api/jump-start/start')).toEqual([{ hand_picked: true }]);
		await page.getByTestId('setup-open').click();
		await expect(facts(page)).toHaveText('Chosen: 0 of 5 · Reading library posters');
		// There is nothing below to choose from yet.
		await expect(banner(page)).not.toContainText('Choose one');
		await releaseJobs();
		await expect(facts(page)).toHaveText('Chosen: 2 of 5', ARRIVES);
		await expect(banner(page)).toContainText('Choose one for each movie below.');
		await expect(rows(page)).toHaveCount(4, ARRIVES);
	});

	test('a start that needs the answer after all asks for it', async ({ page }) => {
		// The sync that found the posters ended after the page read this.
		await answers(page, '**/api/taste/seed/preview', (body) => {
			Object.assign(body, { posters: 0, movie_ids: [] });
		});
		await atLastStep(page, { minLiked: 3 });
		await expect(question(page)).toHaveCount(0);
		await start(page).click();
		const row = page.getByTestId('hand-picked-row');
		await expect(row).toContainText('Hand-picked: Required');
		await expect(start(page)).toHaveCount(0);
		await pick(page, 'No');
		await expect(row).not.toContainText('Hand-picked: Required');
		await start(page).click();
		await expect(line(page)).toContainText('Started');
		expect(await receivedBodies('/api/jump-start/start')).toEqual([
			{ hand_picked: null },
			{ hand_picked: false }
		]);
	});

	test('models that are missing keep the library’s posters from being used, and that is said', async ({
		page
	}) => {
		await answers(page, '**/api/taste/seed/preview', (body) => {
			body.refusal = 'Model files are missing';
		});
		await atLastStep(page, { minLiked: 3 });
		// Asked first: no press is offered that would be refused for want of the answer.
		await expect(question(page)).toBeVisible();
		await expect(card(page).getByRole('button')).toHaveCount(0);
		const reason = page.getByTestId('first-profile-note');
		await expect(reason).toHaveText('Model files are missing');
		// Enough of them, so neither a build nor a start is to be had: the reason says why.
		await pick(page, 'Yes');
		await expect(question(page).getByRole('radio', { name: 'Yes' })).toBeChecked();
		await expect(card(page).getByRole('button')).toHaveCount(0);
		await expect(reason).toHaveText('Model files are missing');
		await pick(page, 'No');
		await expect(line(page)).toHaveText('Posters to choose: 3');
		await expect(reason).toHaveText('Model files are missing');
		await start(page).click();
		await expect(line(page)).toContainText('Started');
		expect(await receivedBodies('/api/jump-start/start')).toEqual([{ hand_picked: false }]);
	});

	test('a build from the library that failed is no part of a jump start', async ({ page }) => {
		await atLastStep(page, { minLiked: 3 });
		await holdJobs();
		const failed = { state: 'failed', error: 'Posters not readable' };
		await answers(page, '**/api/jobs/*', (body) => Object.assign(body, failed));
		await answers(page, '**/api/taste/seed/preview', (body) => {
			if (body.job) Object.assign(body.job, failed);
		});
		await pick(page, 'Yes');
		await page.getByTestId('first-profile-build').click();
		const reason = page.getByTestId('first-profile-reason');
		await expect(reason).toHaveText('Posters not readable');
		await expect(page.getByTestId('first-profile-status')).toHaveText('Failed');
		await failNext('/api/taste/seed', 409);
		await page.getByTestId('first-profile-build').click();
		const refused = page.getByTestId('first-profile-refused');
		await expect(refused).toContainText('Not queued: ');
		await pick(page, 'No');
		await expect(refused).toHaveCount(0);
		await expect(reason).toHaveCount(0);
		await failNext('/api/jump-start/start', 409);
		await start(page).click();
		await expect(refused).toContainText('Not started: ');
		await start(page).click();
		await expect(line(page)).toContainText('Started');
		await expect(refused).toHaveCount(0);
		await expect(reason).toHaveCount(0);
		await expect(page.getByTestId('first-profile-status')).toHaveText('Not built');
	});

	test('a refused start says so once, and a library too small is said beforehand', async ({
		page
	}) => {
		await atLastStep(page, { posters: 0, minLiked: 30, movies: 6 });
		await expect(page.getByTestId('jump-start-note')).toHaveText(
			'Movies in library: 5 · Required: 30'
		);
		await failNext('/api/jump-start/start', 409);
		await start(page).click();
		await expect(page.getByTestId('first-profile-refused')).toHaveText(
			'Not started: The fake failed this request on purpose'
		);
		await start(page).click();
		await expect(line(page)).toContainText('Started');
		await expect(page.getByTestId('first-profile-refused')).toHaveCount(0);
	});
});

test('from the start on the Taste page to ranked runs, by way of "Review all"', async ({
	page
}) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 2 });
	await signIn(page, '/taste');
	await expect(line(page)).toHaveText('Posters to choose: 2');
	// The header says that there is no profile.
	await expect(page.getByTestId('first-profile-status')).toHaveCount(0);
	await start(page).click();
	await expect(block(page)).toContainText(
		'Required before any ranked run · Built from: Chosen posters'
	);
	await expect(block(page)).toContainText('Jump start: In progress · Chosen: 0 of 2');
	await expect(block(page).getByRole('status')).toBeFocused();
	await block(page).getByRole('link', { name: 'Open Review' }).click();

	// One gold button on the list: "Review all".
	await expect(facts(page)).toHaveText('Chosen: 0 of 2');
	await expect(banner(page)).toContainText(
		'A taste profile needs 2 chosen posters. Choose one for each movie below. ' +
			'Run type stays Unranked until the profile is built.'
	);
	await expect(rows(page)).toHaveCount(3, ARRIVES);
	await expect(page.getByTestId('review-all')).toHaveClass(/primary/);

	await page.getByTestId('review-all').click();
	const film = page.getByRole('heading', { level: 1 });
	const opened = new Set<string>();
	for (const place of ['1 of 3', '2 of 3']) {
		await expect(page.getByTestId('pass-place')).toContainText(place);
		await expect(page.getByTestId('preview')).toBeVisible();
		opened.add((await film.textContent())!);
		await page.waitForTimeout(IN_SIGHT_MS);
		if (place === '2 of 3') await holdJobs();
		await page.getByTestId('use-poster').click();
	}
	expect(opened.size).toBe(2);

	// The second poster is enough: the third movie is not opened.
	const end = page.getByTestId('pass-end');
	await expect(end).toContainText('Jump start complete');
	await expect(end).toContainText('Chosen: 2 of 2');
	await expect(end.getByRole('link', { name: 'Back to Review' })).toBeVisible();
	await expect(page).toHaveURL(/\/review$/);
	await expect(facts(page)).toHaveText('Chosen: 2 of 2 · Taste profile: Building');
	await expect(banner(page).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
	await expect(banner(page)).not.toContainText('Choose one');
	await expect(page.getByTestId('jump-start-stop')).toHaveCount(0);

	await releaseJobs();
	await expect(facts(page)).toHaveText('Taste profile: Built · Liked posters: 2', ARRIVES);
	await expect(banner(page)).toContainText(
		'Ranked runs check and rank the posters and name a top pick. ' +
			'Run type can be changed later in Settings.'
	);
	await banner(page).getByRole('button', { name: 'Switch to Ranked' }).click();
	await expect(page.getByText('Run type: Ranked', { exact: true })).toBeVisible();
	await expect(banner(page)).toHaveCount(0);
	await expect(page.getByRole('heading', { name: 'Review', level: 1 })).toBeFocused();
	// The movie not reached is still there to answer.
	await expect(rows(page)).toHaveCount(1);
	expect(await receivedBodies('/api/jump-start/finish')).toEqual([{ run_type: 'ranked' }]);
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-ranked')).toBeChecked();
	await expect(page.getByTestId('run-type-ranked')).toBeEnabled();
	await page.goto('/taste');
	await expect(page.getByTestId('taste-status')).toContainText('Up to date');
});

test('the last answer undone from the list brings the pass back', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 1 });
	await elsewhere('start');
	await signIn(page, '/review');
	await expect(rows(page)).toHaveCount(2, ARRIVES);
	await holdJobs();
	await page.getByTestId('review-all').click();
	await expect(page.getByTestId('preview')).toBeVisible();
	const first = (await page.getByRole('heading', { level: 1 }).textContent())!;
	await page.waitForTimeout(IN_SIGHT_MS);
	await page.getByTestId('use-poster').click();
	await expect(page.getByTestId('pass-end')).toContainText('Jump start complete');
	await expect(page).toHaveURL(/\/review$/);
	await page.getByTestId('previous').getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(first);
	await expect(page.getByTestId('pass-bar')).toBeVisible();
	// It is answered again: the target is reached again.
	await page.waitForTimeout(IN_SIGHT_MS);
	await page.getByTestId('use-poster').click();
	await expect(page.getByTestId('pass-end')).toContainText('Chosen: 1 of 1');
});

test('"Keep Unranked" ends jump start too, and ranked runs come before "Review all"', async ({
	page
}) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	let phase = 'ready';
	await answers(page, '**/api/jump-start', (body) => {
		if (phase && body.state === 'active') Object.assign(body, { phase, liked: 3, locked: false });
	});
	await signIn(page, '/review');
	await expect(rows(page)).toHaveCount(4, ARRIVES);
	await expect(banner(page).getByRole('button', { name: 'Switch to Ranked' })).toHaveClass(
		/primary/
	);
	await expect(page.getByTestId('review-all')).not.toHaveClass(/primary/);
	await expect(banner(page).getByRole('progressbar')).toHaveCount(0);

	// The fake has built nothing, so it refuses, and the banner goes by what is so.
	phase = '';
	await banner(page).getByRole('button', { name: 'Keep Unranked' }).click();
	await expect(
		page.getByText('Not saved: The taste profile is not built', { exact: true })
	).toBeVisible();
	await expect(facts(page)).toHaveText('Chosen: 0 of 3');
	await expect(page.getByTestId('review-all')).toHaveClass(/primary/);

	// Built elsewhere meanwhile.
	await build();
	await expect(facts(page)).toContainText('Taste profile: Built', { timeout: 20_000 });
	await banner(page).getByRole('button', { name: 'Keep Unranked' }).click();
	await expect(banner(page)).toHaveCount(0);
	await expect(page.getByTestId('review-all')).toHaveClass(/primary/);
	expect((await receivedBodies('/api/jump-start/finish')).at(-1)).toEqual({
		run_type: 'unranked'
	});
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-unranked')).toBeChecked();
	await expect(page.getByTestId('run-type-ranked')).toBeEnabled();
});

test('"Stop jump start" asks, cancels what is queued, and leaves the list', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page, '/review');
	await expect(rows(page)).toHaveCount(4, ARRIVES);
	await holdJobs();
	await queueRuns([40]);
	const stop = page.getByTestId('jump-start-stop');
	await stop.click();
	const ask = page.getByRole('dialog', { name: 'Stop jump start?' });
	await expect(ask).toContainText(
		'Run type stays Unranked and can be changed in Settings. Queued runs are canceled. ' +
			'Chosen posters keep counting toward the taste profile.'
	);
	await ask.getByRole('button', { name: 'Cancel' }).click();
	expect(await receivedBodies('/api/jump-start/stop')).toEqual([]);
	await expect(banner(page)).toBeVisible();

	await stop.click();
	await failNext('/api/jump-start/stop', 409);
	await ask.getByRole('button', { name: 'Stop jump start' }).click();
	await expect(ask).toContainText('Not stopped: The fake failed this request on purpose');
	await ask.getByRole('button', { name: 'Stop jump start' }).click();
	await expect(ask).toHaveCount(0);
	await expect(banner(page)).toHaveCount(0);
	await expect(page.getByRole('heading', { name: 'Review', level: 1 })).toBeFocused();
	await expect(rows(page)).toHaveCount(4);

	// The run type is the owner's again, and stays what it was.
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-unranked')).toBeChecked();
	await expect(page.getByTestId('run-type-ranked')).toBeEnabled();
	await expect(page.getByTestId('run-new-movies-note')).toHaveText(
		'Applies to: Movies added by a sync'
	);

	// The Taste page counts on, and offers to go on.
	await page.goto('/taste');
	await expect(card(page)).toContainText('Liked posters');
	await expect(page.getByTestId('jump-start-liked')).toHaveText('0 of 3 required');
	await expect(line(page)).toHaveCount(0);
	await start(page).click();
	await expect(block(page)).toContainText('Jump start: In progress · Chosen: 0 of 3');
	expect((await receivedBodies('/api/jump-start/start')).at(-1)).toEqual({ hand_picked: null });
});

test('the Settings page holds Run type and pauses new movies while it is active', async ({
	page
}) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await signIn(page, '/settings?tab=automation');
	const type = page.getByTestId('run-type-note');
	const paused = page.getByTestId('run-new-movies-note');
	await expect(type).toHaveText('Applies to: New runs');
	await expect(paused).toHaveText('Applies to: Movies added by a sync');
	await page.getByText('Unranked', { exact: true }).click();
	await page.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();

	// Started elsewhere while the tab is open: Ranked is refused, and the row says why. What
	// else was changed is kept.
	await elsewhere('start');
	await page.getByText('Ranked', { exact: true }).click();
	const retention = page.getByTestId('schedule-retention-interval');
	await retention.selectOption('0');
	await page.getByTestId('save').click();
	await expect(
		page.getByText('Not saved: Run type: Locked to Unranked until jump start is complete')
	).toBeVisible();
	await expect(type).toHaveText('Locked: Unranked until jump start is complete');
	await expect(page.getByTestId('run-type-unranked')).toBeChecked();
	await expect(retention).toHaveValue('0');
	await page.getByTestId('save').click();
	await expect
		.poll(() => receivedBodies('/api/settings').then((all) => all.at(-1)))
		.toEqual({
			retention_interval_hours: 0
		});

	await page.reload();
	await expect(type).toHaveText('Locked: Unranked until jump start is complete');
	for (const name of ['ranked', 'unranked'])
		await expect(page.getByTestId(`run-type-${name}`)).toBeDisabled();
	await expect(paused).toHaveText('Paused: Jump start in progress');
	await expect(page.getByTestId('run-new-movies')).toBeDisabled();
});

test('once the profile is built a saved run type ends jump start', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page, '/settings?tab=automation');
	await expect(page.getByTestId('run-type-note')).toContainText('Locked');
	// The open tab learns of the build by itself.
	await build();
	await expect(page.getByTestId('run-type-note')).toHaveText('Applies to: New runs', {
		timeout: 20_000
	});
	await expect(page.getByTestId('run-new-movies')).toBeDisabled();
	await page.getByText('Ranked', { exact: true }).click();
	await page.getByTestId('save').click();
	await expect(page.getByTestId('run-new-movies-note')).toHaveText(
		'Applies to: Movies added by a sync'
	);
	await expect(page.getByTestId('run-new-movies')).toBeEnabled();
});

test('a start refused because of what happened meanwhile shows what is so', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await signIn(page, '/taste');
	await expect(start(page)).toBeVisible();
	await build();
	await expect
		.poll(async () => {
			const headers = { 'x-api-key': E2E_API_KEY };
			const taste = await fetch(`${FAKE_URL}/api/taste`, { headers });
			return ((await taste.json()) as { profile_ready: boolean }).profile_ready;
		})
		.toBe(true);
	await start(page).click();
	await expect(page.getByTestId('taste-status')).toContainText('Up to date');
	await expect(card(page)).toHaveCount(0);
});

test('a first build that an answer queued after a stop is followed on the Taste page', async ({
	page
}) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 1 });
	await elsewhere('start');
	await signIn(page, '/review');
	await expect(rows(page)).toHaveCount(2, ARRIVES);
	await elsewhere('stop');
	await holdJobs();
	await rows(page).first().getByRole('link').first().click();
	await page.getByTestId('use-poster').click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	const sent = writes(page);
	await page.goto('/taste');
	await expect(page.getByTestId('build-profile-job')).toContainText('Build: Queued');
	await expect(page.getByTestId('build-profile-start')).toBeDisabled();
	await releaseJobs();
	await expect(page.getByTestId('taste-status')).toContainText('Up to date', ARRIVES);
	expect(sent).toEqual([]);
});

test('a build from the library found under way is followed, and nothing is sent', async ({
	page
}) => {
	await resetBackend({ ...NONE, minLiked: 3 });
	await holdJobs();
	const headers = { 'x-api-key': E2E_API_KEY };
	expect((await fetch(`${FAKE_URL}/api/taste/seed`, { method: 'POST', headers })).ok).toBe(true);
	await signIn(page);
	const sent = writes(page);
	await page.goto('/taste');
	await expect(page.getByTestId('first-profile-status')).toHaveText('Queued');
	await releaseJobs();
	await expect(page.getByTestId('taste-status')).toContainText('Up to date', ARRIVES);
	expect(sent).toEqual([]);
});

test('the Taste page offers nothing before it knows where jump start stands', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page);
	let go = () => {};
	const held = new Promise<void>((resolve) => (go = resolve));
	await page.route('**/api/jump-start', async (route) => {
		await held;
		await route.fallback();
	});
	await page.goto('/taste');
	await expect(page.getByTestId('taste-status')).toContainText('Not built');
	await expect(page.locator('main').getByText('Loading…', { exact: true }).first()).toBeVisible();
	await expect(card(page)).toHaveCount(0);
	go();
	await expect(block(page)).toBeVisible();
	// It cannot be read: the card is there, and says so.
	await page.route('**/api/jump-start', (route) => route.abort());
	await page.reload();
	await expect(card(page)).toContainText('Failed to load: ');
});

test('Run type shows Unranked when it locks while the tab is open', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await signIn(page);
	// Not known yet, so it is asked for again.
	let known = false;
	await page.route('**/api/jump-start', (route) => (known ? route.fallback() : route.abort()));
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-ranked')).toBeChecked();
	const retention = page.getByTestId('schedule-retention-interval');
	await retention.selectOption('0');
	await elsewhere('start');
	known = true;
	await expect(page.getByTestId('run-type-note')).toContainText('Locked: ', { timeout: 20_000 });
	await expect(page.getByTestId('run-type-unranked')).toBeChecked();
	await expect(retention).toHaveValue('0');
});

test('an installation that never started it sees no change', async ({ page }) => {
	await resetBackend({ idle: true });
	await signIn(page, '/review');
	await expect(rows(page).nth(1)).toBeVisible();
	await expect(page.getByTestId('review-all')).toHaveClass(/primary/);
	await expect(page.locator('main')).not.toContainText(/jump start/i);
	await page.goto('/settings?tab=automation');
	await expect(page.getByTestId('run-type-note')).toHaveText('Applies to: New runs');
	await expect(page.getByTestId('run-type-ranked')).toBeEnabled();
	await expect(page.getByTestId('run-new-movies')).toBeEnabled();
	await expect(page.locator('main')).not.toContainText(/jump start/i);
	await page.goto('/taste');
	await expect(page.getByTestId('taste-status')).toContainText('Up to date');
	await expect(page.locator('main')).not.toContainText(/jump start/i);
	// Heat holds the owner's poster, so its run asks before it is replaced.
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await expect(page.getByRole('dialog', { name: 'Replace your poster?' })).toBeVisible();
});

for (const state of ['stopped', 'complete'] as const)
	test(`a library poster that is not the owner’s is replaced without asking once it is ${state}`, async ({
		page
	}) => {
		await resetBackend({ ...NONE, posters: 4, minLiked: 5 });
		await elsewhere('start', { hand_picked: false });
		await signIn(page, '/review');
		const heat = rows(page).filter({ hasText: 'Heat' });
		await expect(heat).toHaveCount(1, ARRIVES);
		if (state === 'stopped') await elsewhere('stop');
		else {
			await build();
			await expect(facts(page)).toContainText('Taste profile: Built', { timeout: 20_000 });
			await elsewhere('finish', { run_type: 'unranked' });
		}
		await page.reload();
		await expect(rows(page).first()).toBeVisible();
		await expect(banner(page)).toHaveCount(0);
		await heat.getByRole('link').first().click();
		await expect(page.locator('main')).toContainText('Current poster');
		await page.getByTestId('use-poster').click();
		await expect(page.getByTestId('answer-result')).toContainText('Poster chosen');
	});

test('a reply that comes after its page was left changes no page', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	const change: { body: object | null } = { body: null };
	await answers(page, '**/api/jump-start', (body) => Object.assign(body, change.body));
	await signIn(page, '/');
	const link = (name: RegExp) => page.getByRole('navigation').getByRole('link', { name });
	const search = page.getByLabel('Search movies');

	/** Press, leave for the Library before the reply, and let it come. */
	const late = async (url: string, press: () => Promise<void>, status?: number) => {
		const release = await holdPosts(page, `**${url}`, status);
		await press();
		await page.goBack();
		await expect(page).toHaveURL(/\/$/);
		await search.focus();
		const reply = page.waitForResponse(`**${url}`);
		release();
		await (await reply).finished();
		await page.waitForTimeout(300);
		await expect(search).toBeFocused();
		// Now, not once a message has closed by itself.
		expect(await page.getByRole('button', { name: 'Close message' }).count()).toBe(0);
		await expect(page.getByRole('dialog')).toHaveCount(0);
		await page.unroute(`**${url}`);
	};

	await link(/Taste/).click();
	await late('/api/jump-start/start', () => start(page).click());

	const stop = async () => {
		await page.getByTestId('jump-start-stop').click();
		await page.getByRole('dialog').getByRole('button', { name: 'Stop jump start' }).click();
	};
	await link(/Review/).click();
	await late('/api/jump-start/stop', stop, 409);
	await link(/Review/).click();
	await late('/api/jump-start/stop', stop);

	await elsewhere('start');
	const again = () => problem(page).getByRole('button', { name: 'Try again' }).click();
	change.body = { problem: { kind: 'runs', text: 'Runs: Not queued: Newest 5 runs failed' } };
	await page.reload();
	await link(/Review/).click();
	await late('/api/jump-start/start', again, 409);
	await link(/Review/).click();
	await late('/api/jump-start/start', again);
	change.body = null;
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await holdJobs();
	await elsewhere('start');
	await cancelRuns();
	await page.reload();
	const more = () => noneQueued(page).getByRole('button', { name: 'Try again' }).click(ARRIVES);
	await link(/Review/).click();
	await late('/api/jump-start/start', more, 409);
	await link(/Review/).click();
	await late('/api/jump-start/start', more);
	await releaseJobs();
	change.body = { liked: 3, problem: { kind: 'profile', text: 'Taste profile: Not built' } };
	await page.reload();
	await link(/Review/).click();
	await late('/api/taste/rebuild', again, 409);

	change.body = null;
	await build();
	await expect(async () => {
		await page.reload();
		await link(/Review/).click();
		await expect(facts(page)).toContainText('Taste profile: Built', { timeout: 1_000 });
	}).toPass({ timeout: 20_000 });
	const ranked = () => banner(page).getByRole('button', { name: 'Switch to Ranked' }).click();
	await page.goto('/');
	await link(/Review/).click();
	await late('/api/jump-start/finish', ranked, 409);
	await link(/Review/).click();
	await late('/api/jump-start/finish', ranked);
	await link(/Review/).click();
	await expect(rows(page).first()).toBeVisible();
	await expect(banner(page)).toHaveCount(0);
});

test('a library poster that is not the owner’s is replaced without asking', async ({ page }) => {
	const use = async (handPicked: boolean) => {
		await resetBackend({ ...NONE, posters: 4, minLiked: 5 });
		await elsewhere('start', { hand_picked: handPicked });
		// Heat holds a library poster; its run is asked for by hand when such posters count.
		if (handPicked) await queueRuns([1]);
		await page.goto('/review');
		const heat = page.getByTestId('review-row').filter({ hasText: 'Heat' });
		await expect(heat).toHaveCount(1, ARRIVES);
		await heat.getByRole('link').first().click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Heat');
		await expect(page.getByTestId('preview')).toBeVisible();
		await page.getByTestId('use-poster').click();
	};
	await resetBackend(NONE);
	await signIn(page);
	const ask = page.getByRole('dialog', { name: 'Replace your poster?' });
	await use(true);
	await expect(ask).toBeVisible();
	await use(false);
	const result = page.getByTestId('answer-result');
	await expect(result).toContainText('Poster chosen');
	await expect(ask).toHaveCount(0);
	// One is not enough for a first profile, so nothing is built.
	await expect(result.getByTestId('exemplar-changes')).toContainText('Chosen poster · Liked');
	await expect(result.getByTestId('rebuild-job')).toHaveCount(0);
	// The list counts it when it is next in sight.
	await page
		.getByRole('navigation')
		.getByRole('link', { name: /Review/ })
		.click();
	await expect(facts(page)).toHaveText('Chosen: 1 of 5');
});

test('an answer and its undo on a run opened by itself change the count', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page, '/review');
	await rows(page).first().getByRole('link').first().click(ARRIVES);
	await page.getByTestId('use-poster').click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	const back = page.getByRole('navigation').getByRole('link', { name: /Review/ });
	await back.click();
	await expect(facts(page)).toHaveText('Chosen: 1 of 3');
	await page.goBack();
	await page.getByTestId('run-events').getByRole('button', { name: /Undo/ }).click();
	await expect(page.getByText(/^Answer \d+: Undone/)).toBeVisible();
	// The menu's own link: no reload that would read it again.
	await page.route('**/api/jump-start', (route) => route.abort());
	await back.click();
	await expect(facts(page)).toHaveText('Chosen: 0 of 3');
});

test('an answer undone on the Taste page changes the count there', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page, '/review');
	await rows(page).first().getByRole('link').first().click(ARRIVES);
	await page.getByTestId('use-poster').click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	// Stopped, so nothing follows it.
	await elsewhere('stop');
	await page.goto('/taste');
	await expect(page.getByTestId('jump-start-liked')).toHaveText('1 of 3 required');
	await page.locator('main').getByRole('button', { name: /^Undo/ }).click();
	await expect(page.getByTestId('jump-start-liked')).toHaveText('0 of 3 required');
});

test('what keeps jump start from going on is said, with a way to try again', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	const change: { body: object | null } = { body: null };
	await answers(page, '**/api/jump-start', (body) => Object.assign(body, change.body));

	change.body = { problem: { kind: 'runs', text: 'Runs: Not queued: Newest 5 runs failed' } };
	await signIn(page, '/review');
	await expect(problem(page)).toContainText('Runs: Not queued: Newest 5 runs failed');
	await expect(problem(page).getByRole('link')).toHaveCount(0);
	await expect(banner(page)).toContainText('Choose one for each movie below.');
	change.body = null;
	await problem(page).getByRole('button', { name: 'Try again' }).click();
	await expect(problem(page)).toHaveCount(0);
	await expect(banner(page).getByRole('heading', { name: 'Jump start' })).toBeFocused();
	expect((await receivedBodies('/api/jump-start/start')).at(-1)).toEqual({ hand_picked: null });

	// The profile was not built: the build is tried again, here or on the Taste page.
	const text = 'Taste profile: Not built: Liked posters: 2 of 3 required';
	change.body = { liked: 3, problem: { kind: 'profile', text } };
	await page.reload();
	await expect(problem(page)).toContainText(text);
	await expect(facts(page)).toHaveText('Chosen: 3 of 3');
	await expect(banner(page)).not.toContainText('Choose one');
	await failNext('/api/taste/rebuild', 409);
	await problem(page).getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByText('Not queued: The fake failed this request on purpose')).toBeVisible();
	await problem(page).getByRole('link', { name: 'Open Taste' }).click();
	await expect(page).toHaveURL(/\/taste$/);
	await expect(page.getByTestId('build-profile')).toContainText(
		'Required before any ranked run · Built from: Liked posters'
	);
	// Its headline names the profile, so the reason does not.
	await expect(page.getByTestId('taste-status')).toHaveText(/^\s*Taste profile: Not built\s*$/);
	await expect(page.getByTestId('build-profile-reason')).toHaveText(
		'Not built: Liked posters: 2 of 3 required'
	);
	change.body = null;
	await page.getByTestId('build-profile-start').click();
	await expect(page.getByTestId('taste-status')).toContainText('Up to date', ARRIVES);
	expect(await receivedBodies('/api/taste/rebuild')).toHaveLength(2);
});

test('with every queued run canceled the banner says so, and queues them again', async ({
	page
}) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await holdJobs();
	await elsewhere('start');
	const change: { body: object | null } = { body: null };
	await answers(page, '**/api/jump-start', (body) => Object.assign(body, change.body));
	await signIn(page, '/activity');
	const review = () =>
		page
			.getByRole('navigation')
			.getByRole('link', { name: /Review/ })
			.click();
	await review();
	await expect(page.locator('main')).toContainText('Queued: 4');
	await expect(noneQueued(page)).toHaveCount(0);

	await page
		.getByRole('navigation')
		.getByRole('link', { name: /Activity/ })
		.click();
	await page.locator('tr:has([data-testid="batch-toggle"]) .id a').click();
	await page.getByRole('button', { name: 'Cancel batch' }).click();
	await page.getByRole('dialog').getByRole('button', { name: 'Cancel batch' }).click();
	await expect(page.locator('main')).toContainText('Canceled: 4');
	await review();
	await expect(noneQueued(page)).toHaveText(/^\s*Runs queued: None\s*Try again\s*$/);
	await expect(banner(page)).toContainText('Choose one for each movie below.');
	await expect(problem(page)).toHaveCount(0);

	// Nothing to try again for: none could be queued, or something else is said.
	const no = [
		[{ available: 0 }, 'Movies left to queue: None.'],
		[{ problem: { kind: 'runs', text: 'Newest 5 runs failed' } }, 'Newest 5 runs failed'],
		[{ reading: true }, 'Reading library posters']
	] as const;
	for (const [body, said] of no) {
		change.body = body;
		await page.reload();
		await expect(banner(page)).toContainText(said);
		await expect(page.getByTestId('review-toolbar')).toBeVisible();
		await expect(noneQueued(page)).toHaveCount(0);
	}
	change.body = null;
	await page.reload();

	// A refusal leaves it there.
	const again = noneQueued(page).getByRole('button', { name: 'Try again' });
	await failNext('/api/jump-start/start', 409);
	await again.click();
	await expect(
		page.getByText('Not started: The fake failed this request on purpose')
	).toBeVisible();
	await expect(noneQueued(page)).toBeVisible();

	await again.click();
	await expect(noneQueued(page)).toHaveCount(0);
	await expect(banner(page).getByRole('heading', { name: 'Jump start' })).toBeFocused();
	await expect(page.locator('main')).toContainText('Queued: 4');
	expect((await receivedBodies('/api/jump-start/start')).at(-1)).toEqual({ hand_picked: null });

	// Only the Review page says it.
	await cancelRuns();
	await page.goto('/taste');
	await expect(block(page)).toContainText('Chosen: 0 of 3');
	await expect(page.getByText('Runs queued: None')).toHaveCount(0);
});

test('"Runs queued: None" does not flash where runs are only not counted yet', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 3, minLiked: 5 });
	await holdJobs();
	await elsewhere('start', { hand_picked: true });
	// The mark stays if the line was ever drawn.
	await page.addInitScript(() => {
		new MutationObserver(() => {
			if (document.querySelector('[data-testid="jump-start-none-queued"]'))
				sessionStorage.setItem('flashed', 'yes');
		}).observe(document, { childList: true, subtree: true });
	});
	const flashed = () => page.evaluate(() => sessionStorage.getItem('flashed'));
	// The list comes well after the status, so for a while they do not match.
	await page.route('**/api/review', async (route) => {
		await new Promise((done) => setTimeout(done, 400));
		await route.continue();
	});
	const change: { body: object | null } = { body: null };
	await answers(page, '**/api/jump-start', (body) => Object.assign(body, change.body));
	await signIn(page, '/review');
	await expect(facts(page)).toContainText('Reading library posters');
	await releaseJobs();
	await expect(facts(page)).toHaveText('Chosen: 2 of 5', ARRIVES);
	await expect(rows(page).first()).toBeVisible(ARRIVES);
	expect(await flashed()).toBeNull();

	// A list from before "Try again" that comes after it knows nothing of the runs it queued.
	await page.goto('/');
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await holdJobs();
	await elsewhere('start');
	await cancelRuns();
	await page.unroute('**/api/review');
	await page.route('**/api/review', async (route) => {
		const response = await route.fetch();
		await new Promise((done) => setTimeout(done, 1_500));
		await route.fulfill({ response });
	});
	change.body = { problem: { kind: 'runs', text: 'Newest 5 runs failed' } };
	await page.goto('/review');
	await expect(problem(page)).toBeVisible();
	change.body = null;
	await problem(page).getByRole('button', { name: 'Try again' }).click();
	await expect(banner(page).getByRole('heading', { name: 'Jump start' })).toBeFocused();
	await expect(page.locator('main')).toContainText('Queued: 4');
	expect(await flashed()).toBeNull();
});

test('the Taste page follows jump start, and shows the profile once it is built', async ({
	page
}) => {
	test.slow();
	await resetBackend({ ...NONE, posters: 3, minLiked: 5 });
	await holdJobs();
	await elsewhere('start', { hand_picked: true });
	await signIn(page, '/taste');
	await expect(block(page)).toContainText(
		'Jump start: In progress · Chosen: 0 of 5 · Reading library posters'
	);
	await expect(block(page).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
	await releaseJobs();
	await expect(block(page)).toContainText('Chosen: 2 of 5', ARRIVES);
	await expect(block(page).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
	await expect(block(page)).not.toContainText('Reading');
	await build();
	await expect(page.getByTestId('taste-status')).toContainText('Up to date', { timeout: 30_000 });
	await expect(block(page)).toHaveCount(0);
});

test('the banner notes a library that is too small, or has no movie left', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 30, movies: 6 });
	await holdJobs();
	await elsewhere('start');
	await signIn(page, '/review');
	const note = page.getByTestId('jump-start-note');
	await expect(note).toHaveText('Movies in library: 5 · Required: 30');
	// As many movies as posters are needed, and one of them is out of play.
	await resetBackend({ ...NONE, posters: 0, minLiked: 5, movies: 6 });
	await elsewhere('start');
	await page.goto('/review');
	await expect(rows(page)).toHaveCount(5, ARRIVES);
	await expect(note).toHaveCount(0);
	await rows(page).first().getByRole('link').first().click();
	await page.getByTestId('dismiss-run').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Dismiss' }).click();
	await expect(page.getByTestId('answer-result')).toContainText('Dismissed');
	await page
		.getByRole('navigation')
		.getByRole('link', { name: /Review/ })
		.click();
	await expect(note).toHaveText(
		'Movies left to queue: None. Run a movie from the Library, or add movies in Radarr and sync.'
	);
});

test('Activity names its runs "Jump start"', async ({ page }) => {
	await resetBackend({ ...NONE, posters: 0, minLiked: 3 });
	await elsewhere('start');
	await signIn(page, '/activity');
	await expect(page.locator('main')).toContainText('Jump start');
	await expect(page.locator('main')).toContainText('Movies: 4');
});

for (const theme of ['dark', 'light'] as const)
	for (const width of [1440, 390]) {
		test(`every state in the ${theme} theme at ${width} px is whole and passes the axe check`, async ({
			page
		}) => {
			test.slow();
			await page.setViewportSize({ width, height: 900 });
			const look = async (what: string) => {
				await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
				await passes(page, what);
				await fits(page, page.locator('main'));
			};
			await atLastStep(page, { posters: 3, minLiked: 5 });
			await expect(question(page)).toBeVisible();
			await look('setup: the question');
			await pick(page, 'Yes');
			await look('setup: jump start with some of the library’s posters');
			await pick(page, 'No');
			await look('setup: jump start');
			await holdJobs();
			await start(page).click();
			await expect(line(page)).toContainText('Started');
			await look('setup: started');

			await resetBackend({ ...NONE, posters: 3, minLiked: 3 });
			await open(page, '/taste', theme);
			await expect(question(page)).toBeVisible();
			await look('Taste: the question');
			await pick(page, 'No');
			await look('Taste: jump start');
			await start(page).click();
			await expect(block(page)).toBeVisible();
			await look('Taste: in progress');
			await open(page, '/settings?tab=automation', theme);
			await expect(page.getByTestId('run-type-note')).toContainText('Locked');
			await look('Settings: locked');

			const change: { body: object } = { body: {} };
			await answers(page, '**/api/jump-start', (body) => Object.assign(body, change.body));
			await open(page, '/review', theme);
			await expect(rows(page)).toHaveCount(4, ARRIVES);
			await look('Review: collecting');
			await page.getByTestId('jump-start-stop').click();
			await look('Review: the question before a stop');
			await fits(page, page.getByRole('dialog'));
			for (const [what, body] of [
				['a problem', { liked: 3, problem: { kind: 'profile', text: 'Taste profile: Not built' } }],
				['nothing left', { target: 30, available: 0 }],
				['no run queued', { target: 30 }],
				['building', { phase: 'building', liked: 3 }],
				['ready', { phase: 'ready', liked: 3 }]
			] as const) {
				change.body = body;
				await open(page, '/review', theme);
				await expect(banner(page)).toBeVisible();
				await look(`Review: ${what}`);
			}
			change.body = { state: 'stopped', phase: null };
			await open(page, '/taste', theme);
			await expect(page.getByTestId('jump-start-liked')).toBeVisible();
			await look('Taste: stopped');
		});
	}
