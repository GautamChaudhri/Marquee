<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import type { MapPoint } from '#lib/api/types.ts';
	import {
		between,
		boundsOf,
		cameraData,
		centreOn,
		clampCamera,
		focusZoom,
		move,
		pick,
		POSTER_WIDTH,
		project,
		scaleOf,
		startCamera,
		switchView,
		THUMB_MIN_PX,
		turn,
		worldAt,
		zoomAt,
		type Bounds,
		type Camera,
		type Hit
	} from './camera';
	import type { Colourised } from './colour';
	import type { Ink } from './palette';
	import { Thumbnails } from './thumbs';

	/** The taste map's canvas: it draws the points, and the owner steers it. The camera
	 *  moves only on a gesture, a key, or one of the page's calls below (the 2D/3D switch,
	 *  Reset view, Find a poster, a nearest poster); nothing else here moves it. It draws only
	 *  when something changed. */
	let {
		points,
		colours,
		lit,
		selected,
		ink,
		onSelect
	}: {
		points: readonly MapPoint[];
		colours: Colourised;
		/** The lit classes (indices into `colours.classes`), or null when all are lit. */
		lit: ReadonlySet<number> | null;
		selected: number | null;
		ink: Ink;
		onSelect: (exemplarId: number | null) => void;
	} = $props();

	const MOVE_MS = 400;
	const CLICK_SLOP = 4;
	const LABEL_MIN = 30;
	const KEY_PAN = 40;
	const KEY_TURN = 0.1;
	const KEY_ZOOM = 1.25;

	let wrapper: HTMLDivElement;
	let canvas: HTMLCanvasElement;
	let ctx: CanvasRenderingContext2D | null = null;
	let width = 0;
	let height = 0;
	let dpr = 1;
	let view: '2d' | '3d' = '2d';
	let bounds: Bounds = boundsOf([]);
	let camera: Camera = startCamera('2d');
	let tween: { from: Camera; to: Camera; start: number } | null = null;
	let hits: Hit[] = [];
	let hovered: number | null = null;
	let frame = 0;
	let reduced = false;
	const thumbs = new Thumbnails(() => request());
	/** Each drawn frame's time in ms, newest last (a test reads it). */
	const frameTimes: number[] = [];

	let order = new Int32Array(0);
	let sx = new Float32Array(0);
	let sy = new Float32Array(0);
	let depth = new Float32Array(0);
	let scale = new Float32Array(0);
	/** Each drawn poster's half width and half height on screen (0 when not drawn). */
	let halfW = new Float32Array(0);
	let halfH = new Float32Array(0);
	let fontFamily = 'sans-serif';

	const byId = $derived(new Map(points.map((p, i) => [p.exemplar_id, i])));

	function viewport() {
		return { width, height };
	}

	function request() {
		if (!frame && ctx) frame = requestAnimationFrame(draw);
	}

	/** End an animated move where it is, except that a switch between 2D and 3D is finished:
	 *  the scene is never left part-way between the two layouts. */
	function stopTween() {
		if (!tween) return;
		camera =
			tween.from.t !== tween.to.t
				? tween.to
				: between(tween.from, tween.to, (performance.now() - tween.start) / MOVE_MS);
		tween = null;
	}

	function goTo(to: Camera) {
		stopTween();
		if (reduced) {
			camera = to;
			tween = null;
		} else {
			tween = { from: camera, to, start: performance.now() };
		}
		request();
	}

	/** Apply a gesture: it cancels any animated move and takes effect at once. */
	function apply(next: Camera) {
		stopTween();
		camera = next;
		hovered = null;
		request();
	}

	function target(): Camera {
		return tween ? tween.to : camera;
	}

	// ── What the page calls ──────────────────────────────────────────────────────

	export function setView(next: '2d' | '3d') {
		if (next === view) return;
		view = next;
		const focus = selected !== null ? points[byId.get(selected) ?? -1] : undefined;
		goTo(switchView(target(), next, bounds, focus ?? null));
	}

	/** Where the map starts when the page opens on a stored view: no move to watch. */
	export function startAt(next: '2d' | '3d') {
		view = next;
		tween = null;
		bounds = boundsOf(points);
		camera = startCamera(next);
		request();
	}

	export function reset() {
		goTo(startCamera(view));
	}

	export function focus(exemplarId: number) {
		const index = byId.get(exemplarId);
		if (index === undefined) return;
		const p = points[index];
		const t = target().t;
		goTo(centreOn(target(), worldAt(p.pos2, p.pos3, t), bounds, focusZoom(viewport())));
	}

	// ── Drawing ─────────────────────────────────────────────────────────────────

	function ensureBuffers(n: number) {
		if (order.length === n) return;
		order = new Int32Array(n);
		sx = new Float32Array(n);
		sy = new Float32Array(n);
		depth = new Float32Array(n);
		scale = new Float32Array(n);
		halfW = new Float32Array(n);
		halfH = new Float32Array(n);
	}

	function disc(x: number, y: number, r: number, liked: boolean) {
		if (!ctx) return;
		ctx.beginPath();
		if (liked) {
			ctx.arc(x, y, r, 0, Math.PI * 2);
		} else {
			// A disliked poster is a diamond, so the shape says it without colour.
			const d = r * 1.3;
			ctx.moveTo(x, y - d);
			ctx.lineTo(x + d, y);
			ctx.lineTo(x, y + d);
			ctx.lineTo(x - d, y);
			ctx.closePath();
		}
	}

	function label(text: string, x: number, y: number, strong: boolean) {
		if (!ctx) return;
		const shown = text.length > 34 ? `${text.slice(0, 33)}…` : text;
		ctx.font = `${strong ? 600 : 400} 12px ${fontFamily}`;
		ctx.lineWidth = 3;
		ctx.strokeStyle = ink.background;
		ctx.globalAlpha = 1;
		ctx.strokeText(shown, x, y);
		ctx.fillStyle = strong ? ink.text : ink.muted;
		ctx.fillText(shown, x, y);
	}

	function draw() {
		frame = 0;
		if (!ctx || width === 0 || height === 0) return;
		const started = performance.now();
		if (tween) {
			const u = (started - tween.start) / MOVE_MS;
			camera = between(tween.from, tween.to, u);
			if (u >= 1) tween = null;
		}
		const cam = camera;
		const vp = viewport();
		const n = points.length;
		ensureBuffers(n);
		const s = scaleOf(cam, vp);
		for (let i = 0; i < n; i += 1) {
			const p = points[i];
			const at = project(cam, vp, worldAt(p.pos2, p.pos3, cam.t));
			sx[i] = at.x;
			sy[i] = at.y;
			depth[i] = at.depth;
			scale[i] = at.k;
			order[i] = i;
			halfW[i] = 0;
			halfH[i] = 0;
		}
		if (cam.t > 0) order.sort((a, b) => depth[a] - depth[b]);

		ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
		ctx.clearRect(0, 0, width, height);
		ctx.textBaseline = 'middle';
		thumbs.beginFrame();
		hits = [];
		const selectedIndex = selected !== null ? (byId.get(selected) ?? -1) : -1;
		const hoveredIndex = hovered !== null ? (byId.get(hovered) ?? -1) : -1;
		const margin = 60;
		const labelled: number[] = [];
		let thumbnailsDrawn = 0;

		for (let o = 0; o < n; o += 1) {
			const i = order[o];
			const x = sx[i];
			const y = sy[i];
			if (x < -margin || y < -margin || x > width + margin || y > height + margin) continue;
			const p = points[i];
			const klass = colours.classes[colours.classOf[i]];
			if (!klass) continue;
			const dimmed = lit !== null && !lit.has(colours.classOf[i]);
			const k = scale[i];
			const posterWidth = s * POSTER_WIDTH * k;
			// In 3D the far side fades a little, so nearer posters read stronger.
			const near = Math.max(0, Math.min(1, (depth[i] + 1.1) / 2.2));
			const alpha = dimmed ? 0.16 : 1 - cam.t * 0.55 * (1 - near);
			let drewThumb = false;
			if (!dimmed && posterWidth >= THUMB_MIN_PX) {
				const image = thumbs.get(
					p.exemplar_id,
					`${p.image_url}?width=160`,
					Math.hypot(x - width / 2, y - height / 2)
				);
				if (image) {
					const w = posterWidth;
					const h = w * 1.5;
					ctx.globalAlpha = alpha;
					ctx.drawImage(image, x - w / 2, y - h / 2, w, h);
					ctx.lineWidth = 2;
					ctx.strokeStyle = klass.colour;
					ctx.setLineDash(p.liked ? [] : [4, 3]);
					ctx.strokeRect(x - w / 2, y - h / 2, w, h);
					ctx.setLineDash([]);
					if (!p.liked) {
						ctx.fillStyle = klass.colour;
						disc(x + w / 2 - 6, y - h / 2 + 6, 4, false);
						ctx.fill();
					}
					hits.push({ index: i, x, y, radius: w / 2, halfHeight: h / 2 });
					halfW[i] = w / 2;
					halfH[i] = h / 2;
					drewThumb = true;
					thumbnailsDrawn += 1;
				}
			}
			if (!drewThumb) {
				const r = Math.max(3 * k, Math.min(9 * k, posterWidth * 0.5));
				ctx.globalAlpha = alpha;
				disc(x, y, r, p.liked);
				if (dimmed) {
					ctx.fillStyle = ink.faint;
					ctx.fill();
				} else if (klass.shape === 'ring') {
					ctx.lineWidth = 1.6;
					ctx.strokeStyle = klass.colour;
					ctx.stroke();
				} else {
					ctx.fillStyle = klass.colour;
					ctx.fill();
				}
				if (!dimmed) hits.push({ index: i, x, y, radius: r });
				halfW[i] = r;
				halfH[i] = 0;
			}
			if (!dimmed && posterWidth >= LABEL_MIN && i !== selectedIndex && i !== hoveredIndex)
				labelled.push(i);
		}

		// Titles: when zoomed in far enough, every on-screen poster's that fits beside the ones
		// already written; always the hovered one's and the selected one's.
		ctx.globalAlpha = 1;
		const taken: [number, number, number, number][] = [];
		const box = (i: number): [number, number, number, number] => [
			sx[i] + (halfW[i] || 6) + 6,
			sy[i] - 8,
			220,
			16
		];
		const free = (b: [number, number, number, number]) =>
			!taken.some(
				(t) => b[0] < t[0] + t[2] && t[0] < b[0] + b[2] && b[1] < t[1] + t[3] && t[1] < b[1] + b[3]
			);
		for (const i of [selectedIndex, hoveredIndex]) {
			if (i < 0) continue;
			const b = box(i);
			taken.push(b);
		}
		for (const i of labelled.slice(-300).reverse()) {
			const b = box(i);
			if (!free(b)) continue;
			taken.push(b);
			label(points[i].title, b[0], sy[i], false);
		}
		if (selectedIndex >= 0) {
			const x = sx[selectedIndex];
			const y = sy[selectedIndex];
			const w = halfW[selectedIndex] || 5;
			const h = halfH[selectedIndex];
			ctx.lineWidth = 2.5;
			ctx.strokeStyle = ink.ring;
			ctx.beginPath();
			if (h > 0) ctx.rect(x - w - 4, y - h - 4, w * 2 + 8, h * 2 + 8);
			else ctx.arc(x, y, w + 5, 0, Math.PI * 2);
			ctx.stroke();
			label(points[selectedIndex].title, box(selectedIndex)[0], y, true);
		}
		if (hoveredIndex >= 0 && hoveredIndex !== selectedIndex) {
			label(points[hoveredIndex].title, box(hoveredIndex)[0], sy[hoveredIndex], true);
		}
		thumbs.endFrame();

		wrapper.dataset.camera = JSON.stringify(cameraData(camera));
		wrapper.dataset.view = view;
		wrapper.dataset.thumbnails = String(thumbnailsDrawn);
		wrapper.dataset.drawn = String(Number(wrapper.dataset.drawn ?? 0) + 1);
		frameTimes.push(performance.now() - started);
		if (frameTimes.length > 600) frameTimes.splice(0, frameTimes.length - 600);
		if (tween) request();
	}

	// ── Steering ────────────────────────────────────────────────────────────────

	// Bookkeeping for the pointers that are down; nothing renders from it.
	// eslint-disable-next-line svelte/prefer-svelte-reactivity
	const pointers = new Map<number, { x: number; y: number }>();
	let press: {
		x0: number;
		y0: number;
		x: number;
		y: number;
		moved: boolean;
		pan: boolean;
	} | null = null;
	let pinch: { distance: number; x: number; y: number } | null = null;
	let lastTap: { at: number; x: number; y: number } | null = null;

	function local(e: { clientX: number; clientY: number }) {
		const rect = canvas.getBoundingClientRect();
		return { x: e.clientX - rect.left, y: e.clientY - rect.top };
	}

	function pinchOf() {
		const [a, b] = [...pointers.values()];
		return { distance: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
	}

	function onPointerDown(e: PointerEvent) {
		canvas.focus({ preventScroll: true });
		canvas.setPointerCapture(e.pointerId);
		const at = local(e);
		pointers.set(e.pointerId, at);
		if (pointers.size === 1) {
			const turning = target().t >= 0.5 && !e.shiftKey && e.button !== 2;
			press = { x0: at.x, y0: at.y, x: at.x, y: at.y, moved: false, pan: !turning };
			pinch = null;
		} else if (pointers.size === 2) {
			// Two fingers: pinch to zoom, drag to move; never a click.
			if (press) press.moved = true;
			pinch = pinchOf();
		}
	}

	function onPointerMove(e: PointerEvent) {
		const at = local(e);
		if (pointers.has(e.pointerId)) {
			pointers.set(e.pointerId, at);
			if (pointers.size >= 2 && pinch) {
				const now = pinchOf();
				let next = zoomAt(camera, viewport(), now.x, now.y, now.distance / pinch.distance, bounds);
				next = move(next, viewport(), now.x - pinch.x, now.y - pinch.y, bounds);
				pinch = now;
				apply(next);
				return;
			}
			if (!press) return;
			if (!press.moved && Math.hypot(at.x - press.x0, at.y - press.y0) < CLICK_SLOP) return;
			const dx = at.x - press.x;
			const dy = at.y - press.y;
			press.moved = true;
			press.x = at.x;
			press.y = at.y;
			stopTween();
			apply(press.pan ? move(camera, viewport(), dx, dy, bounds) : turn(camera, dx, dy));
			return;
		}
		const found = pick(hits, at.x, at.y);
		const id = found === null ? null : points[found].exemplar_id;
		if (id !== hovered) {
			hovered = id;
			canvas.style.cursor = id === null ? 'grab' : 'pointer';
			request();
		}
	}

	function onPointerUp(e: PointerEvent) {
		const at = local(e);
		pointers.delete(e.pointerId);
		if (pointers.size < 2) pinch = null;
		if (pointers.size > 0) return;
		const wasClick = press !== null && !press.moved;
		press = null;
		if (!wasClick) return;
		const found = pick(hits, at.x, at.y);
		const id = found === null ? null : points[found].exemplar_id;
		if (e.pointerType === 'touch') {
			const now = performance.now();
			if (
				id !== null &&
				lastTap &&
				now - lastTap.at < 320 &&
				Math.hypot(at.x - lastTap.x, at.y - lastTap.y) < 24
			) {
				lastTap = null;
				onSelect(id);
				focus(id);
				return;
			}
			lastTap = { at: now, x: at.x, y: at.y };
		}
		onSelect(id);
	}

	function onPointerCancel(e: PointerEvent) {
		pointers.delete(e.pointerId);
		press = null;
		pinch = null;
	}

	function onDoubleClick(e: MouseEvent) {
		const at = local(e);
		const found = pick(hits, at.x, at.y);
		if (found === null) return;
		const id = points[found].exemplar_id;
		onSelect(id);
		focus(id);
	}

	function onWheel(e: WheelEvent) {
		e.preventDefault();
		const at = local(e);
		const lines = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? height : 1;
		const factor = Math.exp(-e.deltaY * lines * 0.0015);
		apply(zoomAt(target(), viewport(), at.x, at.y, factor, bounds));
	}

	function onKey(e: KeyboardEvent) {
		const vp = viewport();
		const cam = target();
		const turning = cam.t >= 0.5 && !e.shiftKey;
		let next: Camera | null = null;
		const arrows: Record<string, [number, number]> = {
			ArrowLeft: [-1, 0],
			ArrowRight: [1, 0],
			ArrowUp: [0, -1],
			ArrowDown: [0, 1]
		};
		if (e.key in arrows) {
			const [ax, ay] = arrows[e.key];
			next = turning
				? turn(cam, (ax * KEY_TURN) / 0.008, (ay * KEY_TURN) / 0.008)
				: move(cam, vp, -ax * KEY_PAN, -ay * KEY_PAN, bounds);
		} else if (e.key === '+' || e.key === '=') {
			next = zoomAt(cam, vp, width / 2, height / 2, KEY_ZOOM, bounds);
		} else if (e.key === '-' || e.key === '_') {
			next = zoomAt(cam, vp, width / 2, height / 2, 1 / KEY_ZOOM, bounds);
		} else if (e.key === '0') {
			e.preventDefault();
			reset();
			return;
		} else if (e.key === 'Escape') {
			if (selected !== null) {
				e.preventDefault();
				onSelect(null);
			}
			return;
		}
		if (next) {
			e.preventDefault();
			apply(clampCamera(next, bounds));
		}
	}

	// ── Size, data, and theme ──────────────────────────────────────────────────

	function fit() {
		// The canvas's own box (inside the wrapper's border): pointer positions are read
		// against it too.
		const rect = canvas.getBoundingClientRect();
		width = rect.width;
		height = rect.height;
		dpr = window.devicePixelRatio || 1;
		canvas.width = Math.max(1, Math.round(width * dpr));
		canvas.height = Math.max(1, Math.round(height * dpr));
		request();
	}

	$effect(() => {
		// A new map keeps the camera: only the box it may move in changes.
		bounds = boundsOf(points);
		void colours;
		void lit;
		void selected;
		void ink;
		request();
	});

	let observer: ResizeObserver | null = null;
	let motion: MediaQueryList | null = null;
	const onMotion = () => (reduced = motion?.matches ?? false);

	onMount(() => {
		ctx = canvas.getContext('2d');
		fontFamily = getComputedStyle(canvas).fontFamily || 'sans-serif';
		motion = window.matchMedia('(prefers-reduced-motion: reduce)');
		onMotion();
		motion.addEventListener('change', onMotion);
		(wrapper as HTMLDivElement & { frameTimes?: number[] }).frameTimes = frameTimes;
		canvas.addEventListener('wheel', onWheel, { passive: false });
		observer = new ResizeObserver(fit);
		observer.observe(wrapper);
		fit();
	});

	onDestroy(() => {
		if (frame) cancelAnimationFrame(frame);
		observer?.disconnect();
		motion?.removeEventListener('change', onMotion);
		canvas?.removeEventListener('wheel', onWheel);
	});
</script>

<div
	class="wrap"
	bind:this={wrapper}
	data-testid="map-canvas"
	data-selected={selected ?? ''}
	data-points={points.length}
>
	<canvas
		bind:this={canvas}
		tabindex="0"
		aria-label="Taste map of {points.length} posters. Drag to move or turn, scroll to zoom, arrow
		keys to move or turn, plus and minus to zoom, 0 to reset, Escape to clear the selection."
		onpointerdown={onPointerDown}
		onpointermove={onPointerMove}
		onpointerup={onPointerUp}
		onpointercancel={onPointerCancel}
		onpointerleave={() => {
			if (!press && hovered !== null) {
				hovered = null;
				request();
			}
		}}
		ondblclick={onDoubleClick}
		oncontextmenu={(e) => e.preventDefault()}
		onkeydown={onKey}
	></canvas>
</div>

<style>
	.wrap {
		position: relative;
		width: 100%;
		height: 100%;
		min-height: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
		overflow: hidden;
	}
	canvas {
		display: block;
		width: 100%;
		height: 100%;
		touch-action: none;
		cursor: grab;
	}
	canvas:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
</style>
