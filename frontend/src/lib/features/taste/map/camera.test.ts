import { describe, expect, it } from 'vitest';
import {
	between,
	EYE,
	floorAlpha,
	floorLines,
	floorOf,
	FLOOR_GAP,
	FLOOR_STEP,
	shadowAt,
	shadowSquash,
	steerSwayed,
	SWAY_AMPLITUDE,
	SWAY_PERIOD_MS,
	swayOffset,
	withSway,
	boundsOf,
	cameraData,
	centreOn,
	clampCamera,
	depthAlpha,
	FAR_ALPHA,
	FOCUS_ZOOM,
	focusZoom,
	move,
	PITCH_LIMIT,
	pick,
	POSTER_WIDTH,
	project,
	sameCamera,
	scaleOf,
	startCamera,
	switchView,
	THUMB_MIN_PX,
	turn,
	worldAt,
	ZOOM_MAX,
	ZOOM_MIN,
	zoomAt,
	type Bounds,
	type Camera,
	type Hit
} from './camera';

const VIEW = { width: 900, height: 600 };
const BOUNDS: Bounds = { min: [-1, -1, -0.5], max: [1, 1, 0.5] };

function points(n = 40): { pos2: number[]; pos3: number[] }[] {
	return Array.from({ length: n }, (_, i) => {
		const a = (i / n) * Math.PI * 2;
		return {
			pos2: [Math.cos(a) * 0.9, Math.sin(a) * 0.7],
			pos3: [Math.cos(a) * 0.8, Math.sin(a) * 0.6, Math.sin(3 * a) * 0.4]
		};
	});
}

function hitsOf(cam: Camera, list = points()): Hit[] {
	return list
		.map((p, index) => {
			const at = project(cam, VIEW, worldAt(p.pos2, p.pos3, cam.t));
			return { index, x: at.x, y: at.y, radius: 4 * at.k, depth: at.depth };
		})
		.sort((a, b) => a.depth - b.depth);
}

describe('the camera', () => {
	it('picks the point it projected, in 2D and in 3D', () => {
		for (const cam of [
			startCamera('2d'),
			startCamera('3d'),
			{ ...startCamera('3d'), zoom: 3, cx: 0.4 }
		]) {
			const list = points();
			const hits = hitsOf(cam, list);
			for (const p of [3, 17, 29]) {
				const at = project(cam, VIEW, worldAt(list[p].pos2, list[p].pos3, cam.t));
				expect(pick(hits, at.x, at.y)).toBe(p);
			}
		}
	});

	it('picks a thumbnail anywhere on it and nothing in empty space', () => {
		const hits: Hit[] = [
			{ index: 0, x: 100, y: 100, radius: 20, halfHeight: 30 },
			{ index: 1, x: 300, y: 300, radius: 4 }
		];
		expect(pick(hits, 118, 128)).toBe(0);
		expect(pick(hits, 125, 100)).toBeNull();
		expect(pick(hits, 306, 305)).toBe(1);
		expect(pick(hits, 500, 500)).toBeNull();
	});

	it('picks the poster in front when two overlap', () => {
		const hits: Hit[] = [
			{ index: 7, x: 50, y: 50, radius: 6 },
			{ index: 8, x: 52, y: 50, radius: 6 }
		];
		expect(pick(hits, 51, 50)).toBe(8);
	});

	it('zooms at a screen point and leaves the point under it where it was, exactly in 2D', () => {
		const cam = { ...startCamera('2d'), zoom: 1.7, cx: 0.2, cy: -0.1 };
		const world = [0.55, 0.3, 0] as const;
		const before = project(cam, VIEW, world);
		const after = project(zoomAt(cam, VIEW, before.x, before.y, 2.3, BOUNDS), VIEW, world);
		expect(after.x).toBeCloseTo(before.x, 9);
		expect(after.y).toBeCloseTo(before.y, 9);
	});

	it('zooms at a screen point in 3D within a pixel on the centre plane', () => {
		const cam = { ...startCamera('3d'), zoom: 1.4 };
		const sx = 610;
		const sy = 220;
		const zoomed = zoomAt(cam, VIEW, sx, sy, 1.8, BOUNDS);
		// A point on the centre plane under (sx, sy) before is still under it after.
		const b = {
			x: (sx - VIEW.width / 2) / (600 * 0.42 * 1.4),
			y: -(sy - VIEW.height / 2) / (600 * 0.42 * 1.4)
		};
		const cy = Math.cos(cam.yaw);
		const syaw = Math.sin(cam.yaw);
		const cp = Math.cos(cam.pitch);
		const sp = Math.sin(cam.pitch);
		const world = [
			cam.cx + cy * b.x + syaw * sp * b.y,
			cam.cy + cp * b.y,
			cam.cz + syaw * b.x - cy * sp * b.y
		] as const;
		const after = project(zoomed, VIEW, world);
		expect(Math.abs(after.x - sx)).toBeLessThan(1);
		expect(Math.abs(after.y - sy)).toBeLessThan(1);
	});

	it('keeps the zoom between its floor and ceiling', () => {
		let cam = startCamera('2d');
		for (let i = 0; i < 100; i += 1) cam = zoomAt(cam, VIEW, 450, 300, 1.5, BOUNDS);
		expect(cam.zoom).toBe(ZOOM_MAX);
		for (let i = 0; i < 100; i += 1) cam = zoomAt(cam, VIEW, 450, 300, 0.5, BOUNDS);
		expect(cam.zoom).toBe(ZOOM_MIN);
	});

	it('never turns past the poles, and up stays up', () => {
		let cam = startCamera('3d');
		for (let i = 0; i < 500; i += 1) cam = turn(cam, 3, 40);
		expect(cam.pitch).toBe(PITCH_LIMIT);
		for (let i = 0; i < 500; i += 1) cam = turn(cam, -3, -40);
		expect(cam.pitch).toBe(-PITCH_LIMIT);
		expect(Math.abs(cam.pitch)).toBeLessThan(Math.PI / 2);
	});

	it('clamps a move to the cloud, give or take a fifth of its size', () => {
		let cam = startCamera('2d');
		for (let i = 0; i < 200; i += 1) cam = move(cam, VIEW, -500, 500, BOUNDS);
		expect(cam.cx).toBeCloseTo(1.4, 9);
		expect(cam.cy).toBeCloseTo(1.4, 9); // dragging down moves the view up the cloud
		const far = clampCamera({ ...cam, cx: -99, cz: 99 }, BOUNDS);
		expect(far.cx).toBeCloseTo(-1.4, 9);
		expect(far.cz).toBeCloseTo(0.7, 9);
	});

	it('moves with the pointer: what was under it stays under it in 2D', () => {
		const cam = { ...startCamera('2d'), zoom: 2 };
		const world = [0.1, 0.2, 0] as const;
		const before = project(cam, VIEW, world);
		const after = project(move(cam, VIEW, 37, -12, BOUNDS), VIEW, world);
		expect(after.x - before.x).toBeCloseTo(37, 9);
		expect(after.y - before.y).toBeCloseTo(-12, 9);
	});

	it('ends the 2D/3D step exactly on its target', () => {
		const from = { ...startCamera('2d'), zoom: 2.2, cx: 0.3 };
		const to = switchView(from, '3d', BOUNDS, null);
		expect(between(from, to, 1)).toBe(to);
		expect(between(from, to, 0)).toBe(from);
		const half = between(from, to, 0.5);
		expect(half.t).toBeGreaterThan(0);
		expect(half.t).toBeLessThan(1);
		expect(sameCamera(between(from, to, 1.2), to)).toBe(true);
	});

	it('switches view centred on the selected poster where it will be', () => {
		const focus = { pos2: [0.5, 0.25], pos3: [0.4, 0.2, -0.3] };
		const to3 = switchView(startCamera('2d'), '3d', BOUNDS, focus);
		expect([to3.cx, to3.cy, to3.cz]).toEqual([0.4, 0.2, -0.3]);
		const to2 = switchView(to3, '2d', BOUNDS, focus);
		expect([to2.t, to2.yaw, to2.pitch, to2.cx, to2.cy, to2.cz]).toEqual([0, 0, 0, 0.5, 0.25, 0]);
	});

	it('returns exactly the starting camera on Reset', () => {
		expect(startCamera('2d')).toEqual({ t: 0, yaw: 0, pitch: 0, zoom: 1, cx: 0, cy: 0, cz: 0 });
		const a = startCamera('3d');
		expect(sameCamera(a, startCamera('3d'))).toBe(true);
		expect([a.t, a.zoom, a.cx, a.cy, a.cz]).toEqual([1, 0.75, 0, -0.2, 0]);
		// Reset after any steering is the starting camera exactly.
		const steered = zoomAt(turn(startCamera('3d'), 40, 9), VIEW, 100, 80, 3, BOUNDS);
		expect(sameCamera(steered, a)).toBe(false);
		expect(between(steered, startCamera('3d'), 1)).toEqual(a);
	});

	it('centres on a point and zooms in, never out', () => {
		const cam = centreOn({ ...startCamera('3d'), zoom: 8 }, [0.2, -0.3, 0.1], BOUNDS);
		expect([cam.cx, cam.cy, cam.cz, cam.zoom]).toEqual([0.2, -0.3, 0.1, 8]);
		expect(centreOn(startCamera('2d'), [0, 0, 0], BOUNDS).zoom).toBeGreaterThan(1);
	});

	it('centres on a poster far enough in to draw its picture, on any size of map', () => {
		for (const view of [
			{ width: 366, height: 506 }, // a 390 px phone
			{ width: 300, height: 320 },
			VIEW,
			{ width: 1400, height: 900 }
		]) {
			const zoom = focusZoom(view);
			expect(zoom).toBeGreaterThanOrEqual(FOCUS_ZOOM);
			const cam = centreOn({ ...startCamera('3d'), zoom: 1 }, [0.1, 0.2, 0.3], BOUNDS, zoom);
			const at = project(cam, view, [0.1, 0.2, 0.3]);
			const width = scaleOf(cam, view) * POSTER_WIDTH * at.k;
			expect(width).toBeGreaterThanOrEqual(THUMB_MIN_PX * 1.1);
		}
		// On a big map the zoom stays today's: the poster already shows.
		expect(focusZoom({ width: 1400, height: 900 })).toBe(FOCUS_ZOOM);
		// At FOCUS_ZOOM a 390 px phone's poster was just under the threshold.
		expect(
			scaleOf({ ...startCamera('2d'), zoom: FOCUS_ZOOM }, { width: 355, height: 506 }) *
				POSTER_WIDTH
		).toBeLessThan(THUMB_MIN_PX);
	});

	it('fades far posters in 3D no lower than FAR_ALPHA, and none in 2D', () => {
		expect(FAR_ALPHA).toBeGreaterThanOrEqual(0.65);
		for (const depth of [-5, -1.1, -0.5, 0, 0.5, 1.1, 5]) {
			expect(depthAlpha(0, depth)).toBe(1);
			expect(depthAlpha(1, depth)).toBeGreaterThanOrEqual(FAR_ALPHA);
			expect(depthAlpha(1, depth)).toBeLessThanOrEqual(1);
		}
		expect(depthAlpha(1, -5)).toBeCloseTo(FAR_ALPHA, 9);
		expect(depthAlpha(1, 1.1)).toBe(1);
		expect(depthAlpha(1, -0.5)).toBeLessThan(depthAlpha(1, 0.5));
	});

	it('draws nearer points larger in 3D and every point the same size in 2D', () => {
		const cam = startCamera('3d');
		const near = project(cam, VIEW, [-0.3, 0.3, 0.9]);
		const far = project(cam, VIEW, [0.3, -0.3, -0.9]);
		expect(near.depth).toBeGreaterThan(far.depth);
		expect(near.k).toBeGreaterThan(1);
		expect(far.k).toBeLessThan(1);
		expect(project(startCamera('2d'), VIEW, [0.3, 0.3, 0.9]).k).toBe(1);
	});

	it('bounds both layouts and rounds the camera for the page', () => {
		const b = boundsOf([{ pos2: [-2, 1], pos3: [0.5, -3, 0.25] }]);
		expect(b).toEqual({ min: [-2, -3, 0], max: [0.5, 1, 0.25] });
		expect(
			cameraData({ t: 1, yaw: 0.123456, pitch: -0.1, zoom: 2, cx: 1 / 3, cy: 0, cz: 0 })
		).toEqual({ t: 1, yaw: 0.1235, pitch: -0.1, zoom: 2, cx: 0.3333, cy: 0, cz: 0 });
	});
});

describe('depth cues for the 3D view', () => {
	// A layout shaped like the real one: about 1.4 wide and deep, lowest poster at -0.72.
	const cloud = [
		{ pos2: [0, 0], pos3: [-0.83, -0.72, -0.71] },
		{ pos2: [0, 0], pos3: [0.94, 0.3, 0.73] },
		{ pos2: [0, 0], pos3: [0.1, 0.6, -0.2] }
	];

	it('makes the nearest posters about 2.2 to 2.4 times the size of the farthest', () => {
		// The real layout's depth at the start view runs from about -1.0 to 0.9.
		const start = startCamera('3d');
		const near = project(start, VIEW, [start.cx, start.cy, start.cz]);
		expect(near.k).toBe(1);
		const k = (d: number) => EYE / (EYE - d);
		const ratio = k(0.9) / k(-1.0);
		expect(ratio).toBeGreaterThan(2.2);
		expect(ratio).toBeLessThan(2.4);
		// Never past the clamp: a poster at the eye does not blow up.
		const cam = { ...startCamera('3d'), yaw: 0, pitch: 0 };
		const atEye = project(cam, VIEW, [0, 0, 50]);
		expect(Number.isFinite(atEye.k)).toBe(true);
		expect(atEye.k).toBeLessThanOrEqual(EYE / 0.6 + 1e-9);
	});

	it('puts the floor just below the lowest poster and just around the cloud', () => {
		const floor = floorOf(cloud);
		expect(floor.y).toBeCloseTo(-0.72 - FLOOR_GAP, 9);
		// A small margin past the footprint each way, no more.
		for (const [edge, foot] of [
			[floor.x0, -0.83],
			[floor.x1, 0.94],
			[floor.z0, -0.71],
			[floor.z1, 0.73]
		]) {
			expect(Math.abs(edge - foot)).toBeGreaterThan(0.02);
			expect(Math.abs(edge - foot)).toBeLessThan(0.1);
		}
	});

	it('draws the floor grid on whole cells between its edges, every line on the floor', () => {
		const floor = floorOf(cloud);
		const lines = floorLines(floor);
		const across = lines.filter(([a, b]) => a[0] === b[0]).map(([a]) => a[0]);
		const deep = lines.filter(([a, b]) => a[2] === b[2]).map(([a]) => a[2]);
		expect(across.length + deep.length).toBe(lines.length);
		expect(across[0]).toBe(floor.x0);
		expect(across.at(-1)).toBe(floor.x1);
		expect(deep[0]).toBe(floor.z0);
		expect(deep.at(-1)).toBe(floor.z1);
		for (const v of [...across.slice(1, -1), ...deep.slice(1, -1)])
			expect(Math.abs(v / FLOOR_STEP - Math.round(v / FLOOR_STEP))).toBeLessThan(1e-9);
		// Every inner line keeps a third of a cell from the edges, and no cell is wider than one.
		for (const at of [across, deep])
			for (let n = 1; n < at.length; n += 1) {
				expect(at[n] - at[n - 1]).toBeGreaterThan(FLOOR_STEP / 3 - 1e-9);
				expect(at[n] - at[n - 1]).toBeLessThanOrEqual(FLOOR_STEP * (4 / 3) + 1e-9);
			}
		for (const [a, b] of lines) {
			expect(a[1]).toBe(floor.y);
			expect(b[1]).toBe(floor.y);
		}
		expect(shadowAt([0.3, 0.5, -0.2], floor)).toEqual([0.3, floor.y, -0.2]);
	});

	it('starts the 3D view with the whole floor and cloud on a wide and a narrow screen', () => {
		// The real layout's reach (148 posters): its footprint's four corners, its lowest poster,
		// and a top at the layout's ceiling of 1.
		const box = [
			[-0.83, 0, -0.71],
			[-0.83, 0, 0.73],
			[0.94, 0, -0.71],
			[0.94, 0, 0.73],
			[0, -0.72, 0],
			[0, 1, 0]
		].map((pos3) => ({ pos2: [0, 0], pos3 }));
		const floor = floorOf(box);
		const corners: [number, number, number][] = [
			[floor.x0, floor.y, floor.z0],
			[floor.x0, floor.y, floor.z1],
			[floor.x1, floor.y, floor.z0],
			[floor.x1, floor.y, floor.z1],
			...box.map((p) => p.pos3 as [number, number, number])
		];
		for (const view of [
			{ width: 1392, height: 640 },
			{ width: 358, height: 360 }
		])
			for (const w of corners) {
				const at = project(startCamera('3d'), view, w);
				expect(at.x).toBeGreaterThanOrEqual(0);
				expect(at.x).toBeLessThanOrEqual(view.width);
				expect(at.y).toBeGreaterThanOrEqual(0);
				expect(at.y).toBeLessThanOrEqual(view.height);
			}
	});

	it('switches from the 2D start to the 3D start, and back', () => {
		const to3 = switchView(startCamera('2d'), '3d', BOUNDS, null);
		expect(sameCamera(to3, startCamera('3d'))).toBe(true);
		expect(sameCamera(switchView(to3, '2d', BOUNDS, null), startCamera('2d'))).toBe(true);
	});

	it('shows the floor from above, fades it at level, and hides it from below and in 2D', () => {
		expect(floorAlpha(1, 0.3)).toBe(1);
		expect(floorAlpha(1, PITCH_LIMIT)).toBe(1);
		const level = floorAlpha(1, 0);
		expect(level).toBeGreaterThan(0);
		expect(level).toBeLessThan(0.2);
		expect(floorAlpha(1, -0.05)).toBe(0);
		expect(floorAlpha(1, -PITCH_LIMIT)).toBe(0);
		expect(floorAlpha(0, 0.3)).toBe(0);
		expect(floorAlpha(0.5, 0.3)).toBe(0.5);
		expect(shadowSquash(Math.PI / 2)).toBeCloseTo(1, 9);
		expect(shadowSquash(0)).toBeGreaterThan(0);
	});

	it('sways only in 3D, only with gain, and never changes the camera', () => {
		const quarter = SWAY_PERIOD_MS / 4;
		expect(swayOffset(1, quarter, 1)).toBeCloseTo(SWAY_AMPLITUDE, 9);
		expect(swayOffset(1, 3 * quarter, 1)).toBeCloseTo(-SWAY_AMPLITUDE, 9);
		expect(swayOffset(0, quarter, 1)).toBe(0); // 2D
		expect(swayOffset(1, quarter, 0)).toBe(0); // off, or reduced motion
		expect(swayOffset(0.5, quarter, 1)).toBeCloseTo(SWAY_AMPLITUDE / 2, 9);

		const cam = startCamera('3d');
		const before = { ...cam };
		const drawn = withSway(cam, 0.1);
		expect(drawn.yaw).toBeCloseTo(cam.yaw + 0.1, 12);
		expect(cam).toEqual(before);
		expect(cameraData(cam)).toEqual(cameraData(startCamera('3d')));
		expect(withSway(cam, 0)).toBe(cam);
	});

	it('steers in the swayed view and takes the sway back out', () => {
		const cam = { ...startCamera('3d'), zoom: 1.5 };
		const offset = 0.12;
		const sx = 600;
		const sy = 200;
		const next = steerSwayed(cam, offset, (c) => zoomAt(c, VIEW, sx, sy, 1.6, BOUNDS));
		// The point of the centre plane under the pointer in the drawn view stays under it.
		const drawnBefore = withSway(cam, offset);
		const s = 600 * 0.42 * drawnBefore.zoom;
		const b = { x: (sx - 450) / s, y: -(sy - 300) / s };
		const cyw = Math.cos(drawnBefore.yaw);
		const syw = Math.sin(drawnBefore.yaw);
		const cp = Math.cos(drawnBefore.pitch);
		const sp = Math.sin(drawnBefore.pitch);
		const world = [
			cam.cx + cyw * b.x + syw * sp * b.y,
			cam.cy + cp * b.y,
			cam.cz + syw * b.x - cyw * sp * b.y
		] as const;
		const after = project(withSway(next, offset), VIEW, world);
		expect(Math.abs(after.x - sx)).toBeLessThan(1);
		expect(Math.abs(after.y - sy)).toBeLessThan(1);
		// The stored camera's yaw is unswayed.
		expect(next.yaw).toBeCloseTo(cam.yaw, 12);
	});
});
