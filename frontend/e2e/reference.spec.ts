import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

async function developerMode(page: Page) {
	await page.goto('/settings?tab=general');
	await page.getByTestId('developer-switch').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Turn on' }).click();
	await expect(page.getByText('Developer mode: On', { exact: true })).toBeVisible();
}

const entry = (page: Page) =>
	page.getByRole('navigation').getByRole('link', { name: 'UI reference' });

test('The UI reference is there only while developer mode is on', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await expect(entry(page)).toHaveCount(0);
	await page.goto('/reference');
	await expect(page.getByText('UI reference: available in developer mode only.')).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toHaveCount(0);

	await developerMode(page);
	await entry(page).click();
	await expect(page).toHaveURL(/\/reference$/);
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
});

test('A switch that cannot be used looks it', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	for (const name of ['On, disabled', 'Off, disabled']) {
		const off = page.getByRole('switch', { name, exact: true });
		await expect(off).toBeDisabled();
		await expect(off).toHaveCSS('opacity', '0.55');
		await expect(off).toHaveCSS('cursor', 'not-allowed');
	}
});

test('A page that cannot ask for developer mode says so, and asks again', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.route('**/api/auth/state', (route) => route.fulfill({ status: 503, body: '{}' }));
	await page.goto('/reference');
	const alert = page.getByRole('alert').filter({ hasText: 'Failed to load:' });
	await expect(alert).toBeVisible();
	await expect(page.getByText('available in developer mode only')).toHaveCount(0);
	await page.unroute('**/api/auth/state');
	await alert.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
});

test('A focused control has the one ring, in the color of the theme', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	const button = page.getByRole('button', { name: 'Open popup' });
	const radio = page.getByRole('radio', { name: 'Dark', exact: true }).first();
	for (const [theme, ring] of [
		['dark', 'rgb(255, 194, 75)'],
		['light', 'rgb(156, 108, 8)']
	]) {
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
		await page.keyboard.press('Tab');
		await button.focus();
		await expect(button).toHaveCSS('outline', `${ring} solid 2px`);
		await expect(button).toHaveCSS('outline-offset', '2px');
		// A radio is not drawn itself: its option has the ring.
		await radio.focus();
		const option = radio.locator('..');
		await expect(option).toHaveCSS('outline', `${ring} solid 2px`);
		await expect(option).toHaveCSS('outline-offset', '2px');
	}
});

test('On a phone a row with nothing between its label and its switch keeps both in one line', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.setViewportSize({ width: 390, height: 900 });
	await page.goto('/reference');
	const row = page.locator('.row.compact.bare').filter({ hasText: 'Bypass' });
	await expect(row.getByRole('switch', { name: 'Bypass' })).toBeVisible();
	await expect(row.locator('.value')).toBeHidden();
	const box = (await row.boundingBox())!;
	const end = (await row.locator('.end').boundingBox())!;
	expect(Math.round(end.x + end.width)).toBe(Math.round(box.x + box.width));
	expect(box.height).toBeLessThan(60);
});

test('A row of the navigation is as tall with a count as without', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: 900 });
		const links = page.getByRole('navigation').getByRole('listitem').getByRole('link');
		await expect(links.filter({ hasText: 'Awaiting review: ' })).toHaveCount(1);
		const heights = await links.evaluateAll((all) =>
			all.map((link) => Math.round(link.getBoundingClientRect().height))
		);
		expect(new Set(heights).size, `${width} px: ${heights.join(', ')}`).toBe(1);
	}
});

test('Badges, cards, tables, and links are drawn as the standard says', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
	/** What the browser makes of a colour, to compare with a computed one. */
	const colour = (value: string) =>
		page.evaluate((given) => {
			const probe = document.body.appendChild(document.createElement('i'));
			probe.style.color = given;
			const computed = getComputedStyle(probe).color;
			probe.remove();
			return computed;
		}, value);

	// A colour token's badge has the tones' strengths, and keeps its fill when filled.
	const toned = page.locator('.badge.token:not(.filled)').filter({ hasText: 'Rejected' });
	await expect(toned).toHaveCSS(
		'background-color',
		await colour('color-mix(in srgb, var(--land-gated) 12%, var(--panel))')
	);
	await expect(toned).toHaveCSS(
		'border-top-color',
		await colour('color-mix(in srgb, var(--land-gated) 45%, transparent)')
	);
	await expect(page.locator('.badge.token.filled').filter({ hasText: 'gated' })).toHaveCSS(
		'background-color',
		await colour('var(--land-gated)')
	);

	const neutral = page.locator('.badge').filter({ hasText: 'neutral' }).first();
	await expect(neutral).toHaveCSS('border-top', `1px solid ${await colour('var(--line2)')}`);

	const card = page.getByRole('button', { name: /^Opens more/ });
	await card.hover();
	await expect(card).toHaveCSS('border-top-color', await colour('var(--faint)'));

	const table = page.getByRole('table', { name: 'Example', exact: true });
	await expect(table.getByRole('columnheader', { name: 'Job' })).toHaveCSS('font-size', '11.5px');
	const strong = await colour('var(--muted-strong)');
	await expect(table.getByText('Alien · Attempt: 1 of 3')).toHaveCSS('color', strong);
	await expect(table.getByText('Blind')).toHaveCSS('color', strong);

	const links = page.getByRole('link', { name: 'Open activity' });
	await expect(links.nth(0)).toHaveCSS('text-decoration-line', 'underline');
	await expect(links.nth(1)).toHaveCSS('text-decoration-line', 'none');
	await links.nth(1).hover();
	await expect(links.nth(1)).toHaveCSS('text-decoration-line', 'underline');
});

test('The navigation, the top bar, and a grouped choice are shown, and only to look at', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	const shell = page.getByTestId('ref-shell');
	await expect(shell.getByText('Review', { exact: true })).toBeVisible();
	await expect(shell.locator('nav').getByText('Awaiting review: 4')).toBeAttached();
	await expect(shell.getByTestId('nav-alert')).toBeVisible();
	await expect(shell.getByText('Sign out')).toBeVisible();
	// The page still has one navigation, and nothing in the example can be reached.
	await expect(page.getByRole('navigation')).toHaveCount(1);
	await expect(page.getByRole('button', { name: 'Sign out' })).toHaveCount(1);
	await expect(shell).toHaveAttribute('inert');

	// Scrolled under the page's own top bar, the example's stays behind it.
	const covered = await shell.evaluate((el) => {
		const bar = el.querySelector('header')!;
		window.scrollBy(0, bar.getBoundingClientRect().top - 10);
		// What cannot be pressed is not found at a point, so the example can be for a moment.
		(el as HTMLElement).inert = false;
		const box = bar.getBoundingClientRect();
		const top = document.elementFromPoint(box.left + box.width / 2, box.top + 15);
		(el as HTMLElement).inert = true;
		return top !== null && !el.contains(top);
	});
	expect(covered).toBe(true);

	const grouped = page.getByLabel('Choice, grouped');
	await expect(grouped.locator('optgroup')).toHaveAttribute('label', 'Movie');
	await grouped.selectOption('year');
	await expect(page.getByLabel('Choice', { exact: true })).toHaveValue('year');
});

async function violations(page: Page): Promise<string[]> {
	const result = await new AxeBuilder({ page }).analyze();
	return result.violations.map(
		(v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`
	);
}

/** Ids that more than one element has. */
const doubledIds = (page: Page) =>
	page.evaluate(() => {
		const ids = [...document.querySelectorAll('[id]')].map((el) => el.id);
		return ids.filter((id, at) => ids.indexOf(id) !== at);
	});

for (const theme of ['dark', 'light'] as const) {
	test(`Every shared component reads well in the ${theme} theme, also on a phone`, async ({
		page
	}) => {
		// Still: a loading notice is measured at rest, not at the low point of its pulse.
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await resetBackend();
		await signIn(page);
		await developerMode(page);
		await page.goto('/reference');
		await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
		for (const width of [1440, 390]) {
			await page.setViewportSize({ width, height: 900 });
			expect(await violations(page), `${width} px`).toEqual([]);
			expect(await doubledIds(page), `${width} px: ids`).toEqual([]);
			expect(
				await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
				`${width} px: scrolls sideways`
			).toBeLessThanOrEqual(0);
		}
	});

	test(`A popup, the confirmations, and a toast read well in the ${theme} theme`, async ({
		page
	}) => {
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await resetBackend();
		await signIn(page);
		await developerMode(page);
		await page.goto('/reference');
		await expect(page.getByRole('heading', { name: 'Button', exact: true })).toBeVisible();
		await page.evaluate((to) => (document.documentElement.dataset.theme = to), theme);
		for (const opener of [
			'Open popup',
			'Open panes',
			'Open picture',
			'Main action',
			'Poster choice',
			'Removal',
			'With a field'
		]) {
			await page.getByRole('button', { name: opener, exact: true }).click();
			await expect(page.getByRole('dialog')).toBeVisible();
			expect(await violations(page), opener).toEqual([]);
			expect(await doubledIds(page), `${opener}: ids`).toEqual([]);
			await page.keyboard.press('Escape');
			await expect(page.getByRole('dialog')).toHaveCount(0);
		}
		for (const tone of ['Good', 'Bad', 'Neutral']) {
			// The first of that name is a Button's variant, further up.
			await page.getByRole('button', { name: tone, exact: true }).last().click();
		}
		await expect(page.getByRole('button', { name: 'Close message' })).toHaveCount(3);
		expect(await violations(page), 'toasts').toEqual([]);
	});
}

test('A page header keeps its actions beside words that wrap, also on a phone', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await developerMode(page);
	await page.goto('/reference');
	const head = page.getByTestId('page-header-long');
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: 844 });
		const title = (await head.getByRole('heading', { name: 'Alien' }).boundingBox())!;
		const run = (await head.getByRole('button', { name: 'Run' }).boundingBox())!;
		const box = (await head.boundingBox())!;
		expect(run.y, `${width} px`).toBeLessThan(title.y + title.height);
		expect(Math.abs(run.x + run.width - (box.x + box.width)), `${width} px`).toBeLessThan(2);
	}
});
