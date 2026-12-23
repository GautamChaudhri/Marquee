import { expect, test } from './fixtures';
import { APP_URL } from '../playwright.config';
import { releaseJobs, resetBackend, signIn } from './helpers';

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

test('the worker’s four states and Unreachable, each a word in its colour', async ({ page }) => {
	const state = page.getByTestId('worker-state');
	const pill = (tone: string) => page.locator(`[data-testid="worker-state"].${tone}`);

	await resetBackend({ issues: 'none' });
	await page.goto('/activity');
	await expect(state).toHaveText('Standby');
	await expect(pill('good')).toHaveCount(1);
	await expect(page.getByTestId('worker-gpu')).toHaveText('GPU models: Not loaded');
	await expect(page.getByTestId('issue')).toHaveCount(0);

	await resetBackend();
	await page.reload();
	await expect(state).toHaveText('Attention');
	await expect(pill('warn')).toHaveCount(1);
	await expect(page.getByTestId('issue')).toHaveCount(1);
	await expect(page.getByTestId('issue')).toContainText(
		'Library sync: Failed · Job 31 · Attempt: 1 of 3'
	);

	await resetBackend({ batch: 'running', hold: true, gpu: 'loaded' });
	await page.reload();
	await expect(state).toHaveText('Running');
	await expect(pill('info')).toHaveCount(1);
	await expect(page.getByTestId('worker-counts')).toHaveText('Running: 1 · Queued: 48');
	// An issue does not hide that something runs: it stays blue, the count beside it.
	await expect(page.getByTestId('worker-issues')).toHaveText('Issues: 1');
	await expect(page.getByTestId('worker-gpu')).toHaveText('GPU models: Loaded');
	const active = page.getByTestId('active-job');
	await expect(active).toContainText('Run · Film 13 (1963) · Reading text');
	await expect(active).toContainText('Batch: Rerun all · 13 of 60');
	await expect(active).toContainText(/Elapsed: \d+ min( \d+ s)? · Remaining: ~\d+ min/);

	await resetBackend({ worker: 'offline' });
	await page.reload();
	await expect(state).toHaveText('Offline');
	await expect(pill('bad')).toHaveCount(1);
	// The pill says it; beside it only what waits.
	await expect(page.getByTestId('worker-offline')).toHaveText('Queued: 1');
	await expect(page.getByTestId('worker-panel')).not.toContainText('No worker');
	await expect(page.getByTestId('worker-gpu')).toHaveCount(0);

	await resetBackend({ worker: 'down' });
	await page.reload();
	await expect(state).toHaveText('Unreachable');
	await expect(pill('bad')).toHaveCount(1);
});

test('the badge on another page says the state, the jobs, and the issues', async ({ page }) => {
	await resetBackend({ batch: 'running', hold: true });
	await page.goto('/');
	const badge = page.getByTestId('worker-badge');
	await expect(badge).toHaveAttribute(
		'title',
		'Worker: Running · Running: 1 · Queued: 48 · Issues: 1'
	);
	await expect(badge).toContainText('Worker: Running');
	await expect(badge).toContainText('Issues: 1');
	await resetBackend({ worker: 'offline' });
	await page.reload();
	// Offline is red whatever is open; the issues are still counted.
	await expect(badge).toHaveAttribute(
		'title',
		'Worker: Offline · Running: 0 · Queued: 1 · Issues: 1'
	);
	await expect(badge.getByTestId('worker-badge-dot')).toHaveClass(/bad/);
});

test('issues offer their buttons; Dismiss and Retry clear a failed job', async ({ page }) => {
	await resetBackend({ issues: 'all', connections: 'unreachable' });
	await page.goto('/activity');
	const issues = page.getByTestId('issue');
	await expect(issues).toHaveCount(4);
	await expect(issues.nth(0)).toContainText('Radarr: Unreachable');
	await expect(issues.nth(0).getByRole('link', { name: 'Connections settings' })).toHaveAttribute(
		'href',
		'/settings?tab=connections'
	);
	await expect(issues.nth(1)).toContainText('Health check: Failed · Checks: 2');
	await expect(issues.nth(1).getByRole('link', { name: 'System settings' })).toHaveAttribute(
		'href',
		'/settings?tab=system'
	);
	await expect(issues.nth(2)).toContainText(/Database backup: Overdue · Newest: \w+ \d+/);
	await expect(issues.nth(2).getByRole('link', { name: 'Backups settings' })).toHaveAttribute(
		'href',
		'/settings?tab=backups'
	);

	const failed = issues.filter({ hasText: 'Library sync: Failed' });
	await failed.getByRole('button', { name: 'Dismiss' }).click();
	await expect(issues).toHaveCount(3);
	// The row no longer offers it, and the detail says when.
	const row = page.getByTestId('job-row').and(page.locator('[data-job="31"]'));
	await expect(row.getByRole('button', { name: 'Dismiss' })).toHaveCount(0);
	await row.getByRole('link', { name: 'Job 31' }).click();
	await expect(page.getByTestId('job-dismissed')).toBeVisible();

	// Retry clears the dismissal; the job then runs and succeeds.
	await page.getByTestId('job-detail').getByRole('button', { name: 'Retry' }).click();
	await expect(page.getByTestId('job-dismissed')).toHaveCount(0);
	await expect(page.getByTestId('job-detail')).toContainText(/succeeded/i, { timeout: 10_000 });
});

test('Retry from an issue queues the job again', async ({ page }) => {
	await page.goto('/activity');
	const issue = page.getByTestId('issue').filter({ hasText: 'Library sync: Failed' });
	await issue.getByRole('button', { name: 'Retry' }).click();
	await expect(page.getByText('Job 31: Queued')).toBeVisible();
	await expect(page.getByTestId('worker-state')).toHaveText(/Running|Standby/, { timeout: 10_000 });
	await expect(page.getByTestId('issue')).toHaveCount(0, { timeout: 10_000 });
});

test('the list: days, columns, results, and a movie’s poster and link', async ({ page }) => {
	await page.goto('/activity');
	await expect(page.getByTestId('jobs').locator('thead th')).toHaveText([
		'Expand',
		'Job',
		'Description',
		'State',
		'Result',
		'Started',
		'Run time'
	]);
	await expect(page.getByTestId('day').locator('tr.day')).toHaveText(['Today']);
	const rows = page.getByTestId('job-row');
	await expect(rows).toHaveCount(3);
	await expect(rows.nth(0)).toContainText('Queued');
	await expect(rows.nth(0).getByRole('link', { name: 'Arrival (2016)' })).toHaveAttribute(
		'href',
		'/movies/3'
	);
	await expect(rows.nth(1)).toContainText('Radarr answered HTTP 503 · Attempt: 1 of 3');
	await expect(rows.nth(1).getByRole('button', { name: 'Dismiss' })).toBeVisible();
	await expect(rows.nth(2)).toContainText('Ranked: 3 of 12');
	// Moon has no poster: a placeholder stands in.
	await expect(page.getByTestId('activity-tiles')).toContainText(/Typical run time\s*18 s/);
	await expect(page.getByTestId('up-next')).toHaveAttribute('href', '/settings?tab=automation');
	await expect(page.getByTestId('up-next-library_sync')).toContainText('Library sync');
});

test('the chips and the search filter the list, and the address keeps them', async ({ page }) => {
	await resetBackend({ batch: 'done', maintenance: true });
	await page.goto('/activity');
	const rows = page.getByTestId('job-row');
	await expect(rows).toHaveCount(6);
	await expect(page.getByTestId('chip-all')).toHaveAttribute('aria-pressed', 'true');

	await page.getByTestId('chip-failed').click();
	await expect(page).toHaveURL(/state=failed/);
	await expect(rows).toHaveCount(2);
	await page.getByTestId('chip-active').click();
	await expect(rows).toHaveCount(1);
	await page.getByTestId('chip-all').click();

	await page.getByTestId('chip-maintenance').click();
	await expect(page).toHaveURL(/type=maintenance/);
	await expect(rows).toHaveCount(3);
	await page.getByTestId('chip-runs').click();
	await expect(rows).toHaveCount(3);
	await expect(page.getByTestId('chip-runs')).toHaveAttribute('aria-pressed', 'true');
	await page.getByTestId('chip-runs').click();
	await expect(rows).toHaveCount(6);

	// A search lists every match flat, a batch's children included, each naming its batch.
	await page.getByTestId('job-search').fill('film 05');
	await expect(page).toHaveURL(/q=film\+05/);
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('Film 05 (1955)');
	await expect(rows.first().getByTestId('in-batch')).toHaveText(/^Batch: Rerun all · Job \d+$/);

	// The address opens the same view.
	await page.reload();
	await expect(page.getByTestId('job-search')).toHaveValue('film 05');
	await expect(rows).toHaveCount(1);
	// An older link still filters by one kind.
	await page.goto('/activity?kind=db_backup');
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText('Database backup');
});

test('a batch opens its movies oldest first, loads more in order, and stays current', async ({
	page
}) => {
	await resetBackend({ batch: 'running' });
	await page.goto('/activity');
	const batch = page.getByTestId('job-row').filter({ hasText: 'Rerun all · Movies: 60' });
	await expect(batch).toContainText(/Succeeded: \d+ · Running: \d+ · Queued: \d+/);
	await expect(batch.getByTestId('batch-bar')).toHaveAttribute('aria-label', /Succeeded: \d+/);
	const toggle = batch.getByTestId('batch-toggle');
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	const kids = page.getByTestId('child-row');
	await expect(kids).toHaveCount(50);
	// Oldest first: the movies in the order they run, finished ones first.
	await expect(kids.first()).toContainText('Heat (1995)');
	await expect(kids.first()).toContainText(/succeeded/i);
	await expect(kids.nth(49)).toContainText('Film 50 (2000)');
	await page.getByRole('button', { name: 'Load more · Shown: 50 of 60' }).click();
	await expect(kids).toHaveCount(60);
	const ids = async () =>
		await kids.evaluateAll((rows) => rows.map((row) => Number(row.getAttribute('data-job'))));
	const loaded = await ids();
	// Load more continues the order: every id once, each after the one before.
	expect(new Set(loaded).size).toBe(60);
	expect(loaded).toEqual([...loaded].sort((a, b) => a - b));
	await expect(kids.nth(50)).toContainText('Film 51 (2001)');

	// The running child moves on; its row and the batch's counts follow, in place.
	const film13 = kids.filter({ hasText: 'Film 13 (1963)' });
	await expect(film13).toContainText(/succeeded/i, { timeout: 10_000 });
	await expect(batch).toContainText(/Succeeded: 1[3-9]/, { timeout: 10_000 });
	expect(await ids()).toEqual(loaded);
	// The list's refresh reads every loaded page again: still sixty rows, in the same order.
	await page.waitForTimeout(16_000);
	await expect(kids).toHaveCount(60);
	expect(await ids()).toEqual(loaded);
	// It stays open across a refresh of the list.
	await page.getByTestId('chip-active').click();
	await page.getByTestId('chip-all').click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	await expect(kids.first()).toBeVisible();
	await toggle.click();
	await expect(kids).toHaveCount(0);
});

test('the top-level list and the search stay newest first', async ({ page }) => {
	await resetBackend({ batch: 'done' });
	await page.goto('/activity');
	const rows = page.getByTestId('job-row');
	const top = await rows.evaluateAll((all) =>
		all.map((row) => Number(row.getAttribute('data-job')))
	);
	expect(top).toEqual([...top].sort((a, b) => b - a));
	await page.getByTestId('job-search').fill('film');
	await expect(rows.first()).toContainText('Film 60 (2010)');
});

test('a run’s detail shows its stages and links; a batch’s, its buttons', async ({ page }) => {
	await resetBackend({ batch: 'done' });
	await page.goto('/activity?job=30');
	const detail = page.getByTestId('job-detail');
	await expect(detail.getByTestId('job-headline')).toHaveText('Ranked: 3 of 12');
	await expect(detail).toContainText('Wait time');
	await expect(detail).toContainText('Run time');
	const stages = detail.getByTestId('stage-bar');
	await expect(stages.locator('.stage-name')).toHaveText([
		'Download',
		'Duplicates',
		'Resolution',
		'Style',
		'Reading text',
		'Detail',
		'Ranking',
		'Output'
	]);
	await expect(stages).toContainText('Posters: 9 → 3');
	await expect(detail.getByTestId('open-review')).toHaveAttribute('href', '/review/11');

	const batch = page.getByTestId('job-row').filter({ hasText: 'Rerun all' });
	await batch.getByRole('link', { name: /^Job \d+$/ }).click();
	await expect(detail.getByTestId('detail-batch')).toContainText('Succeeded: 59 of 60 · Failed: 1');
	await detail.getByRole('button', { name: 'Retry failed' }).click();
	await expect(page.getByText('Retried: 1 of 1')).toBeVisible();
});

test('a running batch is cancelled after a confirmation that counts what stops', async ({
	page
}) => {
	await resetBackend({ batch: 'running', hold: true });
	await page.goto('/activity');
	const batch = page.getByTestId('job-row').filter({ hasText: 'Rerun all' });
	await batch.getByRole('link', { name: /^Job \d+$/ }).click();
	const detail = page.getByTestId('job-detail');
	await detail.getByRole('button', { name: 'Cancel batch' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Jobs to cancel: 48');
	await dialog.getByRole('button', { name: 'Cancel batch' }).click();
	await expect(detail).toContainText('Canceled');
	await releaseJobs();
});

test('a blind evaluation’s batch is named and opens its results', async ({ page }) => {
	await resetBackend({ evaluations: 'running' });
	await page.goto('/activity');
	const batch = page.getByTestId('job-row').filter({ hasText: 'Blind evaluation 3' });
	await expect(batch).toBeVisible();
	await batch.getByRole('link', { name: /^Job \d+$/ }).click();
	await expect(page.getByTestId('open-results')).toHaveAttribute('href', '/taste/evaluations/3');
});

test('Activity updates by itself as a job moves on', async ({ page }) => {
	await page.goto('/activity');
	await expect(page.getByTestId('job-row')).toHaveCount(3);
	const queued = await page.request.post('/api/sync', { headers: { origin: APP_URL } });
	expect(queued.status()).toBe(202);
	const id = (await queued.json()).id as number;
	const row = page.getByTestId('job-row').and(page.locator(`[data-job="${id}"]`));
	await expect(row).toBeVisible({ timeout: 10_000 });
	await expect(row).toContainText(/succeeded/i, { timeout: 10_000 });
});

test('a queued job is cancelled from its detail', async ({ page }) => {
	await page.goto('/activity');
	await page
		.getByTestId('job-row')
		.filter({ hasText: 'Arrival' })
		.getByRole('link', { name: /^Job \d+$/ })
		.click();
	const detail = page.getByTestId('job-detail');
	await expect(detail.getByTestId('job-events')).toContainText('Queued');
	await expect(detail.getByTestId('job-movie')).toHaveAttribute('href', '/movies/3');
	await detail.getByRole('button', { name: 'Cancel' }).click();
	await expect(detail).toContainText('Canceled');
	await expect(detail.getByRole('button', { name: 'Cancel' })).toHaveCount(0);
});

test('at 390 px the page wraps and nothing scrolls sideways', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 900 });
	await resetBackend({ batch: 'running', hold: true, issues: 'all' });
	await page.goto('/activity');
	await expect(page.getByTestId('worker-state')).toHaveText('Running');
	await page.getByTestId('batch-toggle').click();
	await expect(page.getByTestId('child-row').first()).toBeVisible();
	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth
	);
	expect(overflow).toBeLessThanOrEqual(0);
	// A row keeps its state and its action on its first line, at the top right.
	const failed = page.getByTestId('job-row').filter({ hasText: 'Radarr answered HTTP 503' });
	const [state, action, words] = await Promise.all(
		[
			failed.locator('.badge'),
			failed.getByRole('button', { name: 'Dismiss: Job 31' }),
			failed.locator('.result')
		].map(async (part) => (await part.boundingBox())!)
	);
	expect(Math.abs(state.y + state.height / 2 - action.y - action.height / 2)).toBeLessThan(2);
	expect(words.y).toBeGreaterThan(action.y + action.height - 1);
});

test('the badge, the panel, the strip, and the rows always tell the same moment', async ({
	page
}) => {
	await resetBackend({ batch: 'running' });
	await page.goto('/activity');
	await page.getByTestId('batch-toggle').click();
	await expect(page.getByTestId('child-row')).toHaveCount(50);
	await page.getByRole('button', { name: /Load more/ }).click();
	await expect(page.getByTestId('child-row')).toHaveCount(60);
	// Sample the page at once, again and again, while the batch's movies move on.
	const samples: { panel: string; badge: string; mismatched: string[] }[] = [];
	for (let n = 0; n < 60; n += 1) {
		samples.push(
			await page.evaluate(() => {
				const panel =
					document.querySelector('[data-testid="worker-state"]')?.textContent?.trim() ?? '';
				const title =
					document.querySelector('[data-testid="worker-badge"]')?.getAttribute('title') ?? '';
				const mismatched: string[] = [];
				for (const link of document.querySelectorAll('[data-testid="active-job"] a')) {
					const id = new URL((link as HTMLAnchorElement).href).searchParams.get('job');
					const row = document.querySelector(`[data-testid="child-row"][data-job="${id}"]`);
					const state = row?.querySelector('.badge')?.textContent?.trim();
					if (row && state !== 'Running') mismatched.push(`${id}: ${state}`);
				}
				return { panel, badge: title.replace(/^Worker: (\w+).*$/, '$1'), mismatched };
			})
		);
		await page.waitForTimeout(100);
	}
	for (const sample of samples.filter((s) => s.panel)) {
		expect(sample.badge).toBe(sample.panel);
		expect(sample.mismatched).toEqual([]);
	}
	// The batch did move on while it was watched.
	await expect(page.getByTestId('worker-state')).toHaveText('Attention', { timeout: 10_000 });
	await expect(page.getByTestId('worker-badge')).toHaveAttribute('title', /^Worker: Attention/);
});

test('a running batch’s parts add up to its movies', async ({ page }) => {
	await resetBackend({ batch: 'running', hold: true });
	await page.goto('/activity');
	const batch = page.getByTestId('job-row').filter({ hasText: 'Rerun all' });
	await expect(batch).toContainText('Succeeded: 12 · Running: 1 · Queued: 47');
	await batch.getByTestId('batch-toggle').click();
	await page
		.getByTestId('child-row')
		.filter({ hasText: 'Film 20 (1970)' })
		.getByRole('link', { name: /^Job \d+$/ })
		.click();
	await page.getByTestId('job-detail').getByRole('button', { name: 'Cancel' }).click();
	// The cancelled movie is counted once, as cancelled: 12 + 1 + 46 + 1 = 60.
	await expect(batch).toContainText('Succeeded: 12 · Running: 1 · Queued: 46 · Canceled: 1', {
		timeout: 10_000
	});
	await releaseJobs();
});

test('a finished batch’s panel and state follow a retried movie', async ({ page }) => {
	await resetBackend({ batch: 'done' });
	await page.goto('/activity');
	// The failed movie was allowed one attempt: its issue says nothing about attempts.
	const issue = page.getByTestId('issue').filter({ hasText: 'Heat (1995)' });
	await expect(issue.locator('.text')).toHaveText(/^Run · Heat \(1995\): Failed · Job \d+$/);
	const batch = page.getByTestId('job-row').filter({ hasText: 'Rerun all' });
	await batch.getByRole('link', { name: /^Job \d+$/ }).click();
	const detail = page.getByTestId('job-detail');
	await expect(detail.getByTestId('detail-batch')).toContainText('Succeeded: 59 of 60 · Failed: 1');
	await detail.getByRole('button', { name: 'Retry failed' }).click();
	// Once the movie succeeds, the finished batch is worked out again: every movie has
	// succeeded, so the batch reads Succeeded, in its row and in the open detail.
	await expect(detail.getByTestId('detail-batch')).toContainText('Succeeded: 60 of 60', {
		timeout: 10_000
	});
	await expect(detail.locator('.head .badge')).toHaveText('Succeeded');
	await expect(batch).toContainText('Succeeded: 60 of 60');
	await expect(batch.locator('.state .badge')).toHaveText('Succeeded');
});
