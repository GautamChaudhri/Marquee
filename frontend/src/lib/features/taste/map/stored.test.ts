import { describe, expect, it } from 'vitest';
import type { SettingKey } from './colour';
import { parseStored } from './stored';

const NONE = new Set<SettingKey>();

describe('the stored view and colour', () => {
	it('reads back what was kept', () => {
		expect(parseStored('{"view":"3d","colour":"decade"}', NONE)).toEqual({
			view: '3d',
			colour: 'decade'
		});
	});

	it('falls back to 2D and genre for anything missing, unknown, or corrupt', () => {
		const fallback = { view: '2d', colour: 'genre' };
		for (const raw of [null, '', 'not json', '42', 'null', '[]', '{"view":"4d","colour":"x"}'])
			expect(parseStored(raw, NONE)).toEqual(fallback);
		expect(parseStored('{"view":"3d","colour":"cluster"}', NONE)).toEqual({
			view: '3d',
			colour: 'genre'
		});
	});

	it('falls back when the kept colour setting is disabled now', () => {
		const disabled = new Set<SettingKey>(['landing', 'group']);
		expect(parseStored('{"view":"2d","colour":"landing"}', disabled).colour).toBe('genre');
		const noGenre = new Set<SettingKey>(['genre']);
		expect(parseStored('{"colour":"genre"}', noGenre).colour).toBe('landing');
	});
});
