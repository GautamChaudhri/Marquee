import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/** Small text must have a contrast of at least 4.5:1 with every surface it is drawn on. */
const css = readFileSync(new URL('../app.css', import.meta.url), 'utf8');

function tokens(block: string): Record<string, string> {
	return Object.fromEntries(
		[...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]])
	);
}

function luminance(hex: string): number {
	const [r, g, b] = [1, 3, 5].map((at) => {
		const c = parseInt(hex.slice(at, at + 2), 16) / 255;
		return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
	const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
	return (light + 0.05) / (dark + 0.05);
}

const split = css.indexOf("[data-theme='light'] {");
const themes = {
	dark: tokens(css.slice(0, split)),
	light: tokens(css.slice(split, css.indexOf('}', split)))
};

describe.each(Object.entries(themes))('the %s theme', (_, theme) => {
	it.each(['text', 'muted', 'faint'])('draws --%s at 4.5:1 or better on every surface', (text) => {
		for (const surface of ['ink', 'ink2', 'panel', 'panel2']) {
			expect(contrast(theme[text], theme[surface]), `on --${surface}`).toBeGreaterThanOrEqual(4.5);
		}
	});
});
