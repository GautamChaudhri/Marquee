import { describe, expect, it } from 'vitest';
import type { SystemInfo, WorkerInfo } from '#lib/api/types.ts';
import { countsLine, pathsNote, problems } from './system';

function system(overrides: Partial<SystemInfo> = {}): SystemInfo {
	return {
		version: '0.1.0',
		environment: 'development',
		schema: { current: '0005', head: '0005', at_head: true },
		settings: {
			deploy_policy: 'off',
			run_new_movies: false,
			sync_interval_minutes: 360,
			movie_roots: ['/movies'],
			data_dir: '/data'
		},
		library: {
			movies: 1,
			movies_with_file: 1,
			posters: {},
			runs: {},
			masked_runs: {},
			deployments: 0,
			exemplars: {},
			preference_events: 0
		},
		models: { manifest: 'found', files: [] },
		last_sync: null,
		backups: {
			interval_hours: 24,
			keep: 14,
			count: 2,
			total_bytes: 3072,
			newest_at: '2026-11-24T09:00:00Z',
			newest_size_bytes: 2048,
			stale: false,
			last_job: null
		},
		retention: {
			interval_hours: 24,
			days: 90,
			last_job: null,
			freed_items: null,
			freed_bytes: null,
			freed_at: null
		},
		storage: {
			runs: 0,
			backups: 0,
			cache: 0,
			ml: 0,
			models: 0,
			thumbnails: 0,
			poster_backups: 0,
			deployed_backups: 0,
			db_dumps: 0,
			measured_at: '2026-11-24T12:00:00Z'
		},
		...overrides
	};
}

const running: WorkerInfo = {
	running: true,
	since: null,
	queued: 0,
	running_jobs: 0,
	failed: 0,
	state: 'standby',
	gpu: 'asleep',
	gpu_since: null,
	issues: [],
	issues_total: 0,
	active: []
};

describe('problems', () => {
	it('finds none on a healthy installation', () => {
		expect(problems(system(), running)).toEqual([]);
		expect(problems(system(), null)).toEqual([]);
	});

	it('names a schema behind the code, a missing model, and a stopped worker', () => {
		const found = problems(
			system({
				schema: { current: '0004', head: '0005', at_head: false },
				models: {
					manifest: 'found',
					files: [
						{
							item: 'clip',
							path: 'models/clip.onnx',
							kind: 'file',
							present: false,
							size_bytes: null,
							expected_size_bytes: 3
						}
					]
				}
			}),
			{ ...running, running: false }
		);
		expect(found).toEqual([
			{ text: 'Database schema at 0004 (needs 0005). See the README.' },
			{ text: 'Model file missing: models/clip.onnx. See the README.' },
			{
				text: 'Worker stopped; queued jobs will not run. See the README.',
				href: '/activity',
				linkLabel: 'View in Activity'
			}
		]);
	});

	it('asks for a restart of the container in production', () => {
		const found = problems(
			system({
				environment: 'production',
				schema: { current: '0004', head: '0005', at_head: false },
				models: { manifest: 'missing', files: [] }
			}),
			{ ...running, running: false }
		);
		expect(found).toEqual([
			{
				text: 'Database schema at 0004 (needs 0005). Restart the Marquee container.'
			},
			{ text: 'Model manifest missing. Restart the Marquee container.' },
			{
				text: 'Worker stopped; queued jobs will not run. Restart the Marquee container.',
				href: '/activity',
				linkLabel: 'View in Activity'
			}
		]);
	});

	it('counts the open issues the header counts', () => {
		expect(problems(system(), { ...running, issues_total: 1 })).toEqual([
			{ text: 'Issues: 1.', href: '/activity', linkLabel: 'View in Activity' }
		]);
	});

	it('names a missing or unreadable manifest', () => {
		expect(problems(system({ models: { manifest: 'missing', files: [] } }), running)).toEqual([
			{ text: 'Model manifest missing. See the README.' }
		]);
		expect(problems(system({ models: { manifest: 'unreadable', files: [] } }), running)).toEqual([
			{ text: 'Model manifest unreadable.' }
		]);
	});

	it('names an overdue or missing dump and links failed backup or retention jobs', () => {
		const base = system();
		const found = problems(
			system({
				backups: { ...base.backups, stale: true, last_job: job('failed', 42) },
				retention: { ...base.retention, last_job: job('failed', 43) }
			}),
			running
		);
		expect(found).toHaveLength(3);
		expect(found[0].text).toMatch(/^Database dump overdue \(last: .*, > 48 h\)\.$/);
		expect(found[0].href).toBe('/settings?tab=backups');
		expect(found[1]).toEqual({
			text: 'Last database backup failed (job 42).',
			href: '/activity?job=42',
			linkLabel: 'View in Activity'
		});
		expect(found[2]).toEqual({
			text: 'Last retention pass failed (job 43).',
			href: '/activity?job=43',
			linkLabel: 'View in Activity'
		});
		const none = problems(
			system({ backups: { ...base.backups, stale: true, newest_at: null, count: 0 } }),
			running
		);
		expect(none).toEqual([
			{
				text: 'No database dump yet.',
				href: '/settings?tab=backups',
				linkLabel: 'Backups and storage'
			}
		]);
		expect(
			problems(system({ backups: { ...base.backups, last_job: job('succeeded', 40) } }), running)
		).toEqual([]);
	});

	const job = (state: 'failed' | 'succeeded', job_id: number) => ({
		job_id,
		state,
		created_at: '2026-11-24T12:00:00Z',
		finished_at: '2026-11-24T12:00:00Z'
	});
});

describe('counts and paths', () => {
	it('maps raw counts to display labels', () => {
		expect(countsLine({ library: 147, marquee: 1 })).toBe('Yours: 147 · Marquee: 1');
		expect(countsLine({ completed: 27, cancelled: 1 })).toBe('Completed: 27 · Canceled: 1');
		expect(countsLine({})).toBe('None');
	});

	it('names the host folders in production, where the paths are the containers’', () => {
		expect(pathsNote('production')).toContain('Container paths.');
		expect(pathsNote('production')).toContain('MOVIE_LIBRARY_HOST_PATH');
		expect(pathsNote('production')).toContain('MARQUEE_DATA_HOST_PATH');
		expect(pathsNote('development')).toBeNull();
	});
});
