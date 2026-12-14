/** The taste map's colours, read from the theme's tokens in app.css. A canvas cannot read a
 *  CSS variable while it draws, so the page reads them once, and again when the theme
 *  changes. */
import { OUTCOMES } from '#lib/features/taste/evaluation.ts';
import type { Palette } from './colour';

export interface Ink {
	readonly background: string;
	readonly text: string;
	readonly muted: string;
	readonly faint: string;
	readonly ring: string;
	/** The 3D view's floor grid, and the shadows on it. */
	readonly floor: string;
	readonly shadow: string;
}

function read(style: CSSStyleDeclaration, name: string, fallback: string): string {
	return style.getPropertyValue(name).trim() || fallback;
}

export function readPalette(root: HTMLElement = document.documentElement): {
	palette: Palette;
	ink: Ink;
} {
	const style = getComputedStyle(root);
	const grey = read(style, '--map-other', '#7a7f8b');
	return {
		palette: {
			category: Array.from({ length: 8 }, (_, i) => read(style, `--map-cat-${i + 1}`, grey)),
			sequence: Array.from({ length: 5 }, (_, i) => read(style, `--map-seq-${i + 1}`, grey)),
			other: grey,
			landing: Object.fromEntries(OUTCOMES.map((o) => [o.key, read(style, o.token, grey)]))
		},
		ink: {
			background: read(style, '--panel', '#15171e'),
			text: read(style, '--text', '#e8e9ef'),
			muted: read(style, '--muted', '#9096a5'),
			faint: read(style, '--faint2', '#3f4452'),
			ring: read(style, '--gold', '#ffc24b'),
			floor: read(style, '--map-floor', '#2c3140'),
			shadow: read(style, '--map-shadow', '#3d4251')
		}
	};
}
