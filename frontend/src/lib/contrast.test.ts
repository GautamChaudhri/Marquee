import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/** Small text must have a contrast of at least 4.5:1 with every surface it is drawn on, and the
 *  focus ring 3:1. Every colour and every strength is read from app.css. */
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

/** The value of a token as it is written. */
function raw(block: string, token: string): string {
	const value = new RegExp(`--${token}:\\s*([^;]+);`).exec(block)?.[1];
	if (value === undefined) throw new Error(`app.css has no --${token} here`);
	return value;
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
	dark: { block: darkBlock, hex: tokens(darkBlock), share: percents(darkBlock) },
	light: {
		block: lightBlock,
		hex: tokens(lightBlock),
		share: { ...percents(darkBlock), ...percents(lightBlock) }
	}
};
const SURFACES = ['ink', 'ink2', 'panel', 'panel2'];

describe.each(Object.entries(themes))('the %s theme', (_, { block, hex, share }) => {
	const colour = (token: string) => rgb(hex[token]);
	/** The soft gold over a surface. */
	function soft(surface: string): Rgb {
		const [r, g, b, alpha] = raw(block, 'gold-soft')
			.match(/[\d.]+/g)!
			.map(Number);
		return mix([r, g, b], colour(surface), alpha);
	}

	it.each(['text', 'muted', 'faint'])('draws --%s at 4.5:1 or better on every surface', (text) => {
		for (const surface of SURFACES) {
			expect(contrast(colour(text), colour(surface)), `on --${surface}`).toBeGreaterThanOrEqual(
				4.5
			);
		}
	});

	it('draws the selected look, solid gold, at 4.5:1 or better', () => {
		expect(contrast(colour('on-gold'), colour('gold'))).toBeGreaterThanOrEqual(4.5);
	});

	it('draws the main button at 4.5:1 or better at both ends of its gradient', () => {
		const stops = /^linear-gradient\(180deg, (color-mix\(.*?\)|var\(.*?\)), (var\(.*?\))\)$/;
		const [, ...ends] = stops.exec(
			raw(block, 'gold-fill').replace(/var\(--([\w-]+)\)/g, 'var($1)')
		)!;
		expect(ends).toHaveLength(2);
		for (const end of ends) {
			const token = /var\(([\w-]+)\)/.exec(end)![1];
			const white = /([\d.]+)%, white/.exec(end);
			const fill = white
				? mix(colour(token), [255, 255, 255], Number(white[1]) / 100)
				: colour(token);
			expect(contrast(colour('on-gold'), fill), end).toBeGreaterThanOrEqual(4.5);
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
		for (const surface of ['ink', 'ink2', 'panel']) {
			expect(contrast(colour('text'), soft(surface)), `on --${surface}`).toBeGreaterThanOrEqual(
				4.5
			);
		}
	});

	it('draws secondary text in a selected row at 4.5:1 or better, and weaker than the text', () => {
		for (const surface of ['ink', 'panel']) {
			const secondary = contrast(colour('muted-strong'), soft(surface));
			expect(secondary, `on --${surface}`).toBeGreaterThanOrEqual(4.5);
			expect(secondary).toBeLessThan(contrast(colour('text'), soft(surface)) * 0.75);
		}
	});

	it('draws a weight slider, its track included, at 3:1 or better on a card', () => {
		const slider = readFileSync(
			new URL('./features/settings/EngineTab.svelte', import.meta.url),
			'utf8'
		);
		const track = [...slider.matchAll(/var\(--([\w-]+)\) 0\s*\)/g)].map((m) => m[1]);
		expect(track).toHaveLength(2);
		for (const token of [...track, 'gold'])
			expect(contrast(colour(token), colour('panel')), token).toBeGreaterThanOrEqual(3);
	});

	it('draws the focus ring at 3:1 or better on every surface', () => {
		const ring = /^var\(--([\w-]+)\)$/.exec(raw(block, 'focus-ring'))![1];
		for (const surface of SURFACES) {
			expect(contrast(colour(ring), colour(surface)), `on --${surface}`).toBeGreaterThanOrEqual(3);
		}
	});

	it("draws the words of a colour token's badge at 4.5:1 or better, toned and filled", () => {
		const outcomes = Object.keys(hex).filter((token) => token.startsWith('land-'));
		expect(outcomes).toHaveLength(7);
		for (const token of outcomes) {
			const toned = mix(colour(token), colour('panel'), share['tone-fill']);
			expect(contrast(colour('text'), toned), token).toBeGreaterThanOrEqual(4.5);
			// Badge.svelte takes black or white by the token's lightness, 49.4 being the middle.
			const words: Rgb = luminance(colour(token)) > 0.1791 ? [0, 0, 0] : [255, 255, 255];
			expect(contrast(words, colour(token)), `${token}, filled`).toBeGreaterThanOrEqual(4.5);
		}
	});
});
