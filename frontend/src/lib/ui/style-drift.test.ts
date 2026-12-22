import { describe, expect, it } from 'vitest';
import { compare, cssOf, literalsIn } from '../../../scripts/style-drift.mjs';

describe('the style check', () => {
	it('reads only the <style> of a component, and a stylesheet whole', () => {
		const page = '<p style="height: 32px">a</p><style>.a { font-size: 13px; }</style>';
		expect(literalsIn(cssOf('src/A.svelte', page))).toEqual(['font-size: 13px']);
		expect(literalsIn(cssOf('src/a.css', '.a { font-size: 13px; }'))).toHaveLength(1);
	});

	it('finds sizes and corners written by hand', () => {
		const css = `.a { font-size: 12.5px; border-radius: 50%; min-height: 34px }
			.b { border-radius: var(--radius-sm) 0 0 7px; height: 32px; }
			.c { border-top-left-radius: 5px; font-size: clamp(36px, 8vw, 62px); }`;
		expect(literalsIn(css)).toHaveLength(7);
	});

	it('leaves tokens, comments, and heights that are no control alone', () => {
		const css = `.a { font-size: var(--fs-control); border-radius: inherit; border-radius: 0; }
			.b { min-height: var(--control-h); height: 100%; height: 8px; height: 120px; }
			.c { border-radius: calc(var(--radius-xs) / 2); line-height: 30px; max-height: 40px; }
			/* font-size: 13px; */`;
		expect(literalsIn(css)).toEqual([]);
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
