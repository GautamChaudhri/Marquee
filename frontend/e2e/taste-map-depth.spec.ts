import type { Page } from '@playwright/test';
import { E2E_API_KEY, FAKE_URL } from '../playwright.config';
import {
	project,
	startCamera,
	worldAt,
	type Camera
} from '../src/lib/features/taste/map/camera.ts';
import { expect, test } from './fixtures';
import { resetBackend, signIn } from './helpers';

// The 3D view's depth cues: the sway, its switch, and selecting while it moves. The 2D view's
// tests live in taste-map.spec.ts and run unchanged.

interface FakePoint {
	exemplar_id: number;
	title: string;
	liked: boolean;
	pos2: number[];
	pos3: number[];
}

async function fakePoints(): Promise<FakePoint[]> {
	const response = await fetch(`${FAKE_URL}/api/taste/map`, {
		headers: { 'X-Api-Key': E2E_API_KEY }
	});
	return (await response.json()).points;
}

const canvasOf = (page: Page) => page.getByTestId('map-canvas');

/** The camera the page keeps, and the sway it draws with, read in one go. */
async function drawn(page: Page): Promise<{ camera: Camera; sway: number }> {
	return canvasOf(page).evaluate((el: HTMLElement) => ({
		camera: JSON.parse(el.dataset.camera ?? 'null'),
		sway: Number(el.dataset.sway ?? 0)
	}));
}

/** Open the map straight into 3D, with the sway stored on or off. */
async function open3d(page: Page, sway: boolean) {
	await page.goto('/taste/map');
	await page.evaluate(
		(on) =>
			localStorage.setItem(
				'marquee:taste-map',
				JSON.stringify({ view: '3d', colour: 'genre', sway: on })
			),
		sway
	);
	await page.reload();
	await expect(canvasOf(page)).toHaveAttribute('data-view', '3d');
	await expect(canvasOf(page)).toHaveAttribute('data-camera', /zoom/);
}

/** Wait until the view is visibly rocking. */
async function swaying(page: Page): Promise<number> {
	let sway = 0;
	await expect
		.poll(
			async () => {
				sway = (await drawn(page)).sway;
				return Math.abs(sway);
			},
			{ timeout: 10_000 }
		)
		.toBeGreaterThan(0.01);
	return sway;
}

test.describe('the taste map in 3D', () => {
	test.beforeEach(async ({ page }) => {
		await resetBackend();
		await signIn(page);
	});

	test('sways while idle, and the sway never reaches the camera', async ({ page }) => {
		await open3d(page, true);
		const first = await swaying(page);
		await expect.poll(async () => (await drawn(page)).sway).not.toBe(first);
		expect((await drawn(page)).camera).toEqual(startCamera('3d'));
	});

	test('does not sway when it is stored off, or when the system asks for less motion', async ({
		page
	}) => {
		await open3d(page, false);
		await page.waitForTimeout(3500);
		expect((await drawn(page)).sway).toBe(0);

		await page.emulateMedia({ reducedMotion: 'reduce' });
		await open3d(page, true);
		await page.waitForTimeout(3500);
		expect((await drawn(page)).sway).toBe(0);
	});

	test('selecting a poster while it sways opens its detail', async ({ page }) => {
		await open3d(page, true);
		await swaying(page);
		const points = await fakePoints();
		const box = (await page.locator('[data-testid="map-canvas"] canvas').boundingBox())!;
		const view = { width: box.width, height: box.height };
		// The posters as drawn, with the sway, and the one with the most room around it.
		const { camera, sway } = await drawn(page);
		const cam = { ...camera, yaw: camera.yaw + sway };
		const at = points.map((p) => project(cam, view, worldAt(p.pos2, p.pos3, cam.t)));
		let best = -1;
		let room = -1;
		at.forEach((a, i) => {
			if (!points[i].liked || a.x < 30 || a.y < 30 || a.x > view.width - 30) return;
			if (a.y > view.height - 30) return;
			const nearest = Math.min(
				...at.map((q, j) => (j === i ? Infinity : Math.hypot(q.x - a.x, q.y - a.y)))
			);
			if (nearest > room) {
				room = nearest;
				best = i;
			}
		});
		await page.mouse.click(box.x + at[best].x, box.y + at[best].y);
		await expect(page.getByTestId('map-detail')).toContainText(points[best].title);
		await expect(canvasOf(page)).toHaveAttribute('data-selected', String(points[best].exemplar_id));
	});

	test('the sway switch shows in 3D only, says its state, and stops the sway', async ({ page }) => {
		await page.goto('/taste/map');
		await expect(canvasOf(page)).toHaveAttribute('data-view', '2d');
		await expect(page.getByTestId('sway-switch')).toHaveCount(0);

		await page.getByRole('button', { name: '3D' }).click();
		const swayButton = page.getByRole('button', { name: 'Rotation: On' });
		await expect(swayButton).toBeVisible();
		await expect(swayButton).not.toHaveAttribute('aria-pressed');
		await expect(swayButton).toHaveAccessibleDescription('Rotates the 3D view slowly while idle');
		await swaying(page);

		await swayButton.click();
		await expect(page.getByRole('button', { name: 'Rotation: Off' })).toBeVisible();
		await expect.poll(async () => (await drawn(page)).sway, { timeout: 5000 }).toBe(0);

		await page.getByRole('button', { name: '2D' }).click();
		await expect(page.getByTestId('sway-switch')).toHaveCount(0);
	});

	test('the sway switch keeps its state through a reload', async ({ page }) => {
		await open3d(page, true);
		await page.getByRole('button', { name: 'Rotation: On' }).click();
		await page.reload();
		await expect(canvasOf(page)).toHaveAttribute('data-view', '3d');
		await expect(page.getByRole('button', { name: 'Rotation: Off' })).toBeVisible();
		await page.waitForTimeout(3500);
		expect((await drawn(page)).sway).toBe(0);

		await page.getByRole('button', { name: 'Rotation: Off' }).click();
		await page.reload();
		await expect(page.getByRole('button', { name: 'Rotation: On' })).toBeVisible();
		await swaying(page);
	});

	test('under reduced motion the switch is off and cannot be turned on', async ({ page }) => {
		await page.emulateMedia({ reducedMotion: 'reduce' });
		await open3d(page, true);
		const swayButton = page.getByTestId('sway-switch');
		await expect(swayButton).toHaveText('Rotation: Off');
		await expect(swayButton).toBeDisabled();
		await expect(swayButton).toHaveAccessibleDescription(
			'Disabled by system reduced-motion setting'
		);
	});
});
