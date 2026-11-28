/** The owner's answers, newest first, with what each changed in the profile and Undo. The
 *  page keeps one of five rows; the Answers popup keeps one that loads more as it scrolls.
 *
 *  What an answer changed is read from that movie's exemplars (one call per movie among the
 *  rows shown, kept until an undo changes that movie). */
import { api, call } from '#lib/api/client.ts';
import type { Exemplar, FeedbackListItem } from '#lib/api/types.ts';
import { movieLabel } from '#lib/features/review/review.ts';

export class AnswerFeed {
	items = $state<FeedbackListItem[] | null>(null);
	total = $state(0);
	error = $state<string | null>(null);
	loading = $state(false);
	busy = $state<number | null>(null);
	note = $state<{ text: string; movieId: number } | null>(null);
	undoError = $state<string | null>(null);
	exemplars = $state<Record<number, Exemplar[]>>({});
	#pageSize: number;
	#pages = 0;
	#generation = 0;

	constructor(pageSize: number) {
		this.#pageSize = pageSize;
	}

	get more(): boolean {
		return this.items !== null && this.items.length < this.total;
	}

	/** Read the first page again, dropping any page still on its way. */
	async reload() {
		this.#generation += 1;
		this.#pages = 0;
		this.loading = false;
		await this.#load(this.#generation, true);
	}

	/** Read the next page. */
	async loadMore() {
		if (this.loading || !this.more) return;
		await this.#load(this.#generation, false);
	}

	async #load(generation: number, first: boolean) {
		this.loading = true;
		this.error = null;
		const page = first ? 1 : this.#pages + 1;
		const result = await call(
			api.GET('/api/feedback', { params: { query: { page, page_size: this.#pageSize } } })
		);
		if (generation !== this.#generation) return;
		this.loading = false;
		if (!result.ok) {
			this.error = result.message;
			return;
		}
		this.#pages = page;
		this.total = result.data.total;
		this.items = first ? result.data.items : [...(this.items ?? []), ...result.data.items];
		await this.#readExemplars(result.data.items.map((item) => item.movie_id));
	}

	async #readExemplars(movieIds: number[]) {
		const wanted = movieIds.filter(
			(id, i) => movieIds.indexOf(id) === i && !(id in this.exemplars)
		);
		await Promise.all(
			wanted.map(async (movieId) => {
				const result = await call(
					api.GET('/api/taste/exemplars', {
						params: { query: { movie_id: movieId, page_size: 200 } }
					})
				);
				if (result.ok) this.exemplars = { ...this.exemplars, [movieId]: result.data.items };
			})
		);
	}

	/** Undo an answer. The library is left alone, and the note says how to put the poster
	 *  back. `onChanged` runs once the list has been read again. */
	async undo(item: FeedbackListItem, onChanged: () => void) {
		this.busy = item.id;
		this.note = null;
		this.undoError = null;
		const result = await call(
			api.POST('/api/feedback/{event_id}/revoke', { params: { path: { event_id: item.id } } })
		);
		this.busy = null;
		if (!result.ok) {
			this.undoError = result.message;
			return;
		}
		this.note = {
			text: `Answer ${item.id} on ${movieLabel(item)} was undone. The poster in the folder was not put back.`,
			movieId: item.movie_id
		};
		this.forget(item.movie_id);
		await this.reload();
		onChanged();
	}

	/** Read a movie's exemplars afresh next time (after an undo elsewhere changed them). */
	forget(movieId?: number) {
		if (movieId === undefined) {
			this.exemplars = {};
			return;
		}
		this.exemplars = Object.fromEntries(
			Object.entries(this.exemplars).filter(([id]) => Number(id) !== movieId)
		);
	}
}
