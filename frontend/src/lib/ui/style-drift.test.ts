import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
	compare,
	driftIn,
	inlineLiteralsIn,
	literalsIn,
	silencersIn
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

	it('finds a comment that turns off the rule against raw controls', () => {
		const rule = 'svelte/no-restricted-html-elements';
		for (const comment of [
			`<!-- eslint-disable-next-line ${rule} -- a reason -->`,
			`<!-- eslint-disable -->`,
			`/* eslint-disable svelte/no-at-html-tags, ${rule} */`,
			`<!-- eslint-disable-next-line -- a reason -->`,
			`<!-- eslint ${rule}: "off" -->`
		]) {
			expect(silencersIn(comment), comment).toHaveLength(1);
		}
		expect(
			silencersIn(`<!-- eslint-disable-next-line svelte/no-at-html-tags -- not ${rule} -->
				// eslint-disable-next-line no-control-regex
				<!-- Buttons: see ${rule}. -->`)
		).toEqual([]);
	});

	it('fails a file that has more than recorded, and one that has fewer', () => {
		const { over, under } = compare({ a: 2, b: 1, d: 1 }, { a: 1, b: 1, c: 3 });
		expect(over).toEqual([
			{ file: 'a', now: 2, recorded: 1 },
			{ file: 'd', now: 1, recorded: 0 }
		]);
		expect(under).toEqual([{ file: 'c', now: 0, recorded: 3 }]);
	});
});

describe('the command', () => {
	let root: string;
	afterEach(() => rmSync(root, { recursive: true, force: true }));

	function run(page: string, record: Record<string, number> | null, ...args: string[]) {
		root = mkdtempSync(path.join(tmpdir(), 'style-drift-'));
		mkdirSync(path.join(root, 'src'));
		writeFileSync(path.join(root, 'src/A.svelte'), page);
		const file = path.join(root, 'style-baseline.json');
		if (record) writeFileSync(file, JSON.stringify(record));
		const script = path.resolve(import.meta.dirname, '../../../scripts/check-styles.mjs');
		const { status, stderr } = spawnSync(process.execPath, [script, '--root', root, ...args], {
			encoding: 'utf8'
		});
		return { status, stderr, recorded: () => JSON.parse(readFileSync(file, 'utf8')) };
	}

	it('fails without a record, and does not make one up', () => {
		for (const args of [[], ['--lower']]) {
			const { status, stderr, recorded } = run('<p style:height="32px">a</p>', null, ...args);
			expect(status).toBe(1);
			expect(stderr).toContain('style-baseline.json is missing');
			expect(recorded).toThrow();
		}
	});

	it('lowers a record, and never raises it', () => {
		const lowered = run('<p style:height="32px">a</p>', { 'src/A.svelte': 3 }, '--lower');
		expect(lowered.status).toBe(0);
		expect(lowered.recorded()).toEqual({ 'src/A.svelte': 1 });
		const raised = run('<p style:height="32px">a</p>', {}, '--lower');
		expect(raised.status).toBe(1);
		expect(raised.recorded()).toEqual({});
	});

	it('fails a page that turns off the rule against raw controls', () => {
		const { status, stderr } = run('<!-- eslint-disable --><button>a</button>', {});
		expect(status).toBe(1);
		expect(stderr).toContain('src/A.svelte: eslint-disable');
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
