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
						'nav[aria-label="Main"] a, header .title, header a, header button'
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

test('a page inside a section marks that section in the menu', async ({ page }) => {
	await resetBackend({ evaluations: 'finished' });
	await signIn(page);
	for (const [path, name] of [
		['/movies/1', 'Library'],
		['/review/12', 'Review'],
		['/taste/map', 'Taste'],
		['/taste/evaluations/2', 'Taste']
	] as const) {
		await page.goto(path);
		const current = page.getByRole('navigation', { name: 'Main' }).locator('[aria-current]');
		await expect(current).toHaveCount(1);
		await expect(current).toHaveAttribute('aria-current', 'page');
		await expect(current).toHaveAccessibleName(new RegExp(`^${name}`));
	}
});

test('the top bar has room for the state and the issues at every width', async ({ page }) => {
	await resetBackend({
		batch: 'running',
		hold: true,
		issues: 'all',
		connections: 'unreachable'
	});
	await signIn(page);
	await page.goto('/activity');
	const badge = page.getByTestId('worker-badge');
	await expect(badge).toContainText('Issues: ');
	for (const width of [721, 768, 850, 1000, 1001, 1440]) {
		await page.setViewportSize({ width, height: 844 });
		// The words themselves are measured: a box can be narrower than what is written in it.
		const seen = await page.evaluate(() => {
			const words = (el: Element) => {
				const range = document.createRange();
				range.selectNodeContents(el);
				return range.getBoundingClientRect();
			};
			const link = document.querySelector('[data-testid="worker-badge"]')!;
			const title = document.querySelector('header .title')!;
			const theme = document.querySelector('[data-testid="theme-toggle"]')!;
			const parts = [...link.querySelectorAll('[aria-hidden="true"]')].filter(
				(el) => el.checkVisibility() && el.textContent!.trim()
			);
			return {
				text: parts.map((el) => el.textContent!.trim()).join(' '),
				inside: parts.every(
					(el) =>
						words(el).right <= link.getBoundingClientRect().right &&
						words(el).left >= link.getBoundingClientRect().left
				),
				free: link.getBoundingClientRect().right <= theme.getBoundingClientRect().left,
				titleWhole: words(title).width <= title.getBoundingClientRect().width + 0.5,
				titleFree: words(title).right <= link.getBoundingClientRect().left
			};
		});
		const counts = width > 1000 ? '· Queued: 48 ' : '';
		expect(seen, `${width} px`).toEqual({
			text: expect.stringMatching(new RegExp(`^Worker: Running ${counts}· Issues: \\d+$`)),
			inside: true,
			free: true,
			titleWhole: true,
			titleFree: true
		});
		// Read aloud and in its tooltip, the line is whole at every width.
		const line = /^Worker: Running · Queued: 48 · Issues: \d+$/;
		await expect(badge).toHaveAttribute('title', line);
		await expect(badge).toHaveAccessibleName(line);
	}
	// Under the pointer it has the edge of every pressed thing.
	await badge.hover();
	const [edge, faint] = await badge.evaluate((el) => {
		const probe = document.body.appendChild(document.createElement('i'));
		probe.style.color = 'var(--faint)';
		const wanted = getComputedStyle(probe).color;
		probe.remove();
		return [getComputedStyle(el).borderTopColor, wanted];
	});
	expect(edge).toBe(faint);
});

test('the worker pill counts the queue only while something waits', async ({ page }) => {
	await resetBackend({ issues: 'none' });
	await signIn(page);
	await page.setViewportSize({ width: 1440, height: 900 });
	const badge = page.getByTestId('worker-badge');
	const words = () =>
		badge.evaluate((el) =>
			[...el.querySelectorAll('[aria-hidden="true"]')]
				.map((part) => part.textContent!.trim())
				.filter(Boolean)
				.join(' ')
		);
	// What the worker answers: how many jobs run and how many wait.
	let counts = { state: 'standby', running_jobs: 0, queued: 0 };
	await answers(page, '**/api/worker', (body) => Object.assign(body, counts));
	for (const [now, line] of [
		[{ state: 'standby', running_jobs: 0, queued: 0 }, 'Worker: Standby'],
		[{ state: 'running', running_jobs: 1, queued: 0 }, 'Worker: Running'],
		[{ state: 'running', running_jobs: 1, queued: 5 }, 'Worker: Running · Queued: 5'],
		[{ state: 'offline', running_jobs: 0, queued: 5 }, 'Worker: Offline · Queued: 5']
	] as const) {
		counts = { ...now };
		await page.goto('/');
		await expect(badge).toHaveAttribute('title', line);
		await expect(badge).toHaveAccessibleName(line);
		expect(await words()).toBe(line);
	}
});

test('a short run gives its time to a tenth of a second, on both pages that name it', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await answers(page, /\/api\/runs\/\d+$/, (run) => {
		run.finished_at = new Date(new Date(run.started_at).getTime() + 2400).toISOString();
	});
	await page.goto('/review/12');
	await expect(page.getByText('Run time: 2.4 s')).toBeVisible();
	await page.goto('/movies/1');
	await expect(page.getByText('Run time: 2.4 s')).toBeVisible();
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
			job.result = { skipped: true, reason: 'Another library sync is running' };
	});
	await page.getByTestId('sync-now').click();
	await expect(page.getByTestId('sync-note')).toContainText(
		'Sync: Succeeded · Skipped: Another library sync is running · Job ',
		{ timeout: 10_000 }
	);
});
