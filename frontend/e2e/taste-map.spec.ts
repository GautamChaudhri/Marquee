import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import {
	project,
	startCamera,
	worldAt,
	type Camera
} from '../src/lib/features/taste/map/camera.ts';
import { expect, test } from './fixtures';
import { releaseJobs, resetBackend, signIn } from './helpers';

interface FakePoint {
	exemplar_id: number;
	title: string;
	liked: boolean;
	pos2: number[];
	pos3: number[];
	nearest: { exemplar_id: number }[];
}

async function fakePoints(): Promise<FakePoint[]> {
	const response = await fetch(`${FAKE_URL}/api/taste/map`, {
		headers: { 'X-Api-Key': E2E_API_KEY }
	});
	return (await response.json()).points;
}

const canvasOf = (page: Page) => page.getByTestId('map-canvas');

async function camera(page: Page): Promise<Camera> {
	return JSON.parse((await canvasOf(page).getAttribute('data-camera')) ?? 'null');
}

/** Wait until the canvas has drawn and no animated move is under way. */
async function settled(page: Page): Promise<Camera> {
	let last = '';
	await expect
		.poll(
			async () => {
				const now = (await canvasOf(page).getAttribute('data-camera')) ?? '';
				const same = now !== '' && now === last;
				last = now;
				return same;
			},
			{ intervals: [150, 150, 150, 250] }
		)
		.toBe(true);
	return camera(page);
}

/** Where a fake point is drawn, in page coordinates, from the camera the page shows. */
async function screenOf(page: Page, point: FakePoint): Promise<{ x: number; y: number }> {
	const cam = await settled(page);
	const box = (await page.locator('[data-testid="map-canvas"] canvas').boundingBox())!;
	const at = project(
		cam,
		{ width: box.width, height: box.height },
		worldAt(point.pos2, point.pos3, cam.t)
	);
	return { x: box.x + at.x, y: box.y + at.y };
}

/** A liked point drawn well apart from every other, so a click on it hits it alone. */
async function lonePoint(page: Page, points: FakePoint[]): Promise<FakePoint> {
	const cam = await settled(page);
	const box = (await page.locator('[data-testid="map-canvas"] canvas').boundingBox())!;
	const view = { width: box.width, height: box.height };
	const at = points.map((p) => project(cam, view, worldAt(p.pos2, p.pos3, cam.t)));
	let best = points[1];
	let room = -1;
	points.forEach((p, i) => {
		if (
			!p.liked ||
			at[i].x < 30 ||
			at[i].y < 30 ||
			at[i].x > view.width - 30 ||
			at[i].y > view.height - 30
		)
			return;
		const nearest = Math.min(
			...at.map((q, j) => (j === i ? Infinity : Math.hypot(q.x - at[i].x, q.y - at[i].y)))
		);
		if (nearest > room) {
			room = nearest;
			best = p;
		}
	});
	return best;
}

async function open(page: Page) {
	await page.goto('/taste/map');
	await expect(canvasOf(page)).toHaveAttribute('data-camera', /zoom/);
}

async function legendTotal(page: Page): Promise<number> {
	const labels = await page.getByTestId('legend-label').allTextContents();
	return labels.reduce((sum, text) => sum + Number(text.split(': ').at(-1)), 0);
}

test.describe('the taste map', () => {
	test.beforeEach(async ({ page }) => {
		await resetBackend();
		await signIn(page);
	});

	test('loads and draws, with a status line, a legend, and nothing selected', async ({ page }) => {
		await open(page);
		await expect(page.getByRole('heading', { name: 'Taste map' })).toBeVisible();
		await expect(page.getByTestId('map-status')).toHaveText(/^Posters: 60 · Built: /);
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60');
		await expect(canvasOf(page)).toHaveAttribute('data-selected', '');
		expect(await settled(page)).toEqual(startCamera('2d'));
		await expect(page.getByTestId('map-detail')).toContainText('No poster selected');
		await expect(page.getByTestId('map-legend')).toContainText('Primary genre');
		expect(await legendTotal(page)).toBe(60);
		await expect(page.getByTestId('map-legend')).toContainText('Disliked poster');
		await expect(page.getByTestId('legend-label').filter({ hasText: /^Other genres/ })).toHaveCount(
			1
		);
		await expect(page.getByTestId('legend-label').filter({ hasText: 'No genre: 1' })).toHaveCount(
			1
		);
	});

	test('every colour setting gives a legend whose counts add up to the points', async ({
		page
	}) => {
		await open(page);
		const select = page.getByTestId('colour-by');
		const options = await select.locator('option').evaluateAll((all) =>
			all.map((o) => ({
				value: (o as HTMLOptionElement).value,
				disabled: (o as HTMLOptionElement).disabled
			}))
		);
		expect(options.map((o) => o.value)).toEqual([
			'genre',
			'landing',
			'decade',
			'group',
			'source',
			'darkness',
			'colourfulness',
			'aesthetic',
			'faces'
		]);
		for (const option of options) {
			expect(option.disabled).toBe(false);
			await select.selectOption(option.value);
			await expect(page.getByTestId('legend-label').first()).toBeVisible();
			expect(await legendTotal(page), option.value).toBe(60);
		}
		await select.selectOption('landing');
		await expect(page.getByTestId('map-legend')).toContainText('Top pick');
		await expect(page.getByTestId('map-legend')).toContainText('Not evaluated');
		await select.selectOption('darkness');
		await expect(page.getByTestId('map-legend')).toContainText(/Up to /);
		await expect(page.getByTestId('map-legend')).toContainText('Not measured');
	});

	test('a legend click lights one class, a second click every class, and Show all undoes', async ({
		page
	}) => {
		await open(page);
		const entries = page.getByTestId('map-legend').locator('button.entry');
		await entries.nth(1).click();
		await expect(entries.nth(1)).toHaveAttribute('aria-pressed', 'true');
		await expect(entries.nth(0)).toHaveAttribute('aria-pressed', 'false');
		await expect(page.getByRole('button', { name: 'Show all' })).toBeVisible();
		await entries.nth(1).click();
		await expect(entries.nth(1)).toHaveAttribute('aria-pressed', 'false');
		await expect(page.getByRole('button', { name: 'Show all' })).toHaveCount(0);
		await entries.nth(0).click();
		await entries.nth(2).click({ modifiers: ['Shift'] });
		await expect(entries.nth(0)).toHaveAttribute('aria-pressed', 'true');
		await expect(entries.nth(2)).toHaveAttribute('aria-pressed', 'true');
		await page.getByRole('button', { name: 'Show all' }).click();
		await expect(entries.nth(0)).toHaveAttribute('aria-pressed', 'false');
		// Changing the setting clears the filter.
		await entries.nth(0).click();
		await page.getByTestId('colour-by').selectOption('decade');
		await expect(page.getByRole('button', { name: 'Show all' })).toHaveCount(0);
	});

	test('the camera stays put through colour, legend, selection, resizing, and theme', async ({
		page
	}) => {
		const points = await fakePoints();
		await open(page);
		await page.getByRole('button', { name: '3D' }).click();
		await expect(canvasOf(page)).toHaveAttribute('data-view', '3d');
		const canvas = page.locator('[data-testid="map-canvas"] canvas');
		const box = (await canvas.boundingBox())!;
		await page.mouse.move(box.x + 200, box.y + 200);
		await page.mouse.down();
		await page.mouse.move(box.x + 260, box.y + 230, { steps: 6 });
		await page.mouse.up();
		await page.mouse.wheel(0, -150);
		const before = await settled(page);
		expect(before.t).toBe(1);

		await page.getByTestId('colour-by').selectOption('aesthetic');
		await page.getByTestId('map-legend').locator('button.entry').first().click();
		await page.getByTestId('map-legend').locator('button.entry').first().click();
		const target = await lonePoint(page, points);
		const at = await screenOf(page, target);
		await page.mouse.click(at.x, at.y);
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(target.exemplar_id));
		await page.mouse.move(at.x + 3, at.y + 3);
		await page.setViewportSize({ width: 1100, height: 760 });
		await page.getByTestId('theme-toggle').click();
		// The narrower window can wrap the toolbar and move the canvas down (it does with
		// Ubuntu's default font), so the corner is measured again, not taken from before.
		const resized = (await canvas.boundingBox())!;
		await page.mouse.click(resized.x + 4, resized.y + 4); // empty space: clears the selection
		await expect(canvasOf(page)).toHaveAttribute('data-selected', '');
		expect(await settled(page)).toEqual(before);
	});

	test('drag moves in 2D and turns in 3D; the wheel zooms at the pointer', async ({ page }) => {
		await open(page);
		const canvas = page.locator('[data-testid="map-canvas"] canvas');
		const box = (await canvas.boundingBox())!;
		const drag = async (dx: number, dy: number) => {
			await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
			await page.mouse.down();
			await page.mouse.move(box.x + box.width / 2 + dx, box.y + box.height / 2 + dy, { steps: 8 });
			await page.mouse.up();
		};
		await drag(80, 0);
		let cam = await settled(page);
		expect(cam.cx).toBeLessThan(0);
		expect([cam.t, cam.yaw, cam.pitch, cam.zoom]).toEqual([0, 0, 0, 1]);

		await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
		await page.mouse.wheel(0, -300);
		cam = await settled(page);
		expect(cam.zoom).toBeGreaterThan(1.3);

		await page.getByRole('button', { name: '3D' }).click();
		const start = await settled(page);
		await drag(100, 40);
		cam = await settled(page);
		expect(cam.yaw).toBeGreaterThan(start.yaw);
		expect(cam.pitch).toBeGreaterThan(start.pitch);
		expect([cam.cx, cam.cy, cam.cz]).toEqual([start.cx, start.cy, start.cz]);
		// Shift-drag moves in 3D.
		await page.keyboard.down('Shift');
		await drag(-60, 0);
		await page.keyboard.up('Shift');
		const moved = await settled(page);
		expect(moved.yaw).toBe(cam.yaw);
		expect(moved.cx).not.toBe(cam.cx);
	});

	test('a press that moves under 4 px is a click; more is a drag that never selects', async ({
		page
	}) => {
		const points = await fakePoints();
		await open(page);
		const target = await lonePoint(page, points);
		const at = await screenOf(page, target);
		await page.mouse.move(at.x, at.y);
		await page.mouse.down();
		await page.mouse.move(at.x + 12, at.y, { steps: 4 });
		await page.mouse.up();
		await expect(canvasOf(page)).toHaveAttribute('data-selected', '');
		const again = await screenOf(page, target);
		await page.mouse.move(again.x, again.y);
		await page.mouse.down();
		await page.mouse.move(again.x + 2, again.y + 1);
		await page.mouse.up();
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(target.exemplar_id));
	});

	test('a double-click centres on a poster and zooms in; Reset goes back', async ({ page }) => {
		const points = await fakePoints();
		await open(page);
		const target = await lonePoint(page, points);
		const at = await screenOf(page, target);
		await page.mouse.dblclick(at.x, at.y);
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(target.exemplar_id));
		const cam = await settled(page);
		expect(cam.cx).toBeCloseTo(target.pos2[0], 3);
		expect(cam.cy).toBeCloseTo(target.pos2[1], 3);
		expect(cam.zoom).toBeGreaterThanOrEqual(4);
		await expect(page.getByTestId('detail-title')).toHaveText(target.title);

		await page.getByRole('button', { name: 'Reset view' }).click();
		expect(await settled(page)).toEqual(startCamera('2d'));
	});

	test('the 2D/3D switch is one move there and back, centred on the selection', async ({
		page
	}) => {
		const points = await fakePoints();
		await open(page);
		const target = points[10];
		await page.getByTestId('find-poster').fill(target.title);
		await page.getByTestId('find-poster').press('Enter');
		await settled(page);
		await page.getByRole('button', { name: '3D' }).click();
		await expect(page.getByRole('button', { name: '3D' })).toHaveAttribute('aria-pressed', 'true');
		let cam = await settled(page);
		expect(cam.t).toBe(1);
		expect([cam.cx, cam.cy, cam.cz]).toEqual(target.pos3);
		await page.getByRole('button', { name: '2D' }).click();
		cam = await settled(page);
		expect([cam.t, cam.yaw, cam.pitch]).toEqual([0, 0, 0]);
		expect([cam.cx, cam.cy]).toEqual(target.pos2);
	});

	test('Find a poster centres on it and selects it', async ({ page }) => {
		const points = await fakePoints();
		await open(page);
		const target = points[23];
		await page.getByTestId('find-poster').fill(target.title.slice(-4));
		await page.getByTestId('find-match').first().click();
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(target.exemplar_id));
		const cam = await settled(page);
		expect([cam.cx, cam.cy]).toEqual(target.pos2);
		await expect(page.getByTestId('detail-title')).toHaveText(target.title);
	});

	test('the panel gives a poster’s placement as its design, or Top pick', async ({ page }) => {
		await open(page);
		const landed = page.getByTestId('detail-landing');
		for (const [title, words] of [
			['Poster 0001', 'Design 2'],
			['Poster 0002', 'Design 4'],
			['Poster 0006', 'Top pick'],
			['Poster 0004', 'Rejected'],
			['Poster 0003', 'Not evaluated']
		]) {
			await page.getByTestId('find-poster').fill(title);
			await page.getByTestId('find-poster').press('Enter');
			await expect(page.getByTestId('detail-title')).toHaveText(title);
			await expect(landed).toHaveText(words);
		}
		// The legend keeps its ranges.
		await page.getByTestId('colour-by').selectOption('landing');
		await expect(page.getByTestId('map-legend')).toContainText('Designs 2–3');
	});

	test('a nearest poster in the panel is selected and centred', async ({ page }) => {
		const points = await fakePoints();
		await open(page);
		await page.getByTestId('find-poster').fill(points[5].title);
		await page.getByTestId('find-poster').press('Enter');
		const near = page.getByTestId('nearest');
		await expect(near).toHaveCount(8);
		const id = Number(await near.first().getAttribute('data-id'));
		expect(id).toBe(points[5].nearest[0].exemplar_id);
		await near.first().click();
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(id));
		const next = points.find((p) => p.exemplar_id === id)!;
		const cam = await settled(page);
		expect([cam.cx, cam.cy]).toEqual(next.pos2);
		await expect(page.getByTestId('detail-title')).toHaveText(next.title);
		await expect(page.getByRole('link', { name: 'Open movie' })).toHaveAttribute(
			'href',
			/^\/movies\/\d+$/
		);
	});

	test('a poster the legend hides, once found, brings every class back', async ({ page }) => {
		const points = await fakePoints();
		await open(page);
		await page.getByTestId('map-legend').locator('button.entry').last().click(); // "No genre"
		await expect(page.getByRole('button', { name: 'Show all' })).toBeVisible();
		await page.getByTestId('find-poster').fill(points[7].title);
		await page.getByTestId('find-poster').press('Enter');
		await expect(page.getByRole('button', { name: 'Show all' })).toHaveCount(0);
	});

	test('steers by keyboard', async ({ page }) => {
		await open(page);
		const canvas = page.locator('[data-testid="map-canvas"] canvas');
		await canvas.focus();
		await page.keyboard.press('ArrowRight');
		let cam = await settled(page);
		expect(cam.cx).toBeGreaterThan(0);
		await page.keyboard.press('+');
		cam = await settled(page);
		expect(cam.zoom).toBeCloseTo(1.25, 4);
		await page.keyboard.press('-');
		await page.keyboard.press('-');
		expect((await settled(page)).zoom).toBeCloseTo(0.8, 4);
		await page.keyboard.press('0');
		expect(await settled(page)).toEqual(startCamera('2d'));

		await page.getByRole('button', { name: '3D' }).click();
		const start = await settled(page);
		await canvas.focus();
		await page.keyboard.press('ArrowLeft');
		cam = await settled(page);
		expect(cam.yaw).toBeCloseTo(start.yaw - 0.1, 4);
		await page.keyboard.press('Shift+ArrowUp');
		const moved = await settled(page);
		expect(moved.yaw).toBe(cam.yaw);
		expect(moved.cy).not.toBe(cam.cy);

		await page.getByTestId('find-poster').fill('Poster 0012');
		await page.getByTestId('find-poster').press('Enter');
		await expect(canvasOf(page)).not.toHaveAttribute('data-selected', '');
		await canvas.focus();
		await page.keyboard.press('Escape');
		await expect(canvasOf(page)).toHaveAttribute('data-selected', '');
	});

	test('keeps the view and colour setting, and falls back from a corrupt one', async ({ page }) => {
		await open(page);
		await page.getByTestId('colour-by').selectOption('decade');
		await page.getByRole('button', { name: '3D' }).click();
		await settled(page);
		await page.reload();
		await expect(page.getByTestId('colour-by')).toHaveValue('decade');
		await expect(canvasOf(page)).toHaveAttribute('data-view', '3d');
		expect(await settled(page)).toEqual(startCamera('3d'));

		await page.evaluate(() =>
			localStorage.setItem('marquee:taste-map', '{"view":"sideways","colour":')
		);
		await page.reload();
		await expect(page.getByTestId('colour-by')).toHaveValue('genre');
		await expect(canvasOf(page)).toHaveAttribute('data-view', '2d');
		await page.evaluate(() =>
			localStorage.setItem('marquee:taste-map', JSON.stringify({ view: '3d', colour: 'wingspan' }))
		);
		await page.reload();
		await expect(page.getByTestId('colour-by')).toHaveValue('genre');
		await expect(canvasOf(page)).toHaveAttribute('data-view', '3d');
	});

	test('the Taste page’s card links here', async ({ page }) => {
		await page.goto('/taste');
		await page.getByTestId('taste-map-card').click();
		await page.waitForURL('**/taste/map');
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60');
	});

	test('Remove from training in the panel: the point stays and says it was removed', async ({
		page
	}) => {
		await open(page);
		const detail = page.getByTestId('map-detail');
		await page.getByTestId('find-poster').fill('Poster 0012');
		await page.getByTestId('find-poster').press('Enter');
		await expect(page.getByTestId('detail-title')).toHaveText('Poster 0012');
		await detail.getByTestId('stop-learning').click();
		const confirm = page.getByRole('dialog', {
			name: 'Remove Poster 0012 from training posters?'
		});
		await expect(confirm).toContainText('The taste profile is rebuilt without this poster.');
		await confirm.getByRole('button', { name: 'Remove from training' }).click();
		await expect(detail.getByTestId('removed-result')).toContainText(/^Answer \d+ recorded/);
		await expect(detail.getByTestId('stop-learning')).toHaveCount(0);
		await expect(detail).toContainText('Liked · Learned from: Library · Removed');
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60');
		// Another poster still has the button; coming back to this one does not.
		await page.getByTestId('find-poster').fill('Poster 0013');
		await page.getByTestId('find-poster').press('Enter');
		await expect(detail.getByTestId('stop-learning')).toBeVisible();
		await page.getByTestId('find-poster').fill('Poster 0012');
		await page.getByTestId('find-poster').press('Enter');
		await expect(detail).toContainText('Learned from: Library · Removed');
		await expect(detail.getByTestId('stop-learning')).toHaveCount(0);
	});

	test('works at 390 px, with the panel under the legend', async ({ page }) => {
		await page.setViewportSize({ width: 390, height: 844 });
		await open(page);
		const map = (await canvasOf(page).boundingBox())!;
		const legend = (await page.getByTestId('map-legend').boundingBox())!;
		const panel = (await page.getByTestId('map-detail').boundingBox())!;
		expect(map.height).toBeGreaterThan(400);
		expect(map.height).toBeLessThan(560);
		expect(legend.y).toBeGreaterThan(map.y + map.height - 1);
		expect(panel.y).toBeGreaterThan(legend.y);
		expect(map.width).toBeLessThanOrEqual(390);

		// Find centres on a poster far enough in that it is drawn as its picture.
		await page.getByTestId('find-poster').fill('Poster 0012');
		await page.getByTestId('find-poster').press('Enter');
		await settled(page);
		await expect
			.poll(async () => Number(await canvasOf(page).getAttribute('data-thumbnails')))
			.toBeGreaterThan(0);
	});
});

test.describe('the taste map’s states', () => {
	test('none: build the map and follow the job until it is drawn', async ({ page }) => {
		await resetBackend({ map: 'none' });
		await signIn(page);
		await page.goto('/taste/map');
		await expect(page.getByText('Map: Not built · Estimated time: ~1 min')).toBeVisible();
		await page.getByRole('button', { name: 'Build map' }).click();
		await expect(page.getByText(/^Build: .+ · Job \d+$/)).toBeVisible();
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60', { timeout: 10_000 });
		await page.goto('/taste');
		// Drawn: the picture shows every poster, and no line repeats the count.
		await expect(
			page.getByTestId('taste-map-card').getByTestId('taste-map-picture')
		).toHaveAttribute('data-dots', '60');
		await expect(page.getByTestId('taste-map-line')).toHaveCount(0);
	});

	test('the card says the map is not built yet, and is still a link', async ({ page }) => {
		await resetBackend({ map: 'none' });
		await signIn(page);
		await page.goto('/taste');
		const card = page.getByTestId('taste-map-card');
		await expect(card.getByTestId('taste-map-line')).toHaveText('Map: Not built');
		await expect(card).toHaveAttribute('href', '/taste/map');
		await expect(card.getByTestId('taste-map-picture')).toHaveAttribute('data-dots', '0');
	});

	test('a build running shows its job', async ({ page }) => {
		await resetBackend({ map: 'running' });
		await signIn(page);
		await page.goto('/taste/map');
		await expect(page.getByText(/^Build: Running.* · Job \d+$/)).toBeVisible();
		await expect(page.getByRole('button', { name: 'Build map' })).toHaveCount(0);
	});

	test('a failed build says why and tries again', async ({ page }) => {
		await resetBackend({ map: 'failed' });
		await signIn(page);
		await page.goto('/taste/map');
		await expect(
			page.getByText('Not built: The taste map’s process died (signal 9, SIGKILL)')
		).toBeVisible();
		await page.getByRole('button', { name: 'Try again' }).click();
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60', { timeout: 10_000 });
	});

	test('too few posters and no profile each say what is needed', async ({ page }) => {
		await resetBackend({ map: 'too_few' });
		await signIn(page);
		await page.goto('/taste/map');
		await expect(page.getByText('Minimum training posters: 5')).toBeVisible();
		await resetBackend({ map: 'no_profile' });
		await page.reload();
		await expect(page.getByText('No taste profile. Build one on the Taste page.')).toBeVisible();
	});

	test('an older map stays usable while a new one is built, then the new one loads', async ({
		page
	}) => {
		await resetBackend({ map: 'stale', hold: true });
		await signIn(page);
		await page.goto('/taste/map');
		await expect(page.getByTestId('map-stale')).toHaveText(
			/^\s*Map: Out of date · Rebuild: Running.* · Job \d+\s*$/
		);
		await expect(page.getByTestId('map-stale').getByRole('button')).toHaveCount(0);
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60');
		await page.getByRole('button', { name: '3D' }).click();
		const before = await settled(page);
		await releaseJobs();
		await expect(page.getByTestId('map-stale')).toHaveCount(0, { timeout: 10_000 });
		// The refreshed map keeps the camera.
		expect(await settled(page)).toEqual(before);
	});

	test('an older map whose new build failed says why and tries again', async ({ page }) => {
		await resetBackend({ map: 'stale_failed' });
		await signIn(page);
		await page.goto('/taste/map');
		const note = page.getByTestId('map-stale');
		await expect(note).toContainText(
			'Map: Out of date · Not rebuilt: The taste map’s process died (signal 9, SIGKILL)'
		);
		await expect(note).not.toContainText('Rebuild:');
		await expect(canvasOf(page)).toHaveAttribute('data-points', '60');
		await note.getByRole('button', { name: 'Try again' }).click();
		await expect(note).toContainText('Map: Out of date · Rebuild: ');
		await expect(note).toHaveCount(0, { timeout: 10_000 });
	});

	test('an older map with nothing queued offers to draw the new one', async ({ page }) => {
		await resetBackend({ map: 'stale_idle' });
		await signIn(page);
		await page.goto('/taste/map');
		const note = page.getByTestId('map-stale');
		await expect(note).toHaveText(/^\s*Map: Out of date\s*Rebuild map\s*$/);
		await note.getByRole('button', { name: 'Rebuild map' }).click();
		await expect
			.poll(async () => (await fetch(`${FAKE_URL}/__fake/received?path=/api/taste/map`)).json())
			.toEqual([{ fresh: false }]);
		await expect(note).toHaveCount(0, { timeout: 10_000 });
	});

	test('Details names the method and rebuilds from scratch after asking', async ({ page }) => {
		await resetBackend();
		await signIn(page);
		await open(page);
		await page.getByRole('button', { name: 'Details' }).click();
		const details = page.getByTestId('map-details');
		await expect(details).toHaveText(
			/^\s*Projection\s*UMAP\s*Taste profile\s*4\s*Built\s*.+\s*Omitted posters\s*1\s*Blind evaluation\s*5 · \w{3} \d+\s*$/
		);
		await page.getByRole('button', { name: 'Rebuild map' }).click();
		await expect(
			page.getByText('Estimated time: ~1 min. Poster positions may change.')
		).toBeVisible();
		await page.getByRole('dialog').getByRole('button', { name: 'Rebuild map' }).last().click();
		await expect
			.poll(async () => (await fetch(`${FAKE_URL}/__fake/received?path=/api/taste/map`)).json())
			.toEqual([{ fresh: true }]);
	});
});

test('drawing 5,000 posters while turning in 3D', async ({ page }) => {
	test.setTimeout(60_000);
	await resetBackend({ mapPoints: 5000 });
	await signIn(page);
	await page.goto('/taste/map');
	await expect(canvasOf(page)).toHaveAttribute('data-points', '5000', { timeout: 20_000 });
	await page.getByRole('button', { name: '3D' }).click();
	await settled(page);
	const box = (await page.locator('[data-testid="map-canvas"] canvas').boundingBox())!;
	const before = await canvasOf(page).evaluate(
		(el) => (el as unknown as { frameTimes: number[] }).frameTimes.length
	);
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	const started = Date.now();
	let x = 0;
	while (Date.now() - started < 2000) {
		x += 6;
		await page.mouse.move(box.x + box.width / 2 + (x % 300) - 150, box.y + box.height / 2 + 20);
	}
	await page.mouse.up();
	const times = await canvasOf(page).evaluate(
		(el, from) => (el as unknown as { frameTimes: number[] }).frameTimes.slice(from),
		before
	);
	const sorted = [...times].sort((a, b) => a - b);
	const median = sorted[Math.floor(sorted.length / 2)];
	const worst = sorted.at(-1) ?? 0;
	console.log(
		`5000 points, 3D turn for 2 s: ${times.length} frames, median ${median.toFixed(1)} ms, worst ${worst.toFixed(1)} ms`
	);
	test.info().annotations.push({
		type: 'frame times',
		description: `${times.length} frames, median ${median.toFixed(1)} ms, worst ${worst.toFixed(1)} ms`
	});
	expect(times.length).toBeGreaterThan(10);
	// A generous bound: CI draws in software. The target on a workstation is a 16 ms median.
	expect(median).toBeLessThan(120);
});
