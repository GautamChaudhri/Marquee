/** The Library page's search, filters, and sort, kept in the page's address so a view can be
 *  linked and survives a reload, and turned into the query `GET /api/movies` takes. */

export type Sort = 'title' | 'year' | 'added';
export type SortOrder = 'asc' | 'desc';
export type Tri = 'any' | 'yes' | 'no';
export type Origin = 'any' | 'library' | 'marquee';
/** Text settings: any movie, or only those with their own (an override profile or text). */
export type TextSettings = 'any' | 'custom';

export interface LibraryFilters {
	q: string;
	poster: Tri;
	origin: Origin;
	run: Tri;
	review: Tri;
	text: TextSettings;
	unavailable: boolean;
	sort: Sort;
	order: SortOrder | null;
}

export const DEFAULT_FILTERS: LibraryFilters = {
	q: '',
	poster: 'any',
	origin: 'any',
	run: 'any',
	review: 'any',
	text: 'any',
	unavailable: false,
	sort: 'title',
	order: null
};

export const PAGE_SIZE = 48;

export function defaultOrder(sort: Sort): SortOrder {
	return sort === 'title' ? 'asc' : 'desc';
}

export function effectiveOrder(filters: Pick<LibraryFilters, 'sort' | 'order'>): SortOrder {
	return filters.order ?? defaultOrder(filters.sort);
}

function oneOf<T extends string>(value: string | null, allowed: readonly T[], fallback: T): T {
	return value !== null && (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
}

export function filtersFromParams(params: Pick<URLSearchParams, 'get'>): LibraryFilters {
	const sort = oneOf(params.get('sort'), ['title', 'year', 'added'], 'title');
	const rawOrder = params.get('order');
	const order: SortOrder | null =
		rawOrder === 'asc' || rawOrder === 'desc'
			? rawOrder === defaultOrder(sort)
				? null
				: rawOrder
			: null;
	const rawUnavailable = params.get('unavailable');
	return {
		q: (params.get('q') ?? '').slice(0, 200),
		poster: oneOf(params.get('poster'), ['any', 'yes', 'no'], 'any'),
		origin: oneOf(params.get('origin'), ['any', 'library', 'marquee'], 'any'),
		run: oneOf(params.get('run'), ['any', 'yes', 'no'], 'any'),
		review: oneOf(params.get('review'), ['any', 'yes', 'no'], 'any'),
		text: oneOf(params.get('text'), ['any', 'custom'], 'any'),
		unavailable: rawUnavailable === '1' || rawUnavailable === 'true',
		sort,
		order
	};
}

/** Only what differs from the defaults, so the plain library has a plain address. */
export function paramsFromFilters(filters: LibraryFilters): URLSearchParams {
	const params = new URLSearchParams();
	const q = filters.q.trim();
	if (q) params.set('q', q);
	for (const name of ['poster', 'origin', 'run', 'review', 'text', 'sort'] as const) {
		if (filters[name] !== DEFAULT_FILTERS[name]) params.set(name, filters[name]);
	}
	if (filters.unavailable) params.set('unavailable', '1');
	if (filters.order && filters.order !== defaultOrder(filters.sort)) {
		params.set('order', filters.order);
	}
	return params;
}

export function isFiltered(filters: LibraryFilters): boolean {
	return (
		paramsFromFilters({
			...filters,
			sort: DEFAULT_FILTERS.sort,
			order: DEFAULT_FILTERS.order
		}).size > 0
	);
}

/** How many filters are in use. The search text and the sort are not among them. */
export function filterCount(filters: LibraryFilters): number {
	const names = ['poster', 'origin', 'run', 'review', 'text', 'unavailable'] as const;
	return names.filter((name) => filters[name] !== DEFAULT_FILTERS[name]).length;
}

/** Whether a filter or the sort differs from its default, whatever is searched for. */
export function isAdjusted(filters: LibraryFilters): boolean {
	return paramsFromFilters({ ...filters, q: '' }).size > 0;
}

function tri(value: Tri): boolean | undefined {
	return value === 'any' ? undefined : value === 'yes';
}

/** The query for one page of `GET /api/movies`. */
export function movieQuery(filters: LibraryFilters, page: number, pageSize = PAGE_SIZE) {
	const q = filters.q.trim();
	return {
		page,
		page_size: pageSize,
		sort: filters.sort,
		...(filters.order ? { order: filters.order } : {}),
		...(q ? { q } : {}),
		...(tri(filters.poster) !== undefined ? { has_poster: tri(filters.poster) } : {}),
		...(filters.origin !== 'any' ? { origin: filters.origin } : {}),
		...(tri(filters.run) !== undefined ? { has_run: tri(filters.run) } : {}),
		...(tri(filters.review) !== undefined ? { awaiting_review: tri(filters.review) } : {}),
		...(filters.text === 'custom' ? { text_settings: 'custom' as const } : {}),
		...(filters.unavailable ? { include_unavailable: true } : {})
	};
}
