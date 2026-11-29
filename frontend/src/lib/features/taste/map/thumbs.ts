/** The taste map's thumbnails: loaded only for posters on screen, at most six at a time,
 *  nearest the view's centre first, and at most `limit` kept, the least recently drawn
 *  dropped first. A thumbnail that fails to load stays a disc; nothing retries it. */

type Entry =
	| { state: 'loading' }
	| { state: 'ready'; image: HTMLImageElement; drawn: number }
	| { state: 'failed' };

export class Thumbnails {
	#entries = new Map<number, Entry>();
	#wanted: { id: number; url: string; distance: number }[] = [];
	#inFlight = 0;
	#frame = 0;
	readonly #limit: number;
	readonly #parallel: number;
	readonly #onLoad: () => void;

	constructor(onLoad: () => void, limit = 400, parallel = 6) {
		this.#onLoad = onLoad;
		this.#limit = limit;
		this.#parallel = parallel;
	}

	/** Called at the start of each drawn frame. */
	beginFrame(): void {
		this.#frame += 1;
		this.#wanted = [];
	}

	/** The image for `id` if it is ready (and marks it drawn); otherwise asks for it, with its
	 *  distance from the view's centre deciding the order, and returns null. */
	get(id: number, url: string, distance: number): HTMLImageElement | null {
		const entry = this.#entries.get(id);
		if (entry?.state === 'ready') {
			entry.drawn = this.#frame;
			return entry.image;
		}
		if (!entry) this.#wanted.push({ id, url, distance });
		return null;
	}

	/** Called at the end of each drawn frame: start the nearest wanted loads. */
	endFrame(): void {
		if (this.#wanted.length === 0 || this.#inFlight >= this.#parallel) return;
		this.#wanted.sort((a, b) => a.distance - b.distance);
		for (const want of this.#wanted) {
			if (this.#inFlight >= this.#parallel) break;
			if (this.#entries.has(want.id)) continue;
			this.#load(want.id, want.url);
		}
	}

	get size(): number {
		let ready = 0;
		for (const entry of this.#entries.values()) if (entry.state === 'ready') ready += 1;
		return ready;
	}

	#load(id: number, url: string): void {
		this.#entries.set(id, { state: 'loading' });
		this.#inFlight += 1;
		const image = new Image();
		image.decoding = 'async';
		image.onload = () => {
			this.#inFlight -= 1;
			this.#entries.set(id, { state: 'ready', image, drawn: this.#frame });
			this.#evict();
			this.#onLoad();
		};
		image.onerror = () => {
			this.#inFlight -= 1;
			this.#entries.set(id, { state: 'failed' });
			this.#onLoad();
		};
		image.src = url;
	}

	#evict(): void {
		const ready = [...this.#entries.entries()].filter(
			(e): e is [number, Extract<Entry, { state: 'ready' }>] => e[1].state === 'ready'
		);
		if (ready.length <= this.#limit) return;
		ready.sort((a, b) => a[1].drawn - b[1].drawn);
		for (const [id] of ready.slice(0, ready.length - this.#limit)) this.#entries.delete(id);
	}
}
