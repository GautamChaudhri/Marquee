/** How the review queue is shown: cards with the current poster and the run's best designs, or a
 *  gallery of the picks alone. The choice is kept in this browser, so the queue opens the way
 *  it was left. */
import type { Candidate, PendingReview } from '#lib/api/types.ts';
import { persisted } from '#lib/stores/persisted.ts';
import { groupIntoCards } from '#lib/features/review/panel.ts';

/** How many of a run's designs a card in the list holds, beside the current poster. A narrow
 *  card shows one fewer (QueueCard), so the posters stay a size that can be judged. */
export const TOP_DESIGNS = 6;

/** A run's first designs, as the review page orders them (best first, when it was ranked):
 *  each design's first variant, at most `limit`. Fewer when the run has fewer designs. */
export function topDesigns(candidates: Candidate[], limit = TOP_DESIGNS): Candidate[] {
	return groupIntoCards(candidates)
		.slice(0, limit)
		.map((card) => card.variants[0]!);
}

/** How many posters a run in the list has to choose from: those it ranked, or, unranked, all
 *  it shows. */
export function posterCount(item: Pick<PendingReview, 'run_type' | 'ranked' | 'posters'>): number {
	return (item.run_type === 'unranked' ? item.posters : item.ranked) ?? 0;
}

export type QueueView = 'list' | 'gallery';

export const QUEUE_VIEWS: readonly { value: QueueView; label: string; icon: string }[] = [
	{ value: 'list', label: 'List', icon: 'list' },
	{ value: 'gallery', label: 'Gallery', icon: 'grid' }
];

export const queueView = persisted<QueueView>('marquee:review-view', 'list');

/** The view a stored value names. Anything but `gallery` (an old or hand-edited value) is
 *  the list, which is how the queue first opens. */
export function asQueueView(value: unknown): QueueView {
	return value === 'gallery' ? 'gallery' : 'list';
}
