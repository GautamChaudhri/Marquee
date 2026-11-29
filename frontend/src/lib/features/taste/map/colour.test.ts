import { describe, expect, it } from 'vitest';
import type { MapGroup } from '#lib/api/types.ts';
import { landingKey } from '#lib/features/taste/evaluation.ts';
import {
	colourise,
	litIndices,
	numberBins,
	toggleLit,
	SETTINGS,
	unavailable,
	type MapPointLike,
	type Palette,
	type SettingKey
} from './colour';

const PALETTE: Palette = {
	category: ['c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7', 'c8'],
	sequence: ['s1', 's2', 's3', 's4', 's5'],
	other: 'grey',
	landing: {
		top: 'l-top',
		top3: 'l-top3',
		top5: 'l-top5',
		lower: 'l-lower',
		gated: 'l-gated',
		not_offered: 'l-none',
		failed: 'l-failed'
	}
};

const GROUPS: MapGroup[] = [
	{ id: 0, name: 'Horror and Thriller', size: 4 },
	{ id: 1, name: 'Drama', size: 3 },
	{ id: 2, name: 'Comedy', size: 3 }
];

function point(n: number, extra: Partial<MapPointLike> = {}): MapPointLike {
	return {
		genres: [['Horror', 'Drama', 'Comedy'][n % 3]],
		year: 1975 + n * 5,
		group: n % 3,
		liked: n % 7 !== 6,
		source: n % 4 === 3 ? 'feedback' : 'seed',
		landing:
			n % 5 === 4 ? null : { outcome: 'ranked', card: (n % 6) + 1, same_design: n % 6 === 0 },
		measures: {
			darkness: n % 9 === 8 ? null : n / 10,
			global_colorfulness: 10 + n * 7,
			aesthetic: 4 + (n % 3) * 0.5,
			face_count: n % 4
		},
		...extra
	};
}

const ORDINARY = Array.from({ length: 10 }, (_, n) => point(n));
const KEYS = SETTINGS.map((s) => s.key);

function checkWhole(points: readonly MapPointLike[], key: SettingKey) {
	const result = colourise(points, key, PALETTE, GROUPS);
	expect(result.classOf).toHaveLength(points.length);
	const counts = result.classes.map(() => 0);
	for (const c of result.classOf) {
		expect(c).toBeGreaterThanOrEqual(0);
		expect(c).toBeLessThan(result.classes.length);
		counts[c] += 1;
	}
	expect(result.classes.map((c) => c.count)).toEqual(counts);
	expect(counts.reduce((a, b) => a + b, 0)).toBe(points.length);
	for (const c of result.classes) {
		expect(c.count).toBeGreaterThan(0);
		expect(c.colour).toBeTruthy();
		expect(c.label).toBeTruthy();
	}
	expect(new Set(result.classes.map((c) => c.key)).size).toBe(result.classes.length);
	return result;
}

describe('colourise', () => {
	it.each(KEYS)('puts every point in exactly one class under %s', (key) => {
		checkWhole(ORDINARY, key);
	});

	it.each(KEYS)('copes with %s when every value is missing', (key) => {
		const empty = ORDINARY.map((p) =>
			point(0, {
				...p,
				genres: [],
				year: null,
				group: null,
				landing: null,
				measures: { darkness: null, global_colorfulness: null, aesthetic: null, face_count: null }
			})
		);
		const result = checkWhole(empty, key);
		if (key !== 'source') {
			expect(result.classes).toHaveLength(1);
			expect(result.classes[0].shape).toBe('ring');
		}
	});

	it.each(KEYS)('copes with %s for one point, one value, and no points', (key) => {
		checkWhole([point(2)], key);
		checkWhole(
			Array.from({ length: 6 }, () => point(2)),
			key
		);
		expect(colourise([], key, PALETTE, GROUPS)).toEqual({ classOf: [], classes: [] });
	});

	it('folds the eighth and later genres into one grey class that says how many', () => {
		const genres = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J'];
		const points = genres.flatMap((g, i) =>
			Array.from({ length: 12 - i }, () => point(0, { genres: [g, 'Zzz'] }))
		);
		const result = checkWhole(points, 'genre');
		expect(result.classes.map((c) => c.label)).toEqual([
			'A',
			'B',
			'C',
			'D',
			'E',
			'F',
			'G',
			'Other genres (3 values)'
		]);
		expect(result.classes.map((c) => c.colour)).toEqual([
			'c1',
			'c2',
			'c3',
			'c4',
			'c5',
			'c6',
			'c7',
			'grey'
		]);
		expect(result.classes[7].count).toBe(5 + 4 + 3);
	});

	it('gives eight values eight colours and ties by name', () => {
		const points = ['H', 'G', 'F', 'E', 'D', 'C', 'B', 'A'].map((g) => point(0, { genres: [g] }));
		const result = checkWhole(points, 'genre');
		expect(result.classes.map((c) => c.label)).toEqual(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H']);
		expect(result.classes.every((c) => c.colour !== 'grey')).toBe(true);
	});

	it('lists a movie with no genre as its own hollow class, last', () => {
		const result = checkWhole([point(0), point(1, { genres: [] })], 'genre');
		expect(result.classes.at(-1)).toMatchObject({ label: 'No genre', shape: 'ring', count: 1 });
	});

	it('uses the Taste page’s labels and colours for where it landed', () => {
		const result = checkWhole(ORDINARY, 'landing');
		const labels = result.classes.map((c) => c.label);
		expect(labels).toEqual(['Top pick', 'Cards 2–3', 'Cards 4–5', 'Lower', 'Not evaluated']);
		expect(result.classes[0].colour).toBe('l-top');
		expect(result.classes.at(-1)?.shape).toBe('ring');
		const gated = colourise(
			[point(0, { landing: { outcome: 'gated', card: null, same_design: null } })],
			'landing',
			PALETTE
		);
		expect(gated.classes[0]).toMatchObject({ label: 'Removed by a gate', colour: 'l-gated' });
	});

	it('classifies a landing exactly as the evaluation tallies it', () => {
		expect(landingKey({ outcome: 'ranked', card: 1, same_design: true })).toBe('top');
		expect(landingKey({ outcome: 'ranked', card: 3, same_design: false })).toBe('top3');
		expect(landingKey({ outcome: 'ranked', card: 5, same_design: false })).toBe('top5');
		expect(landingKey({ outcome: 'ranked', card: 6, same_design: false })).toBe('lower');
		expect(landingKey({ outcome: 'not_offered' })).toBe('not_offered');
		expect(landingKey({ outcome: 'failed' })).toBe('failed');
		expect(landingKey(null)).toBeNull();
	});

	it('names groups by the map’s names and keeps their order', () => {
		const result = checkWhole(ORDINARY, 'group');
		expect(result.classes.map((c) => c.label)).toEqual(['Horror and Thriller', 'Drama', 'Comedy']);
	});

	it('says where each poster came from', () => {
		const result = checkWhole(ORDINARY, 'source');
		expect(result.classes.map((c) => c.label)).toEqual(['Yours', 'From your answers', 'Disliked']);
	});

	it('orders decades oldest first and folds the oldest past five', () => {
		const result = checkWhole(ORDINARY, 'decade');
		expect(result.classes.map((c) => c.label)).toEqual([
			'Before 1990',
			'1990s',
			'2000s',
			'2010s',
			'2020s'
		]);
		expect(result.classes.map((c) => c.colour)).toEqual(['s1', 's2', 's3', 's4', 's5']);
	});

	it('bins numbers between the 5th and 95th percentile, with real numbers in the labels', () => {
		// Skewed: most values small, a long tail.
		const values = [...Array.from({ length: 90 }, (_, i) => i / 3), 200, 400, 800, 1600];
		const { bin, labels } = numberBins(values);
		expect(labels).toHaveLength(5);
		expect(labels[0]).toMatch(/^Up to /);
		expect(labels[4]).toMatch(/ and over$/);
		expect(bin(-5)).toBe(0);
		expect(bin(1600)).toBe(4);
		// The tail does not stretch the bins: the small values spread over all five.
		const used = new Set(values.slice(0, 90).map(bin));
		expect(used.size).toBe(5);
	});

	it('gives one bin per value below five distinct values, and one bin when all are equal', () => {
		expect(numberBins([0, 1, 1, 2]).labels).toEqual(['0', '1', '2']);
		expect(numberBins([3, 3, 3]).labels).toEqual(['3']);
		const faces = colourise(
			[0, 1, 2, 1].map((f) =>
				point(0, {
					measures: { darkness: 0, global_colorfulness: 0, aesthetic: 0, face_count: f }
				})
			),
			'faces',
			PALETTE
		);
		expect(faces.classes.map((c) => [c.label, c.count])).toEqual([
			['0', 1],
			['1', 2],
			['2', 1]
		]);
	});

	it('lists missing measured values as "Not measured", never as a real value', () => {
		const result = checkWhole(ORDINARY, 'darkness');
		const missing = result.classes.find((c) => c.key === 'none');
		expect(missing).toMatchObject({ label: 'Not measured', shape: 'ring', count: 1 });
		expect(result.classOf[8]).toBe(result.classes.indexOf(missing!));
	});

	it('never changes a colour with the points a filter shows', () => {
		const all = colourise(ORDINARY, 'genre', PALETTE, GROUPS);
		const shown = ORDINARY.filter((_, i) => all.classOf[i] === 0);
		// What the canvas draws for a point comes from the full answer, filtered or not.
		const again = colourise(ORDINARY, 'genre', PALETTE, GROUPS);
		expect(again).toEqual(all);
		expect(shown.length).toBe(all.classes[0].count);
	});
});

describe('which settings can be used', () => {
	it('disables a setting with nothing to show, with its reason', () => {
		const noLanding = ORDINARY.map((p) => ({ ...p, landing: null }));
		const landing = SETTINGS.find((s) => s.key === 'landing')!;
		expect(unavailable(landing, noLanding, GROUPS)).toBe('no blind evaluation yet');
		expect(unavailable(landing, ORDINARY, GROUPS)).toBeNull();
		const group = SETTINGS.find((s) => s.key === 'group')!;
		expect(unavailable(group, ORDINARY, [])).toBe('needs 12 posters');
		const faces = SETTINGS.find((s) => s.key === 'faces')!;
		const unmeasured = ORDINARY.map((p) => ({
			...p,
			measures: { ...p.measures, face_count: null }
		}));
		expect(unavailable(faces, unmeasured, GROUPS)).toBe('not measured');
		const source = SETTINGS.find((s) => s.key === 'source')!;
		expect(unavailable(source, [], [])).toBeNull();
	});
});

describe('the legend filter', () => {
	const horror = (n: number) => point(0, { genres: ['Horror'], year: 2000 + n });
	const drama = (n: number) => point(0, { genres: ['Drama'], year: 2000 + n });

	it('keeps lighting the same class when a reloaded map orders its classes otherwise', () => {
		const before = colourise([horror(1), horror(2), drama(3)], 'genre', PALETTE);
		expect(before.classes.map((c) => c.label)).toEqual(['Horror', 'Drama']);
		const keys = toggleLit(before.classes, null, before.classes[1].key, false); // Drama alone
		// After a rebuild there are more dramas than horrors: Drama is now the first class.
		const after = colourise([horror(1), drama(2), drama(3), drama(4)], 'genre', PALETTE);
		expect(after.classes.map((c) => c.label)).toEqual(['Drama', 'Horror']);
		const lit = litIndices(after.classes, keys);
		expect([...(lit ?? [])].map((i) => after.classes[i].label)).toEqual(['Drama']);
	});

	it('drops a key that no longer exists, and all dropped means all lit', () => {
		const before = colourise([horror(1), drama(2), point(0, { genres: [] })], 'genre', PALETTE);
		const keys = toggleLit(before.classes, null, 'none', false); // "No genre" alone
		const after = colourise([horror(1), drama(2)], 'genre', PALETTE);
		expect(litIndices(after.classes, keys)).toBeNull();
		const two = toggleLit(before.classes, keys, before.classes[0].key, true);
		expect([...(litIndices(after.classes, two) ?? [])]).toEqual([0]);
	});

	it('toggles alone, then all, and adds or removes with a modifier', () => {
		const classes = colourise(
			[horror(1), drama(2), point(0, { genres: ['Comedy'] })],
			'genre',
			PALETTE
		).classes;
		const one = toggleLit(classes, null, classes[0].key, false);
		expect([...(one ?? [])]).toEqual([classes[0].key]);
		expect(toggleLit(classes, one, classes[0].key, false)).toBeNull();
		const two = toggleLit(classes, one, classes[1].key, true);
		expect([...(litIndices(classes, two) ?? [])]).toEqual([0, 1]);
		expect(toggleLit(classes, two, classes[2].key, true)).toBeNull(); // every class lit
		expect([...(toggleLit(classes, two, classes[1].key, true) ?? [])]).toEqual([classes[0].key]);
	});
});
