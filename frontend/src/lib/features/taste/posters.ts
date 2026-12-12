/** The Posters popup's filters: one chip at a time, each a query the exemplar list takes. */
import type { TasteStatus } from '#lib/api/types.ts';

export type PosterFilter = 'active' | 'feedback' | 'disliked' | 'replaced' | 'revoked' | 'removed';

export const POSTER_FILTERS: readonly { key: PosterFilter; label: string }[] = [
	{ key: 'active', label: 'In use' },
	{ key: 'feedback', label: 'From your answers' },
	{ key: 'disliked', label: 'Disliked' },
	{ key: 'replaced', label: 'Replaced' },
	{ key: 'revoked', label: 'Revoked' },
	{ key: 'removed', label: 'Removed' }
];

/** The list's query for a chip. */
export function filterQuery(filter: PosterFilter): {
	source?: 'feedback';
	polarity?: 'negative';
	state?: 'active' | 'superseded' | 'revoked' | 'removed';
} {
	switch (filter) {
		case 'active':
			return { state: 'active' };
		case 'feedback':
			return { source: 'feedback' };
		case 'disliked':
			return { polarity: 'negative' };
		case 'replaced':
			return { state: 'superseded' };
		case 'revoked':
			return { state: 'revoked' };
		case 'removed':
			return { state: 'removed' };
		default:
			return {};
	}
}

/** The chip a poster belongs to by its state, for opening the popup on it: one no longer in
 *  use opens on its own chip. */
export function filterFor(state: string): PosterFilter {
	switch (state) {
		case 'superseded':
			return 'replaced';
		case 'revoked':
			return 'revoked';
		case 'removed':
			return 'removed';
		default:
			return 'active';
	}
}

/** A chip's count from the status's counts by state and polarity, where it has one; "From
 *  your answers" is not among them (null: ask the list). */
export function filterCount(filter: PosterFilter, counts: TasteStatus['exemplars']): number | null {
	const sum = (byPolarity: Record<string, number> | undefined) =>
		Object.values(byPolarity ?? {}).reduce((a, b) => a + b, 0);
	switch (filter) {
		case 'active':
			return sum(counts['active']);
		case 'disliked':
			return Object.values(counts).reduce((a, b) => a + (b['negative'] ?? 0), 0);
		case 'replaced':
			return sum(counts['superseded']);
		case 'revoked':
			return sum(counts['revoked']);
		case 'removed':
			return sum(counts['removed']);
		default:
			return null;
	}
}
