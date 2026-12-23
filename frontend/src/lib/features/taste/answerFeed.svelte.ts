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
	note = $state<{ text: string; movieId: number; canRestore: boolean } | null>(null);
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
		// What failed was said of the rows that stood here before.
		this.undoError = null;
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
		if (wanted.length === 0) return;
		const result = await call(
			api.GET('/api/taste/exemplars', {
				params: { query: { movie_ids: wanted, page_size: 200 } }
			})
		);
		if (!result.ok) return;
		const grouped: Record<number, Exemplar[]> = Object.fromEntries(wanted.map((id) => [id, []]));
		for (const item of result.data.items) {
			if (item.movie_id in grouped) grouped[item.movie_id]!.push(item);
		}
		this.exemplars = { ...this.exemplars, ...grouped };
	}

	/** Undo an answer. The library is left alone, and the note says how to put the poster
	 *  back when the undone action could have deployed one. `onChanged` runs once the list
	 *  has been read again. */
	async undo(item: FeedbackListItem, onChanged: () => void) {
		if (this.busy !== null) return;
		this.busy = item.id;
		this.note = null;
		this.undoError = null;
		const result = await call(
			api.POST('/api/feedback/{event_id}/revoke', { params: { path: { event_id: item.id } } })
		);
		if (!result.ok) {
			this.busy = null;
			this.undoError = result.message;
			return;
		}
		this.note = {
			text: `Answer ${item.id}: Undone · ${movieLabel(item)} · Current poster: Unchanged`,
			movieId: item.movie_id,
			canRestore: item.action !== 'reject' && item.action !== 'remove'
		};
		this.forget(item.movie_id);
		// The rows say the answer still stands until they are read again.
		await this.reload();
		this.busy = null;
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
