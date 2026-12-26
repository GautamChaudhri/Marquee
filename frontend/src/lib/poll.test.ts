import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { follow, poll } from './poll';

beforeEach(() => {
	vi.useFakeTimers();
});
afterEach(() => {
	vi.useRealTimers();
});

describe('poll', () => {
	it('runs now, then again after each run ends, until stopped', async () => {
		const task = vi.fn();
		const stop = poll(task, 1000);
		await vi.advanceTimersByTimeAsync(0);
		expect(task).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(2500);
		expect(task).toHaveBeenCalledTimes(3);
		stop();
		await vi.advanceTimersByTimeAsync(5000);
		expect(task).toHaveBeenCalledTimes(3);
	});

	it('never overlaps a slow run and keeps going after a failure', async () => {
		let running = 0;
		let most = 0;
		const task = vi.fn(async () => {
			running += 1;
			most = Math.max(most, running);
			await new Promise((resolve) => setTimeout(resolve, 3000));
			running -= 1;
			throw new Error('a failed run');
		});
		const stop = poll(task, 1000);
		await vi.advanceTimersByTimeAsync(9000);
		stop();
		expect(most).toBe(1);
		expect(task.mock.calls.length).toBeGreaterThanOrEqual(2);
	});
});

describe('follow', () => {
	/** The tab: hidden or shown, and saying so when it changes. */
	const tab = Object.assign(new EventTarget(), { hidden: false });
	const turn = async (hidden: boolean) => {
		tab.hidden = hidden;
		tab.dispatchEvent(new Event('visibilitychange'));
		await vi.advanceTimersByTimeAsync(0);
	};

	beforeEach(() => {
		tab.hidden = false;
		vi.stubGlobal('document', tab);
	});
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('reads when told to, then again after the wait each read leaves', async () => {
		let wait = 4000;
		const read = vi.fn(async () => {});
		const list = follow(read, () => wait);
		await vi.advanceTimersByTimeAsync(60_000);
		expect(read).not.toHaveBeenCalled();

		await list.now();
		await vi.advanceTimersByTimeAsync(3999);
		expect(read.mock.calls).toEqual([[false]]);
		wait = 15_000;
		await vi.advanceTimersByTimeAsync(1);
		expect(read.mock.calls).toEqual([[false], [true]]);
		await vi.advanceTimersByTimeAsync(14_999);
		expect(read).toHaveBeenCalledTimes(2);
		await vi.advanceTimersByTimeAsync(1);
		expect(read).toHaveBeenCalledTimes(3);
		list.stop();
	});

	it('reads nothing while the tab is hidden, and once when it shows again', async () => {
		const read = vi.fn(async () => {});
		const list = follow(read, () => 4000);
		await list.now();
		await turn(true);
		await vi.advanceTimersByTimeAsync(60_000);
		expect(read).toHaveBeenCalledTimes(1);

		await turn(false);
		expect(read.mock.calls).toEqual([[false], [true]]);
		await vi.advanceTimersByTimeAsync(3999);
		expect(read).toHaveBeenCalledTimes(2);
		await vi.advanceTimersByTimeAsync(1);
		expect(read).toHaveBeenCalledTimes(3);
		list.stop();
	});

	it('keeps one timer whoever asks, and goes on after a failure', async () => {
		const read = vi.fn(async () => {
			throw new Error('no answer');
		});
		const list = follow(read, () => 4000);
		await Promise.all([list.now(), list.now()]);
		await vi.advanceTimersByTimeAsync(2000);
		await list.now();
		expect(read).toHaveBeenCalledTimes(3);
		await vi.advanceTimersByTimeAsync(4000);
		expect(read).toHaveBeenCalledTimes(4);
		list.stop();
	});

	it('stops for good, in the middle of a read too', async () => {
		let answer = () => {};
		const read = vi.fn(() => new Promise<void>((resolve) => (answer = resolve)));
		const list = follow(read, () => 4000);
		void list.now();
		list.stop();
		answer();
		await vi.advanceTimersByTimeAsync(60_000);
		await turn(false);
		await list.now();
		expect(read).toHaveBeenCalledTimes(1);
	});
});
