/** The Posters popup's filters: one chip at a time, each a query the exemplar list takes. */
import type { TasteStatus } from '#lib/api/types.ts';

export type PosterFilter = 'all' | 'feedback' | 'disliked' | 'replaced' | 'revoked';

export const POSTER_FILTERS: readonly { key: PosterFilter; label: string }[] = [
	{ key: 'all', label: 'All' },
	{ key: 'feedback', label: 'From your answers' },
	{ key: 'disliked', label: 'Disliked' },
	{ key: 'replaced', label: 'Replaced' },
	{ key: 'revoked', label: 'Revoked' }
];

/** The list's query for a chip. */
export function filterQuery(filter: PosterFilter): {
	source?: 'feedback';
	polarity?: 'negative';
	state?: 'superseded' | 'revoked';
} {
	switch (filter) {
		case 'feedback':
			return { source: 'feedback' };
		case 'disliked':
			return { polarity: 'negative' };
		case 'replaced':
			return { state: 'superseded' };
		case 'revoked':
			return { state: 'revoked' };
		default:
			return {};
	}
}

/** A chip's count from the status's counts by state and polarity, where it has one; "From
 *  your answers" is not among them (null: ask the list). */
export function filterCount(filter: PosterFilter, counts: TasteStatus['exemplars']): number | null {
	const sum = (byPolarity: Record<string, number> | undefined) =>
		Object.values(byPolarity ?? {}).reduce((a, b) => a + b, 0);
	switch (filter) {
		case 'all':
			return Object.values(counts).reduce((a, b) => a + sum(b), 0);
		case 'disliked':
			return Object.values(counts).reduce((a, b) => a + (b['negative'] ?? 0), 0);
		case 'replaced':
			return sum(counts['superseded']);
		case 'revoked':
			return sum(counts['revoked']);
		default:
			return null;
	}
}
