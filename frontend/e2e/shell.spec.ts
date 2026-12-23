import { answers, fits, passes } from './checks';
import { expect, test } from './fixtures';
import { failNext, receivedBodies, resetBackend, signIn } from './helpers';

// The frame around every page: the menu, the top bar with the worker's state, and what one held
// key does there.

const PAGES = [
	['/', 'Library'],
	['/review', 'Review'],
	['/taste', 'Taste'],
	['/activity', 'Activity'],
	['/settings', 'Settings']
] as const;

for (const width of [390, 1440])
	test(`the menu names every page and marks the open one at ${width} px`, async ({ page }) => {
		await page.setViewportSize({ width, height: 844 });
		await resetBackend({ issues: 'all', connections: 'unreachable' });
		await signIn(page);
		const menu = page.getByRole('navigation', { name: 'Main' });
		for (const [path, name] of PAGES) {
			await page.goto(path);
			const current = menu.locator('[aria-current="page"]');
			await expect(current).toHaveCount(1);
			await expect(current).toHaveAccessibleName(new RegExp(`^${name}`));
			await expect(menu.getByRole('listitem')).toHaveCount(PAGES.length);
			for (const [, other] of PAGES)
				await expect(menu.getByRole('link', { name: new RegExp(`^${other}`) })).toBeInViewport({
					ratio: 1
				});
			// Nothing in the frame lies over anything else.
			const over = await page.evaluate(() => {
				const parts = [
					...document.querySelectorAll(
						'nav[aria-label="Main"] a, header a, header button, header h2'
					)
				].filter((el) => el.checkVisibility());
				const boxes = parts.map((el) => el.getBoundingClientRect());
				return boxes.flatMap((a, i) =>
					boxes
						.slice(i + 1)
						.filter(
							(b) =>
								a.left < b.right - 1 &&
								b.left < a.right - 1 &&
								a.top < b.bottom - 1 &&
								b.top < a.bottom - 1
						)
				).length;
			});
			expect(over).toBe(0);
		}
		await expect(menu.getByRole('link', { name: /^Review/ })).toHaveAccessibleName(
			/Awaiting review: \d+/
		);
	});

for (const theme of ['dark', 'light'])
	test(`the frame passes on a phone in ${theme}, the worker's state read aloud`, async ({
		page
	}) => {
		await page.setViewportSize({ width: 390, height: 844 });
		await resetBackend({ batch: 'running', hold: true });
		await signIn(page);
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
		const badge = page.getByTestId('worker-badge');
		await expect(badge).toHaveAccessibleName(/^Worker: Running/);
		const box = (await badge.boundingBox())!;
		expect([Math.round(box.width), Math.round(box.height)]).toEqual([32, 32]);
		await fits(page, page.locator('header'));
		await passes(page, theme);
	});

test('the worker is one colour at the top and in its panel', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	for (const [options, word, token] of [
		[{ batch: 'running', hold: true }, 'Running', '--info'],
		[{ issues: 'none' }, 'Standby', '--good'],
		[{}, 'Attention', '--warn'],
		[{ worker: 'offline' }, 'Offline', '--bad']
	] as const) {
		await resetBackend(options);
		await page.goto('/activity');
		await expect(page.getByTestId('worker-state')).toHaveText(word);
		const colours = await page.evaluate((name) => {
			const probe = document.body.appendChild(document.createElement('i'));
			probe.style.background = `var(${name})`;
			const wanted = getComputedStyle(probe).backgroundColor;
			probe.remove();
			const of = (selector: string) =>
				getComputedStyle(document.querySelector(selector)!).backgroundColor;
			return {
				wanted,
				top: of('[data-testid="worker-badge-dot"]'),
				panel: of('[data-testid="worker-state"] .dot')
			};
		}, token);
		expect(colours).toEqual({
			wanted: colours.wanted,
			top: colours.wanted,
			panel: colours.wanted
		});
	}
});

test('a held key switches the theme once', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	const toggle = page.getByTestId('theme-toggle');
	await expect(toggle).toHaveAccessibleName('Switch to light theme');
	await toggle.focus();
	for (let n = 0; n < 4; n += 1) {
		await page.keyboard.down('Enter');
		await page.waitForTimeout(120);
	}
	await page.keyboard.up('Enter');
	await expect(toggle).toHaveAccessibleName('Switch to dark theme');
	expect(await receivedBodies('/api/settings')).toEqual([{ theme: 'light' }]);
});

test('a refused request is said once, beside its button', async ({ page }) => {
	const why = 'Not queued: The fake failed this request on purpose';
	await resetBackend();
	await signIn(page);
	const places = [
		['/', 'sync-now', '/api/sync', 'sync-note'],
		['/settings?tab=connections', 'radarr-sync', '/api/sync', 'radarr-sync-note'],
		[
			'/settings?tab=automation',
			'schedule-poster_recovery-run',
			'/api/schedules/poster_recovery/run',
			'schedule-poster_recovery-note'
		],
		['/settings?tab=backups', 'back-up-now', '/api/schedules/db_backup/run', 'back-up-note']
	] as const;
	for (const [path, button, request, note] of places) {
		await page.goto(path);
		await failNext(request, 409);
		await page.getByTestId(button).click();
		await expect(page.getByTestId(note)).toHaveText(why);
		expect(await page.getByText(why).count(), path).toBe(1);
		// The next press clears it.
		await page.getByTestId(button).click();
		await expect(page.getByTestId(note).filter({ hasText: 'Not queued' })).toHaveCount(0);
	}
});

test('a sync that stepped aside says why on the Library too', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await answers(page, /\/api\/jobs\/\d+$/, (job) => {
		if (job.state === 'succeeded')
			job.result = { skipped: true, reason: 'another library sync is already running' };
	});
	await page.getByTestId('sync-now').click();
	await expect(page.getByTestId('sync-note')).toContainText(
		'Sync: Succeeded · Skipped: Another library sync is already running · Job ',
		{ timeout: 10_000 }
	);
});
