import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
	driftIn,
	inlineLiteralsIn,
	literalsIn,
	problemsIn,
	rawControlsIn
} from '../../../scripts/style-drift.mjs';

const inCss = (declaration: string) => literalsIn(`.a { ${declaration} }`);

describe('the style check', () => {
	it('reads the <style> and the markup of a component, and a stylesheet whole', () => {
		const page = `<script>const css = 'font-size: 11px';</script>
			<p style="height: 32px">a</p><!-- <p style="height: 40px"> -->
			<style>.a { font-size: 13px; }</style>`;
		expect(driftIn('src/A.svelte', page)).toEqual(['font-size: 13px', 'height: 32px']);
		expect(driftIn('src/a.css', '.a { font-size: 13px; }')).toEqual(['font-size: 13px']);
	});

	it.each([
		'<!-- see <script> --><button>a</button><p style="height: 32px">b</p><script>let c;</script>',
		'<!-- see <style> --><button>a</button><p style="height: 32px">b</p>',
		`<script>const open = '<!--';</script><button>a</button><p style="height: 32px">b</p><!-- c -->`
	])('is not blinded by %s', (page) => {
		const styled = `${page}<style>.a { font-size: 13px; }</style>`;
		expect(rawControlsIn(styled)).toEqual(['<button>']);
		expect(driftIn('src/A.svelte', styled)).toEqual(['font-size: 13px', 'height: 32px']);
	});

	it.each([
		'font-size: 12.5px',
		'font-size: 0.8rem',
		'font-size: 1.2em',
		'font-size: 90%',
		'font-size: small',
		'font-size: larger',
		'font-size: clamp(36px, 8vw, 62px)',
		'font-size: calc(var(--fs-note) + 1px)',
		'font: 13px/1.4 sans-serif',
		'font: 600 small var(--font-sans)',
		'border-radius: 50%',
		'border-radius: var(--radius-sm) 0 0 7px',
		'border-radius: calc(var(--radius-sm) - 1px)',
		'border-top-left-radius: 5px',
		'border-start-end-radius: 5px',
		'height: 32px',
		'min-height: 34px',
		'height: 2rem',
		'min-height: 2.5em',
		'block-size: 32px',
		'min-block-size: 28px',
		'height: calc(30px + 2px)',
		'height: max(32px, 2em)',
		'min-height: calc(var(--control-h) - 2px)',
		'color: #fff',
		'background: #15171e80',
		'border: 1px solid rgb(0 0 0 / 40%)',
		'color: rgba(0, 0, 0, 0.5)',
		'color: hsl(40 80% 50%)',
		'background: linear-gradient(oklch(0.7 0.1 80), var(--ink))',
		'--local: #ffc24b'
	])('finds `%s`', (declaration) => {
		expect(inCss(declaration)).toEqual([declaration]);
		expect(inCss(`${declaration} !important`)).toEqual([declaration]);
	});

	it.each([
		'font-size: var(--fs-control)',
		'font: inherit',
		'font: 600 var(--fs-note) / 1.4 var(--font-sans)',
		'border-radius: inherit',
		'border-radius: 0',
		'border-radius: calc(var(--radius-xs) / 2)',
		'min-height: var(--control-h)',
		'min-height: calc(var(--control-h) - var(--frame))',
		'height: 100%',
		'height: 8px',
		'height: 120px',
		'height: calc(100dvh - 32px)',
		'line-height: 30px',
		'max-height: 40px',
		'color: color-mix(in srgb, var(--bad) 45%, transparent)',
		'color: lab(from var(--tone) l 0 0)',
		'fill: url(#abc)'
	])('leaves `%s` alone', (declaration) => {
		expect(inCss(declaration)).toEqual([]);
	});

	it('takes no selector for a colour, and reads no comment', () => {
		expect(literalsIn('#add:hover { color: var(--text) } /* color: #fff; */')).toEqual([]);
	});

	it('finds the inline styles in markup, and what an expression in one may give', () => {
		const markup = `<p style="font-size: 13px; color: {tone}">a</p>
			<p style:height={big ? '40px' : '32px'} style:width="{share}%">b</p>
			<p style:min-block-size="28px" style:--size="28px" style:font-size="var({token})">c</p>
			<p style:border-radius|important='5px' style:height=32px>d</p>
			<svg fill="#fff" stroke="currentColor"></svg>`;
		expect(inlineLiteralsIn(markup)).toEqual([
			'font-size: 13px',
			'height: 40px',
			'height: 32px',
			'min-block-size: 28px',
			'border-radius: 5px',
			'height: 32px',
			'fill: #fff'
		]);
	});

	it('finds a raw control in markup, and no other word like it', () => {
		const page = `<script>const tag = '<button>';</script>
			<button
				type="button">a</button><!-- <select></select> --><input/><Button>b</Button>
			<p>button</p>`;
		expect(rawControlsIn(page)).toEqual(['<button>', '<input>']);
	});
});

describe('the list of what is allowed', () => {
	const problems = (text: string, allowed: string[] = [], file = 'src/routes/+page.svelte') =>
		problemsIn(new Map([[file, text]]), allowed.length > 0 ? { [file]: allowed } : {});

	it.each([
		['<style>p { font-size: 13px; }</style>', 'font-size: 13px. Use a token'],
		['<style>p { border-radius: 9px; }</style>', 'border-radius: 9px. Use a token'],
		['<style>p { height: 30px; }</style>', 'height: 30px. Use a token'],
		['<button>a</button>', '<button>. Use Button'],
		['<select></select>', '<select>. Use Select'],
		['<input />', '<input>. Use TextField']
	])('fails a page with %s', (text, says) => {
		expect(problems(text)).toEqual([expect.stringContaining(`src/routes/+page.svelte: ${says}`)]);
	});

	it('lets through what it names, once for each time it names it', () => {
		const two = '<button>a</button><button>b</button>';
		expect(problems(two, ['<button>', '<button>'])).toEqual([]);
		expect(problems(two, ['<button>'])).toHaveLength(1);
	});

	it('fails an entry nothing needs any more, and one whose file is gone', () => {
		expect(problems('<p>a</p>', ['<button>'])).toEqual([
			expect.stringContaining('<button> is allowed and no longer there')
		]);
		expect(problemsIn(new Map(), { 'src/Gone.svelte': ['<button>'] })).toHaveLength(1);
	});

	it('lets the shared components hold the raw controls, but no literal', () => {
		const file = 'src/lib/ui/Button.svelte';
		expect(problems('<button>a</button>', [], file)).toEqual([]);
		expect(problems('<style>p { height: 30px; }</style>', [], file)).toHaveLength(1);
	});
});

describe('the shared components', () => {
	const files = readdirSync(import.meta.dirname).filter((name) => /\.(svelte|css)$/.test(name));

	it.each(files)('%s writes no padding or gap that a --space token gives', (name) => {
		const text = readFileSync(path.join(import.meta.dirname, name), 'utf8');
		const spaces = [...text.matchAll(/^\s*(?:padding|gap|(?:row|column)-gap)[a-z-]*:[^;]+;/gm)];
		const literal = spaces
			.map(([line]) => line.trim())
			.filter((line) => /(?<![\w.-])(?:2|4|6|8|12|16|20|24)px/.test(line));
		expect(literal).toEqual([]);
	});
});
