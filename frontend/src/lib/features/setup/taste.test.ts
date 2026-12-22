import { describe, expect, it } from 'vitest';
import { BUILDING, READING, postersRead, seedStage, sentence, wallTiles } from './taste';

const job = (state: string, message: string | null = null, current: number | null = null) =>
	({
		state,
		progress: message === null ? null : { current, total: 9, message }
	}) as Parameters<typeof seedStage>[0];

describe('the seed job', () => {
	it('is reading while its progress says so, and building after', () => {
		expect(seedStage(null)).toBeNull();
		expect(seedStage(job('queued'))).toBe('queued');
		expect(seedStage(job('running', READING, 3))).toBe('reading');
		expect(seedStage(job('running', BUILDING, 1))).toBe('building');
		expect(seedStage(job('running'))).toBe('building');
		expect(seedStage(job('succeeded'))).toBe('built');
		expect(seedStage(job('failed'))).toBe('failed');
		expect(seedStage(job('cancelled'))).toBe('failed');
	});

	it('has read every poster once it is building', () => {
		expect(postersRead(job('running', READING, 3), 9)).toBe(3);
		expect(postersRead(job('running', READING, 12), 9)).toBe(9);
		expect(postersRead(job('running', BUILDING, 1), 9)).toBe(9);
		expect(postersRead(job('queued'), 9)).toBe(0);
	});
});

describe('the wall', () => {
	it('shows every poster of a small library, in reading order', () => {
		expect(wallTiles([5, 6, 7])).toEqual([
			{ id: 5, place: 0 },
			{ id: 6, place: 1 },
			{ id: 7, place: 2 }
		]);
	});

	it('spreads its tiles evenly over a large library', () => {
		const ids = Array.from({ length: 100 }, (_, n) => n + 1);
		const tiles = wallTiles(ids, 4);
		expect(tiles.map((t) => t.place)).toEqual([0, 25, 50, 75]);
		expect(tiles.map((t) => t.id)).toEqual([1, 26, 51, 76]);
	});
});

it('writes a refusal as a sentence', () => {
	expect(sentence('the database holds no movies')).toBe('The database holds no movies.');
	expect(sentence('Built.')).toBe('Built.');
});
