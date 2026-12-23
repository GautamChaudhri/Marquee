import { describe, expect, it } from 'vitest';
import {
	DEFAULT_FILTERS,
	PAGE_SIZE,
	filterCount,
	filtersFromParams,
	isAdjusted,
	isFiltered,
	movieQuery,
	paramsFromFilters
} from './filters';
import { originLabel, thumbnailUrl } from './poster';

describe('library filters', () => {
	it('read the address, ignoring what is not allowed', () => {
		const params = new URLSearchParams(
			'q=alien&poster=no&origin=marquee&run=yes&review=yes&text=custom&unavailable=1&sort=year&order=asc'
		);
		expect(filtersFromParams(params)).toEqual({
			q: 'alien',
			poster: 'no',
			origin: 'marquee',
			run: 'yes',
			review: 'yes',
			unavailable: true,
			text: 'custom',
			sort: 'year',
			order: 'asc'
		});
		const odd = new URLSearchParams(
			'poster=maybe&origin=tmdb&run=1&review=maybe&text=all&sort=rating&order=side'
		);
		expect(filtersFromParams(odd)).toEqual(DEFAULT_FILTERS);
		expect(filtersFromParams(new URLSearchParams(`q=${'x'.repeat(300)}`)).q).toHaveLength(200);
	});

	it('write only what differs from the defaults', () => {
		expect(paramsFromFilters(DEFAULT_FILTERS).toString()).toBe('');
		const changed = {
			...DEFAULT_FILTERS,
			q: '  heat ',
			origin: 'library' as const,
			review: 'yes' as const,
			text: 'custom' as const,
			unavailable: true,
			sort: 'added' as const,
			order: 'asc' as const
		};
		expect(paramsFromFilters(changed).toString()).toBe(
			'q=heat&origin=library&review=yes&text=custom&sort=added&unavailable=1&order=asc'
		);
		expect(filtersFromParams(paramsFromFilters(changed))).toEqual({ ...changed, q: 'heat' });
	});

	it('say whether anything narrows the list (the sort does not)', () => {
		expect(isFiltered(DEFAULT_FILTERS)).toBe(false);
		expect(isFiltered({ ...DEFAULT_FILTERS, sort: 'year', order: 'asc' })).toBe(false);
		expect(isFiltered({ ...DEFAULT_FILTERS, run: 'no' })).toBe(true);
		expect(isFiltered({ ...DEFAULT_FILTERS, review: 'yes' })).toBe(true);
		expect(isFiltered({ ...DEFAULT_FILTERS, unavailable: true })).toBe(true);
		expect(isFiltered({ ...DEFAULT_FILTERS, q: '   ' })).toBe(false);
	});

	it('are counted while in use, without the search text and the sort', () => {
		expect(filterCount(DEFAULT_FILTERS)).toBe(0);
		expect(filterCount({ ...DEFAULT_FILTERS, q: 'heat', sort: 'year', order: 'asc' })).toBe(0);
		expect(filterCount({ ...DEFAULT_FILTERS, origin: 'marquee' })).toBe(1);
		expect(
			filterCount({
				...DEFAULT_FILTERS,
				poster: 'no',
				origin: 'library',
				run: 'yes',
				review: 'no',
				text: 'custom',
				unavailable: true
			})
		).toBe(6);
	});

	it('can be reset once a filter or the sort differs (the search text does not count)', () => {
		expect(isAdjusted(DEFAULT_FILTERS)).toBe(false);
		expect(isAdjusted({ ...DEFAULT_FILTERS, q: 'heat' })).toBe(false);
		expect(isAdjusted({ ...DEFAULT_FILTERS, order: 'asc' })).toBe(false);
		expect(isAdjusted({ ...DEFAULT_FILTERS, order: 'desc' })).toBe(true);
		expect(isAdjusted({ ...DEFAULT_FILTERS, sort: 'added' })).toBe(true);
		expect(isAdjusted({ ...DEFAULT_FILTERS, unavailable: true })).toBe(true);
	});

	it('become the query GET /api/movies takes', () => {
		expect(movieQuery(DEFAULT_FILTERS, 1)).toEqual({
			page: 1,
			page_size: PAGE_SIZE,
			sort: 'title'
		});
		expect(
			movieQuery(
				{
					q: 'up',
					poster: 'yes',
					origin: 'marquee',
					run: 'no',
					review: 'yes',
					unavailable: true,
					text: 'custom',
					sort: 'year',
					order: 'asc'
				},
				3,
				10
			)
		).toEqual({
			page: 3,
			page_size: 10,
			sort: 'year',
			order: 'asc',
			q: 'up',
			has_poster: true,
			origin: 'marquee',
			has_run: false,
			awaiting_review: true,
			include_unavailable: true,
			text_settings: 'custom'
		});
	});
});

describe('poster addresses', () => {
	it('carry the width and the version', () => {
		const poster = { url: '/api/movies/7/poster', version: 'abcdef012345' };
		expect(thumbnailUrl(poster, 320)).toBe('/api/movies/7/poster?width=320&v=abcdef012345');
		expect(thumbnailUrl(poster, 640)).toContain('width=640');
	});

	it('say whose poster it is', () => {
		expect(originLabel('library')).toBe('Origin: Yours');
		expect(originLabel('marquee', 'policy')).toBe('Origin: Marquee · Chosen by: Deploy policy');
		expect(originLabel('marquee', 'owner')).toBe('Origin: Marquee · Chosen by: You');
		expect(originLabel('marquee')).toBe('Origin: Marquee');
		expect(originLabel('marquee', null)).toBe('Origin: Marquee');
		expect(originLabel('library', 'owner')).toBe('Origin: Yours');
		// No poster, no caption: the empty frame says it.
		expect(originLabel(null)).toBeNull();
	});
});
