/** The taste map's camera: plain data and pure functions, no DOM.
 *
 *  One camera for both views. `t` runs from 0 (the 2D layout, face-on, no perspective) to 1
 *  (the 3D layout, with perspective); in between, every poster is on its way from one to the
 *  other. The camera turns about its centre (`cx`, `cy`, `cz`): left and right spin about the
 *  vertical axis (`yaw`), up and down tilt (`pitch`), and the tilt stops short of the poles,
 *  so up stays up. `zoom` scales the scene about the centre of the screen.
 *
 *  Nothing here moves the camera by itself: each function returns a new camera, and the
 *  canvas may draw it with a sway added (`withSway`), a turn that never reaches the camera
 *  object, so Reset view and every reading of the camera see none. Otherwise, the
 *  canvas applies it only on the owner's gesture or a button that says so. */

export type Vec3 = readonly [number, number, number];

export interface Camera {
	readonly t: number;
	readonly yaw: number;
	readonly pitch: number;
	readonly zoom: number;
	readonly cx: number;
	readonly cy: number;
	readonly cz: number;
}

export interface Viewport {
	readonly width: number;
	readonly height: number;
}

export interface Bounds {
	readonly min: Vec3;
	readonly max: Vec3;
}

export interface Projected {
	/** Screen position in CSS pixels. */
	readonly x: number;
	readonly y: number;
	/** Toward the viewer is positive; 0 is the plane through the camera's centre. */
	readonly depth: number;
	/** Perspective scale: 1 on the centre plane, larger nearer the viewer; always 1 in 2D. */
	readonly k: number;
}

export const ZOOM_MIN = 0.6;
export const ZOOM_MAX = 30;
export const PITCH_LIMIT = 1.45;
export const TURN_PER_PIXEL = 0.008;
/** How far (in world units) the eye is from the centre plane at t = 1. */
export const EYE = 2.35;
/** Depth is clamped this far toward the eye, so a poster never blows up past it. */
const NEAREST = EYE - 0.6;
/** The share of the shorter side of the screen that a world unit fills at zoom 1. */
const FILL = 0.42;
/** The centre may leave the cloud's box by this share of the box's size, no more. */
const SLACK = 0.2;
/** The zoom a double-click or a find moves to, at least (more on a small map: `focusZoom`). */
export const FOCUS_ZOOM = 4;
/** A poster's width in world units: at zoom 1 on a 600 px map it is about 5 px wide. */
export const POSTER_WIDTH = 0.03;
/** A poster is drawn as its thumbnail once it is at least this wide on screen. */
export const THUMB_MIN_PX = 18;
/** Centring on a poster zooms this much past the thumbnail's threshold, so it shows. */
const FOCUS_MARGIN = 1.15;

const START_YAW = 0.6;
const START_PITCH = 0.3;
/** The 3D view starts further out and a little lower than the 2D view, so the whole cloud and
 *  the floor under it fit on the screen (both layouts reach at most 1 from the origin, and
 *  the floor's near corner comes closest to the eye). */
const START_ZOOM_3D = 0.75;
const START_CY_3D = -0.2;

/** Where the 2D view and the 3D view start: face-on on the origin at zoom 1, or turned a
 *  little and framed so the floor shows whole. Reset view returns exactly here. */
export function startCamera(view: '2d' | '3d'): Camera {
	const three = view === '3d';
	return {
		t: three ? 1 : 0,
		yaw: three ? START_YAW : 0,
		pitch: three ? START_PITCH : 0,
		zoom: three ? START_ZOOM_3D : 1,
		cx: 0,
		cy: three ? START_CY_3D : 0,
		cz: 0
	};
}

export function centreOf(bounds: Bounds): Vec3 {
	return [
		(bounds.min[0] + bounds.max[0]) / 2,
		(bounds.min[1] + bounds.max[1]) / 2,
		(bounds.min[2] + bounds.max[2]) / 2
	];
}

/** The box around both layouts: every 2D position (on the plane z = 0) and every 3D one. */
export function boundsOf(
	points: readonly { pos2: readonly number[]; pos3: readonly number[] }[]
): Bounds {
	if (points.length === 0) return { min: [-1, -1, -1], max: [1, 1, 1] };
	const min = [Infinity, Infinity, 0];
	const max = [-Infinity, -Infinity, 0];
	for (const p of points) {
		for (const [x, y, z] of [[p.pos2[0], p.pos2[1], 0], p.pos3]) {
			if (x < min[0]) min[0] = x;
			if (y < min[1]) min[1] = y;
			if (z < min[2]) min[2] = z;
			if (x > max[0]) max[0] = x;
			if (y > max[1]) max[1] = y;
			if (z > max[2]) max[2] = z;
		}
	}
	return { min: [min[0], min[1], min[2]], max: [max[0], max[1], max[2]] };
}

/** A poster's place in the scene at `t`: on its way from its 2D place to its 3D place. */
export function worldAt(pos2: readonly number[], pos3: readonly number[], t: number): Vec3 {
	return [
		pos2[0] + (pos3[0] - pos2[0]) * t,
		pos2[1] + (pos3[1] - pos2[1]) * t,
		pos3[2] * t + 0 // never -0
	];
}

/** The camera's right, up, and toward-the-viewer directions in the world. */
export function basis(cam: Camera): { r: Vec3; u: Vec3; f: Vec3 } {
	const cy = Math.cos(cam.yaw);
	const sy = Math.sin(cam.yaw);
	const cp = Math.cos(cam.pitch);
	const sp = Math.sin(cam.pitch);
	return {
		r: [cy, 0, sy],
		u: [sy * sp, cp, -cy * sp],
		f: [-sy * cp, sp, cy * cp]
	};
}

/** Pixels per world unit on the centre plane. */
export function scaleOf(cam: Camera, view: Viewport): number {
	return Math.min(view.width, view.height) * FILL * cam.zoom;
}

/** Where a point of the world lands on the screen. Perspective grows with `t`. */
export function project(cam: Camera, view: Viewport, world: Vec3): Projected {
	const b = basis(cam);
	const vx = world[0] - cam.cx;
	const vy = world[1] - cam.cy;
	const vz = world[2] - cam.cz;
	const x = vx * b.r[0] + vy * b.r[1] + vz * b.r[2];
	const y = vx * b.u[0] + vy * b.u[1] + vz * b.u[2];
	const depth = vx * b.f[0] + vy * b.f[1] + vz * b.f[2];
	const clamped = Math.max(-NEAREST, Math.min(NEAREST, depth));
	const k = 1 + cam.t * (EYE / (EYE - clamped) - 1);
	const s = scaleOf(cam, view);
	return { x: view.width / 2 + s * x * k, y: view.height / 2 - s * y * k, depth, k };
}

/** The point of the centre plane under a screen position (exact wherever k = 1, which is
 *  every point in 2D and the centre plane in 3D). */
export function unprojectOnCentrePlane(cam: Camera, view: Viewport, sx: number, sy: number): Vec3 {
	const b = basis(cam);
	const s = scaleOf(cam, view);
	const x = (sx - view.width / 2) / s;
	const y = -(sy - view.height / 2) / s;
	return [
		cam.cx + b.r[0] * x + b.u[0] * y,
		cam.cy + b.r[1] * x + b.u[1] * y,
		cam.cz + b.r[2] * x + b.u[2] * y
	];
}

/** The centre kept inside the cloud's box, give or take a fifth of its size, and the zoom
 *  between its floor and its ceiling: whatever happens, the cloud is never lost. */
export function clampCamera(cam: Camera, bounds: Bounds): Camera {
	const lim = (v: number, axis: 0 | 1 | 2) => {
		const size = Math.max(bounds.max[axis] - bounds.min[axis], 1e-6);
		return Math.max(bounds.min[axis] - size * SLACK, Math.min(bounds.max[axis] + size * SLACK, v));
	};
	return {
		...cam,
		zoom: Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, cam.zoom)),
		pitch: Math.max(-PITCH_LIMIT, Math.min(PITCH_LIMIT, cam.pitch)),
		cx: lim(cam.cx, 0),
		cy: lim(cam.cy, 1),
		cz: lim(cam.cz, 2)
	};
}

/** Slide the scene with the pointer: what was under it stays under it. */
export function move(cam: Camera, view: Viewport, dx: number, dy: number, bounds: Bounds): Camera {
	const b = basis(cam);
	const s = scaleOf(cam, view);
	return clampCamera(
		{
			...cam,
			cx: cam.cx - (b.r[0] * dx) / s + (b.u[0] * dy) / s,
			cy: cam.cy - (b.r[1] * dx) / s + (b.u[1] * dy) / s,
			cz: cam.cz - (b.r[2] * dx) / s + (b.u[2] * dy) / s
		},
		bounds
	);
}

/** Turn about the centre: left and right spin, up and down tilt, never past the poles. */
export function turn(cam: Camera, dx: number, dy: number): Camera {
	return {
		...cam,
		yaw: cam.yaw + dx * TURN_PER_PIXEL,
		pitch: Math.max(-PITCH_LIMIT, Math.min(PITCH_LIMIT, cam.pitch + dy * TURN_PER_PIXEL))
	};
}

/** Zoom by `factor` about a screen point: the point of the centre plane under it stays put
 *  (unless the zoom's floor or ceiling, or the box, stops it). */
export function zoomAt(
	cam: Camera,
	view: Viewport,
	sx: number,
	sy: number,
	factor: number,
	bounds: Bounds
): Camera {
	const zoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, cam.zoom * factor));
	if (zoom === cam.zoom) return cam;
	const under = unprojectOnCentrePlane(cam, view, sx, sy);
	const keep = cam.zoom / zoom;
	return clampCamera(
		{
			...cam,
			zoom,
			cx: under[0] + (cam.cx - under[0]) * keep,
			cy: under[1] + (cam.cy - under[1]) * keep,
			cz: under[2] + (cam.cz - under[2]) * keep
		},
		bounds
	);
}

/** The zoom that centring on a poster moves to at least: `FOCUS_ZOOM`, or more on a map too
 *  small for that to draw a poster on the centre plane as its thumbnail. */
export function focusZoom(view: Viewport): number {
	const side = Math.min(view.width, view.height);
	if (!(side > 0)) return FOCUS_ZOOM;
	const thumb = (THUMB_MIN_PX * FOCUS_MARGIN) / (side * FILL * POSTER_WIDTH);
	return Math.min(ZOOM_MAX, Math.max(FOCUS_ZOOM, thumb));
}

/** Centred on a point of the world, zoomed in to at least `zoom` (see `focusZoom`). */
export function centreOn(cam: Camera, world: Vec3, bounds: Bounds, zoom = FOCUS_ZOOM): Camera {
	return clampCamera(
		{ ...cam, cx: world[0], cy: world[1], cz: world[2], zoom: Math.max(cam.zoom, zoom) },
		bounds
	);
}

/** The camera for the other view, keeping the zoom relative to each view's start (so one
 *  start leads to the other); centred on the selected poster's place in that view when there
 *  is one, else where that view starts. */
export function switchView(
	cam: Camera,
	view: '2d' | '3d',
	bounds: Bounds,
	focus: { pos2: readonly number[]; pos3: readonly number[] } | null
): Camera {
	const start = startCamera(view);
	const from = startCamera(view === '3d' ? '2d' : '3d');
	const zoom = (cam.zoom * start.zoom) / from.zoom;
	const centre = focus ? worldAt(focus.pos2, focus.pos3, start.t) : [start.cx, start.cy, start.cz];
	return clampCamera({ ...start, zoom, cx: centre[0], cy: centre[1], cz: centre[2] }, bounds);
}

const ease = (u: number) => (u < 0.5 ? 4 * u * u * u : 1 - (-2 * u + 2) ** 3 / 2);

/** A step from `from` toward `to`; `u` runs 0 to 1 over the move, and at 1 it is `to`
 *  exactly. Zoom moves geometrically, everything else in a straight line. */
export function between(from: Camera, to: Camera, u: number): Camera {
	if (u >= 1) return to;
	if (u <= 0) return from;
	const e = ease(u);
	const mix = (a: number, b: number) => a + (b - a) * e;
	return {
		t: mix(from.t, to.t),
		yaw: mix(from.yaw, to.yaw),
		pitch: mix(from.pitch, to.pitch),
		zoom: from.zoom * (to.zoom / from.zoom) ** e,
		cx: mix(from.cx, to.cx),
		cy: mix(from.cy, to.cy),
		cz: mix(from.cz, to.cz)
	};
}

/** How far the farthest posters fade in 3D: no lower than this, so the darker colours stay
 *  clear of the panel; size carries the rest of the depth. */
export const FAR_ALPHA = 0.65;

/** A poster's opacity at this depth: 1 in 2D and on the near side, fading toward the far
 *  side of the cloud as the view turns 3D, never under `FAR_ALPHA`. */
export function depthAlpha(t: number, depth: number): number {
	const near = Math.max(0, Math.min(1, (depth + 1.1) / 2.2));
	return 1 - t * (1 - FAR_ALPHA) * (1 - near);
}

export function sameCamera(a: Camera, b: Camera): boolean {
	return (
		a.t === b.t &&
		a.yaw === b.yaw &&
		a.pitch === b.pitch &&
		a.zoom === b.zoom &&
		a.cx === b.cx &&
		a.cy === b.cy &&
		a.cz === b.cz
	);
}

/** The camera as rounded plain data, for a test to read off the page. */
export function cameraData(cam: Camera): Record<keyof Camera, number> {
	const r = (v: number) => Math.round(v * 10_000) / 10_000;
	return {
		t: r(cam.t),
		yaw: r(cam.yaw),
		pitch: r(cam.pitch),
		zoom: r(cam.zoom),
		cx: r(cam.cx),
		cy: r(cam.cy),
		cz: r(cam.cz)
	};
}

export interface Hit {
	readonly index: number;
	readonly x: number;
	readonly y: number;
	/** A disc's radius; for a thumbnail, half its width. */
	readonly radius: number;
	/** A thumbnail's half height; absent for a disc. */
	readonly halfHeight?: number;
}

/** The front-most poster under a screen position: hits are drawn far to near, so the last
 *  one that covers the position wins. A disc is hit within its radius (at least 9 px), a
 *  thumbnail anywhere on it. */
export function pick(hits: readonly Hit[], sx: number, sy: number): number | null {
	for (let n = hits.length - 1; n >= 0; n -= 1) {
		const h = hits[n];
		if (h.halfHeight !== undefined) {
			if (Math.abs(h.x - sx) <= h.radius && Math.abs(h.y - sy) <= h.halfHeight) return h.index;
			continue;
		}
		const reach = Math.max(h.radius + 3, 9);
		if ((h.x - sx) ** 2 + (h.y - sy) ** 2 <= reach * reach) return h.index;
	}
	return null;
}

// ── Depth cues for the 3D view ─────────────────────────────────────────────────

/** How far below the 3D layout's lowest poster the floor lies, in world units. */
export const FLOOR_GAP = 0.08;
/** The floor reaches this far past the cloud's footprint on each side. */
const FLOOR_MARGIN = 0.06;
/** The floor grid's cell, in world units. */
export const FLOOR_STEP = 0.25;
/** The sway: how far the view rocks each way (radians, about 9 degrees), and one cycle. */
export const SWAY_AMPLITUDE = 0.16;
export const SWAY_PERIOD_MS = 9_000;

export interface Floor {
	readonly y: number;
	readonly x0: number;
	readonly x1: number;
	readonly z0: number;
	readonly z1: number;
}

/** The floor under the 3D layout: just below its lowest poster, as wide and deep as the
 *  cloud's footprint and a small margin, so it reads as the cloud's own floor. */
export function floorOf(points: readonly { pos3: readonly number[] }[]): Floor {
	if (points.length === 0) return { y: -1, x0: -1, x1: 1, z0: -1, z1: 1 };
	let y = Infinity;
	let x0 = Infinity;
	let x1 = -Infinity;
	let z0 = Infinity;
	let z1 = -Infinity;
	for (const p of points) {
		y = Math.min(y, p.pos3[1]);
		x0 = Math.min(x0, p.pos3[0]);
		x1 = Math.max(x1, p.pos3[0]);
		z0 = Math.min(z0, p.pos3[2]);
		z1 = Math.max(z1, p.pos3[2]);
	}
	return {
		y: y - FLOOR_GAP,
		x0: x0 - FLOOR_MARGIN,
		x1: x1 + FLOOR_MARGIN,
		z0: z0 - FLOOR_MARGIN,
		z1: z1 + FLOOR_MARGIN
	};
}

/** The floor grid's lines, as pairs of world points: its two edges each way, and a line at
 *  every multiple of `FLOOR_STEP` between them (so the grid keeps its place in the world). */
export function floorLines(floor: Floor): [Vec3, Vec3][] {
	const lines: [Vec3, Vec3][] = [];
	const steps = (a: number, b: number) => {
		const at = [a];
		// A line closer to an edge than a third of a cell would only crowd it.
		const gap = FLOOR_STEP / 3;
		for (let k = Math.ceil((a + gap) / FLOOR_STEP); k * FLOOR_STEP <= b - gap; k += 1)
			at.push(k * FLOOR_STEP);
		at.push(b);
		return at;
	};
	for (const x of steps(floor.x0, floor.x1))
		lines.push([
			[x, floor.y, floor.z0],
			[x, floor.y, floor.z1]
		]);
	for (const z of steps(floor.z0, floor.z1))
		lines.push([
			[floor.x0, floor.y, z],
			[floor.x1, floor.y, z]
		]);
	return lines;
}

/** How strongly the floor, its shadows, and the drop lines show: fully in 3D seen from above,
 *  fading out as the tilt passes level, and not at all from underneath or in 2D. */
export function floorAlpha(t: number, pitch: number): number {
	const u = Math.max(0, Math.min(1, (pitch + 0.02) / 0.24));
	return t * u * u * (3 - 2 * u);
}

/** How much a shadow (a disc lying on the floor) is squashed by the tilt: 1 seen from straight
 *  above, flatter toward level, never a line. */
export function shadowSquash(pitch: number): number {
	return Math.max(0.15, Math.abs(Math.sin(pitch)));
}

/** Where a poster's shadow lies: straight below it, on the floor. */
export function shadowAt(world: Vec3, floor: Floor): Vec3 {
	return [world[0], floor.y, world[2]];
}

/** The sway's turn at this point of its cycle, in radians: none in 2D (`t` 0), growing with
 *  `t` toward 3D, scaled by `gain` (0 when the sway is off or the system asks for reduced
 *  motion). `phaseMs` is the sway's own clock, which stops while the owner steers. */
export function swayOffset(t: number, phaseMs: number, gain: number): number {
	if (t <= 0 || gain <= 0) return 0;
	return t * gain * SWAY_AMPLITUDE * Math.sin((2 * Math.PI * phaseMs) / SWAY_PERIOD_MS);
}

/** The camera as drawn with a sway: a new camera turned by `offset`; the one given is never
 *  changed. */
export function withSway(cam: Camera, offset: number): Camera {
	return offset === 0 ? cam : { ...cam, yaw: cam.yaw + offset };
}

/** A gesture applied in the swayed view, so what is under the pointer is what the drawn view
 *  shows; the sway is taken back out of the camera it returns. */
export function steerSwayed(cam: Camera, offset: number, gesture: (c: Camera) => Camera): Camera {
	if (offset === 0) return gesture(cam);
	const next = gesture(withSway(cam, offset));
	return { ...next, yaw: next.yaw - offset };
}
