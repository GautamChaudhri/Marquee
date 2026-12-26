/** Run `task` now and then again `intervalMs` after each run ends, until stopped. A run that
 *  is still going is never overlapped by the next, and a failure does not stop the loop. */
export function poll(task: () => unknown, intervalMs: number): () => void {
	let stopped = false;
	let timer: ReturnType<typeof setTimeout> | undefined;

	const run = async () => {
		if (stopped) return;
		try {
			await task();
		} catch {
			// The task reports its own failures; the loop goes on.
		}
		if (!stopped) timer = setTimeout(run, intervalMs);
	};
	void run();

	return () => {
		stopped = true;
		if (timer !== undefined) clearTimeout(timer);
	};
}

/** Read something again and again while the tab is shown: `waitMs()` after each read ends, and
 *  once as soon as a hidden tab shows again. A hidden tab reads nothing. `now` reads at once,
 *  whoever looks: the page's own first read, a "Try again", a change it made.
 *
 *  `read` is told whether it runs by itself (`quiet`), so that such a read can leave the page
 *  as it is when it fails. Two reads can be under way together (`now` never waits), so `read`
 *  must drop an answer older than one it already used. */
export function follow(
	read: (quiet: boolean) => Promise<unknown>,
	waitMs: () => number
): { now: () => Promise<void>; stop: () => void } {
	let stopped = false;
	let timer: ReturnType<typeof setTimeout> | undefined;

	const run = async (quiet: boolean) => {
		if (stopped) return;
		clearTimeout(timer);
		try {
			await read(quiet);
		} catch {
			// The read reports its own failures; the loop goes on.
		}
		clearTimeout(timer);
		if (!stopped) timer = setTimeout(again, waitMs());
	};
	// Hidden: nothing is read and nothing is set; the tab's return starts it again.
	const again = () => {
		if (!document.hidden) void run(true);
	};
	document.addEventListener('visibilitychange', again);

	return {
		now: () => run(false),
		stop: () => {
			stopped = true;
			clearTimeout(timer);
			document.removeEventListener('visibilitychange', again);
		}
	};
}
