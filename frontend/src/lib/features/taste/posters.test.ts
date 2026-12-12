import { describe, expect, it } from 'vitest';
import { filterCount, filterFor, filterQuery, POSTER_FILTERS } from './posters';

describe('the posters popup’s chips', () => {
	it('asks the list for one filter at a time', () => {
		expect(POSTER_FILTERS.map((f) => f.label)).toEqual([
			'In use',
			'From your answers',
			'Disliked',
			'Replaced',
			'Revoked',
			'Removed'
		]);
		expect(filterQuery('active')).toEqual({ state: 'active' });
		expect(filterQuery('feedback')).toEqual({ source: 'feedback' });
		expect(filterQuery('disliked')).toEqual({ polarity: 'negative' });
		expect(filterQuery('replaced')).toEqual({ state: 'superseded' });
		expect(filterQuery('revoked')).toEqual({ state: 'revoked' });
		expect(filterQuery('removed')).toEqual({ state: 'removed' });
	});

	it('counts from the status where it can', () => {
		const counts = {
			active: { positive: 148, negative: 2 },
			superseded: { positive: 1 },
			revoked: { positive: 1, negative: 1 },
			removed: { positive: 2, negative: 1 }
		};
		expect(filterCount('active', counts)).toBe(150);
		expect(filterCount('disliked', counts)).toBe(4);
		expect(filterCount('replaced', counts)).toBe(1);
		expect(filterCount('revoked', counts)).toBe(2);
		expect(filterCount('removed', counts)).toBe(3);
		expect(filterCount('feedback', counts)).toBeNull();
		expect(filterCount('active', {})).toBe(0);
	});

	it('opens on the chip a poster belongs to', () => {
		expect(filterFor('active')).toBe('active');
		expect(filterFor('superseded')).toBe('replaced');
		expect(filterFor('revoked')).toBe('revoked');
		expect(filterFor('removed')).toBe('removed');
	});
});
