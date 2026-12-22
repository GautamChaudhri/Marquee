import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/** Small text must have a contrast of at least 4.5:1 with every surface it is drawn on. */
const css = readFileSync(new URL('../app.css', import.meta.url), 'utf8');

type Rgb = [number, number, number];

function tokens(block: string): Record<string, string> {
	return Object.fromEntries(
		[...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]])
	);
}

function percents(block: string): Record<string, number> {
	return Object.fromEntries(
		[...block.matchAll(/--([\w-]+):\s*([\d.]+)%;/g)].map((m) => [m[1], Number(m[2]) / 100])
	);
}

function rgb(hex: string): Rgb {
	return [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as Rgb;
}

/** `share` of `over` mixed into `under`, as `color-mix(in srgb, …)` does it. */
function mix(over: Rgb, under: Rgb, share: number): Rgb {
	return over.map((c, i) => c * share + under[i] * (1 - share)) as Rgb;
}

function luminance(colour: Rgb): number {
	const [r, g, b] = colour.map((value) => {
		const c = value / 255;
		return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: Rgb, b: Rgb): number {
	const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
	return (light + 0.05) / (dark + 0.05);
}

const split = css.indexOf("[data-theme='light'] {");
const darkBlock = css.slice(0, split);
const lightBlock = css.slice(split, css.indexOf('}', split));
const themes = {
	dark: { hex: tokens(darkBlock), share: percents(darkBlock) },
	light: { hex: tokens(lightBlock), share: { ...percents(darkBlock), ...percents(lightBlock) } }
};

describe.each(Object.entries(themes))('the %s theme', (name, { hex, share }) => {
	const colour = (token: string) => rgb(hex[token]);

	it.each(['text', 'muted', 'faint'])('draws --%s at 4.5:1 or better on every surface', (text) => {
		for (const surface of ['ink', 'ink2', 'panel', 'panel2']) {
			expect(contrast(colour(text), colour(surface)), `on --${surface}`).toBeGreaterThanOrEqual(
				4.5
			);
		}
	});

	it('draws the selected look, solid gold, at 4.5:1 or better', () => {
		expect(contrast(colour('on-gold'), colour('gold'))).toBeGreaterThanOrEqual(4.5);
	});

	it('draws the main button at 4.5:1 or better at both ends of its gradient', () => {
		const ends: Rgb[] =
			name === 'dark'
				? [colour('gold'), colour('gold-deep')]
				: [mix(colour('gold'), [255, 255, 255], 0.84), colour('gold')];
		for (const end of ends) {
			expect(contrast(colour('on-gold'), end)).toBeGreaterThanOrEqual(4.5);
		}
	});

	it("draws a tab's count at 4.5:1 or better on its tint", () => {
		const fill = share['count-fill'];
		expect(
			contrast(colour('on-gold'), mix(colour('on-gold'), colour('gold'), fill))
		).toBeGreaterThanOrEqual(4.5);
		for (const surface of ['ink', 'panel']) {
			expect(
				contrast(colour('muted'), mix(colour('muted'), colour(surface), fill)),
				`on --${surface}`
			).toBeGreaterThanOrEqual(4.5);
		}
	});

	it.each([
		['good', 'good'],
		['warn', 'warn-copy'],
		['low', 'low'],
		['bad', 'bad'],
		['info', 'info'],
		['purple', 'purple'],
		['gold', 'gold-copy']
	])('draws the %s tone at 4.5:1 or better on its toned surface', (tone, text) => {
		for (const strength of ['tone-fill', 'tone-fill-hover']) {
			// Only a danger button is toned and pressed.
			if (strength === 'tone-fill-hover' && tone !== 'bad') continue;
			const surface = mix(colour(tone), colour('panel'), share[strength]);
			expect(contrast(colour(text), surface), strength).toBeGreaterThanOrEqual(4.5);
		}
	});

	it.each(['good', 'warn', 'low', 'bad', 'info', 'purple', 'gold'])(
		'draws the words on a filled --%s at 4.5:1 or better',
		(tone) => {
			expect(contrast(colour(`on-${tone}`), colour(tone))).toBeGreaterThanOrEqual(4.5);
		}
	);

	it('draws text on the soft gold at 4.5:1 or better', () => {
		const soft = name === 'dark' ? 0.14 : 0.13;
		for (const surface of ['ink', 'ink2', 'panel']) {
			expect(
				contrast(colour('text'), mix(colour('gold'), colour(surface), soft)),
				`on --${surface}`
			).toBeGreaterThanOrEqual(4.5);
		}
	});
});
