// The fake backend's taste map: made-up points with clear clumps, every case the page has to
// handle (more than seven genres, a movie with no genre, a disliked poster, a missing
// measured value, posters with and without a landing), at any count. With FAKE_MAP_FIXTURE
// set to a folder holding `map.json` (a GET /api/taste/map answer) and `thumbs/<id>.jpg`, the
// ready map is that answer and its posters are those pictures (real-data screenshots; the
// folder is never committed).
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const FIXTURE = process.env.FAKE_MAP_FIXTURE ?? '';
const fixture =
	FIXTURE && existsSync(join(FIXTURE, 'map.json'))
		? JSON.parse(readFileSync(join(FIXTURE, 'map.json'), 'utf8'))
		: null;

const GENRES = [
	'Horror',
	'Drama',
	'Science Fiction',
	'Comedy',
	'Action',
	'Thriller',
	'Animation',
	'Crime',
	'Romance',
	'Western'
];
const GROUP_NAMES = [
	'Horror and Thriller',
	'Drama and Romance',
	'Science Fiction and Action',
	'Comedy and Animation',
	'Crime and Drama',
	'Western and Action'
];

/** A small seeded random number generator, so every reset draws the same map. */
function random(seed) {
	let s = seed >>> 0;
	return () => {
		s = (s + 0x6d2b79f5) >>> 0;
		let t = s;
		t = Math.imul(t ^ (t >>> 15), t | 1);
		t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}

const round = (v, d) => Math.round(v * 10 ** d) / 10 ** d;

function nearestOf(points, k) {
	// The k nearest by 3D distance, kept in a small sorted list while scanning.
	const out = [];
	for (let i = 0; i < points.length; i += 1) {
		const a = points[i].pos3;
		const best = [];
		for (let j = 0; j < points.length; j += 1) {
			if (j === i) continue;
			const b = points[j].pos3;
			const d = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
			if (best.length < k || d < best[best.length - 1][1]) {
				best.push([j, d]);
				best.sort((x, y) => x[1] - y[1]);
				if (best.length > k) best.pop();
			}
		}
		out.push(best);
	}
	return out;
}

const LANDINGS = [
	{ outcome: 'ranked', card: 1, same_design: true },
	{ outcome: 'ranked', card: 2, same_design: false },
	{ outcome: 'ranked', card: 4, same_design: false },
	{ outcome: 'ranked', card: 9, same_design: false },
	{ outcome: 'gated', card: null, same_design: null },
	{ outcome: 'not_offered', card: null, same_design: null }
];

/** `count` made-up points in six clumps. Point 0 has no genre, point 1 no year, point 2 no
 *  darkness, the last point is a disliked poster, and every fourth point has no landing. */
export function makePoints(count) {
	const rand = random(count * 7919 + 13);
	const centres = Array.from({ length: 6 }, (_, c) => {
		const a = (c / 6) * Math.PI * 2;
		return [Math.cos(a) * 0.62, Math.sin(a) * 0.62, ((c % 3) - 1) * 0.5];
	});
	const spread = count > 500 ? 0.2 : 0.13;
	const points = [];
	for (let i = 0; i < count; i += 1) {
		const clump = i % 6;
		const [cx, cy, cz] = centres[clump];
		const nx = (rand() - 0.5) * 2 * spread;
		const ny = (rand() - 0.5) * 2 * spread;
		const nz = (rand() - 0.5) * 2 * spread;
		const liked = i !== count - 1;
		const genreIndex = rand() < 0.75 ? clump : Math.floor(rand() * GENRES.length);
		const genres = i === 0 ? [] : [GENRES[genreIndex], GENRES[(genreIndex + 3) % GENRES.length]];
		const id = 1000 + i;
		points.push({
			exemplar_id: id,
			movie_id: (i % 60) + 1,
			title: i === 0 ? 'Untitled Mystery' : `Poster ${String(i).padStart(4, '0')}`,
			year: i === 1 ? null : 1950 + ((i * 7) % 75),
			genres,
			liked,
			source: !liked ? 'feedback' : i % 9 === 4 ? 'feedback' : 'seed',
			event_id: !liked || i % 9 === 4 ? 5 : null,
			state: 'active',
			ended_by_event_id: null,
			image_url: `/api/taste/exemplars/${id}/image`,
			pos2: [round(cx + nx, 4), round(cy + ny, 4)],
			pos3: [round(cx * 0.9 + nx, 4), round(cy * 0.9 + ny * 0.8, 4), round(cz + nz, 4)],
			group: clump,
			measures: {
				darkness: !liked || i === 2 ? null : round(0.1 + ((i * 37) % 80) / 100, 4),
				global_colorfulness: liked ? round(10 + ((i * 53) % 140), 4) : null,
				aesthetic: liked ? round(3 + ((i * 29) % 35) / 10, 4) : null,
				face_count: liked ? (i * 3) % 5 : null
			},
			nearest: [],
			landing: !liked || i % 4 === 3 ? null : LANDINGS[i % LANDINGS.length]
		});
	}
	const nearest = nearestOf(points, Math.min(8, count - 1));
	points.forEach((p, i) => {
		p.nearest = nearest[i].map(([j, d]) => ({
			exemplar_id: points[j].exemplar_id,
			similarity: round(Math.max(0, 0.95 - Math.sqrt(d) / 2), 3)
		}));
	});
	return points;
}

const cache = new Map();

/** The modes that serve an older map (`current: false`): a build running, a build that
 *  failed, or no build at all. */
export const STALE = ['stale', 'stale_failed', 'stale_idle'];

/** The map answer of the fake, by mode: `ready`, `stale` (an older map, a build running),
 *  `stale_failed` (an older map, its new build failed), `stale_idle` (an older map, nothing
 *  queued), `none`, `running` and `failed` (no map, a build running or failed), `too_few`,
 *  `no_profile`. `job` is the newest taste_map job, or null. */
export function mapAnswer(mode, count, job, publicJob) {
	const empty = {
		state: mode === 'too_few' || mode === 'no_profile' ? mode : 'none',
		current: false,
		job: job && ['queued', 'running', 'failed'].includes(job.state) ? publicJob(job) : null,
		method: null,
		fallback: null,
		built_at: null,
		profile_id: null,
		left_out: 0,
		points: [],
		groups: [],
		evaluation: null
	};
	if (!['ready', ...STALE].includes(mode)) return empty;
	const shownJob =
		mode !== 'ready' && job && ['queued', 'running', 'failed'].includes(job.state)
			? publicJob(job)
			: null;
	if (fixture) return { ...fixture, current: mode === 'ready', job: shownJob };
	if (!cache.has(count)) cache.set(count, makePoints(count));
	const points = cache.get(count);
	const groups = GROUP_NAMES.map((name, id) => ({
		id,
		name,
		size: points.filter((p) => p.group === id).length
	})).filter((g) => g.size > 0);
	return {
		state: 'ready',
		current: mode === 'ready',
		job: shownJob,
		method: count >= 20 ? 'umap' : 'pca',
		fallback: null,
		built_at: '2026-11-28T09:30:00Z',
		profile_id: 4,
		left_out: 1,
		points,
		groups,
		evaluation: { id: 5, finished_at: '2026-11-25T18:00:00Z' }
	};
}

/** A real thumbnail for an exemplar of the fixture, or null. */
export function fixtureImage(id) {
	if (!FIXTURE) return null;
	const path = join(FIXTURE, 'thumbs', `${id}.jpg`);
	return existsSync(path) ? readFileSync(path) : null;
}
