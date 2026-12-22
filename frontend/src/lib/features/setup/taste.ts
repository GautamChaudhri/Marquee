/** Step 5's taste profile panel: which stage the seed job is at, and the small wall of
 *  library posters that fills as the job reads them. */
import type { Job } from '#lib/api/types.ts';

/** The two messages a `taste_seed` job's progress carries (`marquee/taste/seed.py`). */
export const READING = 'Reading library posters';
export const BUILDING = 'Building the profile';

/** How many posters the wall shows at most (two rows of 16, or four of 8 on a phone); a
 *  larger library is sampled evenly. */
export const WALL_SIZE = 32;

export type SeedStage = 'queued' | 'reading' | 'building' | 'built' | 'failed';

export function seedStage(job: Pick<Job, 'state' | 'progress'> | null): SeedStage | null {
	if (job === null) return null;
	switch (job.state) {
		case 'queued':
			return 'queued';
		case 'running':
			return job.progress?.message === READING ? 'reading' : 'building';
		case 'succeeded':
			return 'built';
		default:
			return 'failed';
	}
}

/** The wall's tiles: up to `size` of the movies a seed reads, spread evenly over them, each
 *  with its place in the reading order. */
export function wallTiles(
	movieIds: readonly number[],
	size = WALL_SIZE
): { id: number; place: number }[] {
	const count = Math.min(size, movieIds.length);
	return Array.from({ length: count }, (_, n) => {
		const place = Math.floor((n * movieIds.length) / count);
		return { id: movieIds[place]!, place };
	});
}

/** How many posters the job has read: all of them once it is building or built. */
export function postersRead(job: Pick<Job, 'state' | 'progress'> | null, total: number): number {
	const stage = seedStage(job);
	if (stage === 'building' || stage === 'built') return total;
	if (stage === 'reading') return Math.min(total, job?.progress?.current ?? 0);
	return 0;
}

/** A refusal from the API as the page shows it: its first letter capitalised. */
export function sentence(text: string): string {
	const line = text.charAt(0).toUpperCase() + text.slice(1);
	return /[.!?]$/.test(line) ? line : `${line}.`;
}
