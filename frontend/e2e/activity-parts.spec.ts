import type { Page } from '@playwright/test';
import { answers, fits, holdNext, holdPosts, open, passes } from './checks';
import { expect, test } from './fixtures';
import { failNext, resetBackend, signIn } from './helpers';

// Activity's texts, its narrow layouts, where the focus goes, and what a request, a refusal, or
// a late answer leaves on the page.

const WHY = 'The fake failed this request on purpose';
const row = (page: Page, id: number) => page.locator(`tr[data-job="${id}"]`);
const link = (page: Page, id: number) =>
	row(page, id).getByRole('link', { name: `Job ${id}`, exact: true });
const detail = (page: Page) => page.getByTestId('job-detail');

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

test.describe('how it looks', () => {
	for (const theme of ['dark', 'light'])
		for (const width of [1440, 1100, 390])
			test(`everything at once passes in ${theme} at ${width} px`, async ({ page }) => {
				await page.emulateMedia({ reducedMotion: 'reduce' });
				await page.setViewportSize({ width, height: 900 });
				await resetBackend({
					batch: 'running',
					hold: true,
					issues: 'all',
					connections: 'unreachable'
				});
				await open(page, '/activity', theme);
				await page.getByTestId('batch-toggle').click();
				await expect(page.getByTestId('child-row').first()).toBeVisible();
				await fits(page, page.locator('main'));
				await passes(page, `the list, ${theme}, ${width}`);
				await link(page, 31).click();
				await expect(page.getByTestId('job-error')).toBeVisible();
				await fits(page, page.locator('main'));
				await passes(page, `a failed job, ${theme}, ${width}`);
				await link(page, 30).click();
				await expect(page.getByTestId('open-review')).toBeVisible();
				await fits(page, page.locator('main'));
				await passes(page, `a run, ${theme}, ${width}`);
				await page.locator('tr:has([data-testid="batch-toggle"]) .id a').click();
				await detail(page).getByRole('button', { name: 'Cancel batch' }).click();
				await passes(page, `the question, ${theme}, ${width}`);
			});

	test('beside an open job the headings are read aloud but take no room', async ({ page }) => {
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto('/activity');
		const heading = page.getByRole('columnheader', { name: 'Description' });
		await expect(heading).toBeVisible();
		await link(page, 31).click();
		await expect(detail(page)).toBeVisible();
		// Out of sight, and still in the table a screen reader reads, with its order.
		await expect.poll(async () => (await page.locator('thead').boundingBox())!.width).toBe(1);
		await expect(heading).toHaveCount(1);
		await expect(page.getByRole('columnheader', { name: 'Job', exact: true })).toHaveAttribute(
			'aria-sort',
			'descending'
		);
		// The number, the state, and the description of every row start at the same places.
		const starts = await page
			.getByTestId('job-row')
			.evaluateAll((rows) =>
				rows.map((el) =>
					['.id', '.state', '.what'].map((part) =>
						Math.round(el.querySelector(part)!.getBoundingClientRect().left)
					)
				)
			);
		expect(new Set(starts.map(String)).size).toBe(1);
	});

	test('a tall job scrolls beside the list, whole in the window', async ({ page }) => {
		await page.setViewportSize({ width: 1440, height: 560 });
		await page.goto('/activity');
		await link(page, 30).click();
		await expect(page.getByTestId('job-events')).toBeVisible();
		await page.mouse.wheel(0, 5000);
		const side = page.locator('.side', { has: detail(page) });
		await expect
			.poll(async () => side.evaluate((el) => el.scrollHeight > el.clientHeight))
			.toBe(true);
		const box = (await side.boundingBox())!;
		expect(box.height).toBeLessThanOrEqual(560);
	});
});

test.describe('its texts', () => {
	test('the schedules say when each is due, or that it is off', async ({ page }) => {
		await answers(page, '**/api/settings', (body) => {
			const at = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
			for (const schedule of body.schedules) {
				if (schedule.name === 'library_sync') schedule.next_due_at = at(339.5);
				if (schedule.name === 'db_backup') schedule.next_due_at = at(-3);
				if (schedule.name === 'retention') Object.assign(schedule, { interval: 0 });
			}
		});
		await page.goto('/activity');
		await expect(page.getByTestId('up-next')).toContainText('Next scheduled');
		await expect(page.getByTestId('up-next-library_sync')).toHaveText(
			/^\s*Library sync: In 5 h (39|40) min\s*$/
		);
		await expect(page.getByTestId('up-next-db_backup')).toHaveText(
			/^\s*Database backup: Due now\s*$/
		);
		await expect(page.getByTestId('up-next-retention')).toHaveText(/^\s*Retention: Off\s*$/);
		await expect(page.getByTestId('up-next-poster_recovery')).toContainText(
			'Missing poster recovery: '
		);
	});

	test('a job waiting for another attempt shows what ended the last one', async ({ page }) => {
		await answers(page, /\/api\/jobs\/32$/, (body) =>
			Object.assign(body, { error: 'The GPU process died (signal 9, SIGKILL)', attempt: 1 })
		);
		await page.goto('/activity?job=32');
		await expect(page.getByTestId('job-error')).toHaveText(
			'Last attempt: The GPU process died (signal 9, SIGKILL)'
		);
		// A queued job has not started: the dash is under Started, and only there.
		await expect(row(page, 32).locator('.when')).toHaveText('—');
	});

	test('stages and events are in words, never in the engine’s codes', async ({ page }) => {
		await answers(page, /\/api\/jobs\/32$/, (body) =>
			Object.assign(body, {
				state: 'running',
				progress: { current: 3, total: 10, message: 'gate-style start' }
			})
		);
		await answers(page, /\/api\/jobs\/32\/events$/, (body) => {
			const event = body.items[0];
			body.items = [
				['progress', 'ocr start'],
				['retry_scheduled', 'the share is away.'],
				['cancel_requested', null],
				['cancelled', null]
			].map(([type, message], n) => ({ ...event, id: 900 + n, type, message }));
		});
		await page.goto('/activity?job=32');
		await expect(page.getByTestId('job-headline')).toHaveText('3 of 10 · Style');
		const events = page.getByTestId('job-events').getByRole('listitem');
		await expect(events.locator('.type')).toHaveText([
			'Progress',
			'Retry scheduled',
			'Cancel requested',
			'Canceled'
		]);
		await expect(events.locator('.message')).toHaveText(['Reading text', 'The share is away.']);
	});

	test('a sync that stepped aside says why', async ({ page }) => {
		const skipped = (job: { id: number; state: string }) => {
			if (job.id === 31)
				Object.assign(job, {
					state: 'succeeded',
					error: null,
					counts_as_issue: false,
					result: { skipped: true, reason: 'Another library sync is running' }
				});
		};
		await answers(page, /\/api\/jobs\?/, (body) => body.items.forEach(skipped));
		await answers(page, /\/api\/jobs\/31$/, skipped);
		await page.goto('/activity?job=31');
		const why = 'Skipped: Another library sync is running';
		await expect(row(page, 31).locator('.result')).toHaveText(why);
		await expect(page.getByTestId('job-headline')).toHaveText(why);
	});

	test('every issue leads to the settings that mend it, in the words of the tab', async ({
		page
	}) => {
		await answers(page, '**/api/worker', (body) => {
			body.issues = [
				{ kind: 'developer_mode' },
				{ kind: 'connection', connection_kind: 'radarr', connection_status: 'unheard_of' },
				{ kind: 'health_check', failed_checks: 2 },
				{ kind: 'backup', backup_newest_at: null }
			];
			body.issues_total = 6;
		});
		await page.goto('/activity');
		const issues = page.getByTestId('issue');
		await expect(issues.locator('.text')).toHaveText([
			'Developer mode: On',
			'Radarr: Failed',
			'Health check: Failed · Checks: 2',
			'Database backup: Overdue · Newest: None'
		]);
		await expect(issues.getByRole('link')).toHaveText([
			'General settings',
			'Connections settings',
			'System settings',
			'Backups settings'
		]);
		await expect(page.getByTestId('worker-panel')).toContainText('Issues shown: 4 of 6');
	});

	test('what is not there yet, and what never was', async ({ page }) => {
		const events = await holdNext(page, /\/api\/jobs\/30\/events$/, (body) => (body.items = []));
		// The top bar's badge and the page both read the worker.
		let worker = () => {};
		const held = new Promise<void>((resolve) => (worker = resolve));
		await page.route('**/api/worker', async (route) => {
			await held;
			await route.continue();
		});
		await page.goto('/activity?job=30');
		await expect(page.getByTestId('worker-panel')).toHaveText(/^\s*Loading…/);
		const log = detail(page).getByRole('region', { name: 'Events' });
		await expect(log).toContainText('Loading…');
		await events();
		await expect(log).toContainText('No events');
		worker();
		await expect(page.getByTestId('worker-state')).toBeVisible();
		await expect(page.getByTestId('chip-active')).toHaveText(/^\s*Unfinished 1\s*$/);
		// The bar's parts name their stage and its time to the pointer.
		await expect(page.getByTestId('stage-bar').locator('.stage-bar span').first()).toHaveAttribute(
			'title',
			/^Download: \d/
		);
	});

	test('a movie found by a search names its batch, by number until it is read', async ({
		page
	}) => {
		await resetBackend({ batch: 'done' });
		const batch = await holdNext(page, /\/api\/jobs\/33$/);
		await page.goto('/activity?q=film+05');
		const line = page.getByTestId('in-batch');
		await expect(line).toHaveText('Batch: Job 33');
		await batch();
		await expect(line).toHaveText('Batch: Rerun all · Job 33');
	});

	test('a job retried today stands under today, beside older ones', async ({ page }) => {
		await answers(page, /\/api\/jobs\?/, (body) => {
			// By number, as the API lists them: 32 waits, 31 is from yesterday, 30 was retried.
			const yesterday = new Date();
			yesterday.setDate(yesterday.getDate() - 1);
			for (const job of body.items) {
				const at = (job.id === 31 ? yesterday : new Date()).toISOString();
				Object.assign(job, { created_at: at, started_at: job.id === 32 ? null : at });
			}
		});
		await page.goto('/activity');
		await expect(page.getByTestId('day').locator('.day')).toHaveText(['Today', 'Yesterday']);
		await expect(page.getByTestId('job-row').locator('.id')).toHaveText(['32', '30', '31']);
	});

	test('an empty list, and one that cannot be read', async ({ page }) => {
		await page.goto('/activity?q=nothing+like+it');
		await expect(page.getByTestId('no-jobs')).toHaveText('No matches');

		const list = /\/api\/jobs\?/;
		await answers(page, list, (body) => Object.assign(body, { items: [], total: 0 }));
		await page.goto('/activity');
		await expect(page.getByTestId('no-jobs')).toHaveText('No jobs');
		await page.unroute(list);

		await page.route(list, (route) => route.fulfill({ status: 503, json: {} }));
		await page.goto('/activity');
		const error = page.getByTestId('list-error');
		await expect(error).toContainText('Failed to load: API not ready');
		await page.unroute(list);
		await error.getByRole('button', { name: 'Try again' }).click();
		await expect(page.getByTestId('job-row')).toHaveCount(3);
		await expect(error).toHaveCount(0);

		// With rows already shown, they stay, and the line above them says they are old.
		await page.route(list, (route) => route.fulfill({ status: 503, json: {} }));
		await page.getByTestId('chip-failed').click();
		await expect(error).toHaveText('Failed to refresh: API not ready');
		await expect(page.getByTestId('job-row')).toHaveCount(3);
	});

	test('a job that cannot be read, and a batch whose movies cannot', async ({ page }) => {
		await page.goto('/activity?job=9999');
		await expect(page.getByTestId('job-detail-error')).toContainText(
			'Failed to load: Job not found'
		);
		await page.getByTestId('job-detail-error').getByRole('button', { name: 'Close' }).click();
		await expect(page).toHaveURL('/activity');

		await resetBackend({ batch: 'done' });
		await page.route(/\/api\/jobs\?.*parent_id/, (route) =>
			route.fulfill({ status: 504, json: {} })
		);
		await page.goto('/activity');
		const toggle = page.getByTestId('batch-toggle');
		await expect(toggle).toHaveAccessibleName(/^Show movies: Job \d+$/);
		await toggle.click();
		await expect(toggle).toHaveAccessibleName(/^Hide movies: Job \d+$/);
		await expect(page.getByTestId('jobs').getByRole('alert')).toHaveText(
			'Failed to load: API timed out'
		);

		// Read again and failing again, it is the same message: nothing is announced anew.
		await page
			.getByTestId('jobs')
			.getByRole('alert')
			.evaluate((el) => {
				const seen = window as unknown as { gone: number };
				seen.gone = 0;
				new MutationObserver(() => (seen.gone += el.isConnected ? 0 : 1)).observe(document.body, {
					childList: true,
					subtree: true
				});
			});
		const again = page.waitForResponse(/\/api\/jobs\?.*parent_id/);
		await row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }).click();
		await again;
		await expect(page.getByText('Job 31: Dismissed')).toBeVisible();
		await expect(page.getByTestId('jobs').getByRole('alert')).toHaveCount(1);
		expect(await page.evaluate(() => (window as unknown as { gone: number }).gone)).toBe(0);
	});
});

test.describe('what is asked of a job', () => {
	test('a refusal is said in words that name what did not happen', async ({ page }) => {
		await page.goto('/activity?job=31');
		await failNext('/api/jobs/31/retry', 409);
		await detail(page).getByRole('button', { name: 'Retry' }).click();
		await expect(page.getByText(`Not queued: ${WHY}`)).toBeVisible();
		await failNext('/api/jobs/31/dismiss', 409);
		await detail(page).getByRole('button', { name: 'Dismiss' }).click();
		await expect(page.getByText(`Not dismissed: ${WHY}`)).toBeVisible();

		await resetBackend({ batch: 'running', hold: true });
		await page.goto('/activity?job=32');
		await failNext('/api/jobs/32/cancel', 409);
		await detail(page).getByRole('button', { name: 'Cancel' }).click();
		await expect(page.getByText(`Not canceled: ${WHY}`)).toBeVisible();
	});

	test('every button of one job waits while one of them is asked', async ({ page }) => {
		const release = await holdPosts(page, '**/api/jobs/31/dismiss');
		await page.goto('/activity?job=31');
		await row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }).click();
		const issue = page.getByTestId('issue');
		const buttons = [
			issue.getByRole('button', { name: 'Retry: Job 31' }),
			issue.getByRole('button', { name: 'Dismiss: Job 31' }),
			row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }),
			detail(page).getByRole('button', { name: 'Retry' }),
			detail(page).getByRole('button', { name: 'Dismiss' })
		];
		for (const button of buttons) await expect(button).toBeDisabled();
		// Another job's are free.
		await link(page, 32).click();
		await expect(detail(page).getByRole('button', { name: 'Cancel' })).toBeEnabled();
		release();
		await expect(issue).toHaveCount(0);
		await expect(page.getByText('Job 31: Dismissed')).toBeVisible();
	});

	test('a batch is asked about first, and says how many jobs it takes along', async ({ page }) => {
		await resetBackend({ batch: 'running', hold: true });
		await page.goto('/activity');
		const batch = page.locator('tr:has([data-testid="batch-toggle"])');
		await batch.locator('.id a').click();
		const ask = detail(page).getByRole('button', { name: 'Cancel batch' });
		await expect(ask).toHaveClass(/danger/);
		await ask.click();
		const dialog = page.getByRole('dialog', { name: 'Cancel batch?' });
		await dialog.getByRole('button', { name: 'Keep batch' }).click();
		await expect(dialog).toHaveCount(0);
		await expect(ask).toBeFocused();

		const release = await holdPosts(page, '**/api/jobs/*/cancel');
		await ask.click();
		const confirm = dialog.getByRole('button', { name: 'Cancel batch' });
		await confirm.click();
		// It keeps its name while it works, and can be pressed no second time.
		await expect(confirm).toBeDisabled();
		await expect(dialog.getByRole('button', { name: 'Keep batch' })).toBeDisabled();
		release();
		await expect(dialog).toHaveCount(0);
		await expect(batch).toContainText('Canceled');
	});

	test('the review link of one run never shows on the next job', async ({ page }) => {
		const answer = await holdNext(page, '**/api/runs?movie_id=*');
		await page.goto('/activity?job=30');
		await expect(detail(page)).toContainText('Job 30');
		await link(page, 31).click();
		await expect(detail(page)).toContainText('Job 31');
		await answer();
		await expect(page.getByTestId('job-error')).toBeVisible();
		expect(await page.getByTestId('open-review').count()).toBe(0);
		// The run itself still has it.
		await link(page, 30).click();
		await expect(page.getByTestId('open-review')).toHaveText('View in Review');
	});

	test('an answer that comes after the page is left says nothing on the next one', async ({
		page
	}) => {
		const release = await holdPosts(page, '**/api/jobs/31/dismiss');
		await page.goto('/activity');
		await row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }).click();
		await page.getByRole('navigation').getByRole('link', { name: 'Library' }).click();
		await expect(page.getByTestId('library-grid')).toBeVisible();
		const reply = page.waitForResponse('**/api/jobs/31/dismiss');
		release();
		expect((await reply).ok()).toBe(true);
		await page.waitForTimeout(500);
		expect(await page.locator('.toast').count()).toBe(0);
	});

	test('"Load more" waits for its own answer, whatever is read meanwhile', async ({ page }) => {
		await resetBackend({ batch: 'done' });
		let asked = 0;
		let release = () => {};
		const held = new Promise<void>((resolve) => (release = resolve));
		await page.route(/\/api\/jobs\?.*parent_id/, async (route) => {
			if (!/[?&]page=2(&|$)/.test(route.request().url())) return route.fallback();
			asked += 1;
			await held;
			await route.fallback();
		});
		await page.goto('/activity');
		await page.getByTestId('batch-toggle').click();
		const more = page.getByRole('button', { name: /^Load more/ });
		await more.click();
		await expect(more).toBeDisabled();
		// Another job's change reads the open batch's rows again.
		const again = page.waitForResponse(/\/api\/jobs\?.*parent_id/);
		await row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }).click();
		await again;
		await expect(link(page, 31)).toBeFocused();
		await expect(more).toBeDisabled();
		release();
		await expect(page.getByTestId('child-row')).toHaveCount(60);
		await expect(more).toHaveCount(0);
		expect(asked).toBe(1);
	});

	test('a run is not retried once the page is left, whatever the profile check says', async ({
		page
	}) => {
		await resetBackend({ batch: 'done' });
		await page.goto('/activity');
		await page.getByTestId('batch-toggle').click();
		await page.getByTestId('child-row').first().locator('.id a').click();
		let sent = 0;
		page.on('request', (request) => {
			if (/\/retry$/.test(request.url())) sent += 1;
		});
		// The menu reads the same address for its count: only the check's own read is held.
		const ready = await holdNext(page, '**/api/taste');
		await detail(page).getByRole('button', { name: 'Retry' }).click();
		await expect(detail(page).getByRole('button', { name: 'Retry' })).toBeDisabled();
		await page.getByRole('navigation').getByRole('link', { name: 'Library' }).click();
		await expect(page.getByTestId('library-grid')).toBeVisible();
		await ready();
		await page.waitForTimeout(500);
		expect(sent).toBe(0);
	});

	test('a search typed just before leaving does not pull the page back', async ({ page }) => {
		await page.goto('/activity');
		await page.getByTestId('job-search').fill('heat');
		await page.getByRole('navigation').getByRole('link', { name: 'Taste' }).click();
		await expect(page).toHaveURL('/taste');
		// Longer than the search waits for the next letter.
		await page.waitForTimeout(600);
		await expect(page).toHaveURL('/taste');
	});
});

test.describe('by keyboard, and on a phone', () => {
	test('the focus stays with the job whose button is gone', async ({ page }) => {
		await page.goto('/activity');
		await row(page, 31).getByRole('button', { name: 'Dismiss: Job 31' }).focus();
		await page.keyboard.press('Enter');
		await expect(page.getByText('Job 31: Dismissed')).toBeVisible();
		await expect(link(page, 31)).toBeFocused();
	});

	test('closing a job gives the focus back to its row', async ({ page }) => {
		await page.goto('/activity');
		await link(page, 31).focus();
		await page.keyboard.press('Enter');
		await detail(page).getByRole('button', { name: 'Close' }).focus();
		await page.keyboard.press('Enter');
		await expect(detail(page)).toHaveCount(0);
		await expect(link(page, 31)).toBeFocused();
	});

	test('a held key opens and closes a batch once', async ({ page }) => {
		await resetBackend({ batch: 'done' });
		await page.goto('/activity');
		const toggle = page.getByTestId('batch-toggle');
		await toggle.focus();
		// The second and third are the key's own repeats.
		for (let n = 0; n < 3; n += 1) await page.keyboard.down('Enter');
		await page.keyboard.up('Enter');
		await expect(toggle).toHaveAttribute('aria-expanded', 'true');
		await page.keyboard.down('Enter');
		await page.keyboard.down('Enter');
		await page.keyboard.up('Enter');
		await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	});

	test('on a phone an opened job is brought into sight, and its row again after', async ({
		page
	}) => {
		await resetBackend({ batch: 'done' });
		await page.setViewportSize({ width: 390, height: 700 });
		await page.goto('/activity');
		await page.getByTestId('batch-toggle').click();
		const kid = page.getByTestId('child-row').nth(30).locator('.id a');
		await kid.click();
		await expect(detail(page).getByRole('button', { name: 'Close' })).toBeInViewport();
		expect((await detail(page).boundingBox())!.y).toBeLessThan(200);
		await detail(page).getByRole('button', { name: 'Close' }).click();
		await expect(kid).toBeInViewport();
		await expect(kid).toBeFocused();
	});

	for (const width of [390, 1000])
		test(`with a job already open, the next one is brought into sight too, at ${width} px`, async ({
			page
		}) => {
			await resetBackend({ batch: 'done' });
			await page.setViewportSize({ width, height: 700 });
			await page.goto('/activity?job=30');
			await expect(detail(page)).toContainText('Job 30');
			await page.getByTestId('batch-toggle').click();
			const kid = page.getByTestId('child-row').nth(30).locator('.id a');
			const number = await kid.textContent();
			await kid.click();
			await expect(detail(page)).toContainText(`Job ${number}`);
			await expect(detail(page).getByRole('button', { name: 'Close' })).toBeInViewport();
			await expect(page.getByRole('region', { name: `Job ${number}` })).toBeFocused();
		});

	test('a job opened in a new tab moves nothing here, then or later', async ({ page, context }) => {
		await resetBackend({ batch: 'done' });
		await page.setViewportSize({ width: 390, height: 700 });
		await page.goto('/activity?job=31');
		await expect(detail(page)).toContainText('Job 31');
		await link(page, 30).click();
		await expect(detail(page)).toContainText('Job 30');
		const tab = context.waitForEvent('page');
		await link(page, 31).click({ modifiers: ['Control'] });
		await (await tab).close();
		await expect(detail(page)).toContainText('Job 30');
		// Job 31 comes back by the browser's own button, which moves no focus.
		await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
		await page.goBack();
		await expect(detail(page)).toContainText('Job 31');
		await expect(page.getByTestId('job-error')).toBeVisible();
		await expect(page.getByRole('region', { name: 'Job 31' })).not.toBeFocused();
	});

	test('opening a job on a desktop leaves the list where it was', async ({ page }) => {
		await resetBackend({ batch: 'done' });
		await page.setViewportSize({ width: 1440, height: 800 });
		await page.goto('/activity');
		await page.getByTestId('batch-toggle').click();
		await expect(page.getByTestId('child-row')).toHaveCount(50);
		const kid = page.getByTestId('child-row').nth(30).locator('.id a');
		await kid.scrollIntoViewIfNeeded();
		const at = async () => (await kid.boundingBox())!.y;
		const before = await at();
		await kid.click();
		const close = detail(page).getByRole('button', { name: 'Close' });
		await expect(close).toBeInViewport();
		expect(Math.abs((await at()) - before)).toBeLessThan(3);
		await close.click();
		await expect(detail(page)).toHaveCount(0);
		await expect.poll(async () => Math.abs((await at()) - before)).toBeLessThan(3);
	});
});
