import { describe, expect, it } from 'vitest';
import { formatSeconds } from '#lib/format.ts';
import type { Job, WorkerIssue } from '#lib/api/types.ts';
import {
	activeLine,
	badgeLine,
	batchName,
	batchResult,
	batchSegments,
	batchSize,
	byDay,
	dayHeader,
	gpuLine,
	issueLine,
	jobSeconds,
	kindsFor,
	localDay,
	paramsFromView,
	remainingSeconds,
	resultLine,
	RUN_KINDS,
	slowMark,
	stageCount,
	stageParts,
	stateChip,
	viewFromParams,
	waitedSeconds,
	workerView
} from './activity';

const KINDS = ['library_sync', 'poster_run', 'poster_run_masked', 'db_backup', 'batch'];

function job(over: Partial<Job> = {}): Job {
	return {
		id: 1,
		kind: 'library_sync',
		job_class: 'network',
		state: 'succeeded',
		priority: 0,
		payload: {},
		result: null,
		error: null,
		progress: null,
		attempt: 1,
		max_attempts: 1,
		run_after: '2026-12-18T10:00:00Z',
		dedupe_key: null,
		parent_id: null,
		cancel_requested: false,
		created_at: '2026-12-18T10:00:00Z',
		updated_at: '2026-12-18T10:00:00Z',
		started_at: '2026-12-18T10:00:00Z',
		finished_at: '2026-12-18T10:00:18Z',
		subject: null,
		dismissed_at: null,
		children: null,
		counts_as_issue: false,
		...over
	};
}

describe('the worker state', () => {
	const info = { state: 'standby' as const, issues_total: 0, running_jobs: 0, queued: 0 };

	it('gives a word and a colour for each state', () => {
		expect(workerView(info, false)).toMatchObject({ word: 'Standby', tone: 'good' });
		expect(workerView({ ...info, issues_total: 2 }, false)).toMatchObject({
			word: 'Attention',
			tone: 'warn',
			issues: 2
		});
		expect(workerView({ ...info, state: 'running', running_jobs: 1 }, false)).toMatchObject({
			word: 'Running',
			tone: 'info'
		});
		expect(workerView({ ...info, state: 'offline', queued: 3 }, false)).toMatchObject({
			word: 'Offline',
			tone: 'bad',
			queued: 3
		});
		expect(workerView(info, true)).toMatchObject({ word: 'Unreachable', tone: 'bad' });
		expect(workerView(null, false)).toMatchObject({ word: '…', tone: 'muted' });
	});

	it('stays blue while a job runs, with the issues beside it', () => {
		const view = workerView({ ...info, state: 'running', running_jobs: 1, issues_total: 3 }, false);
		expect(view).toMatchObject({ word: 'Running', tone: 'info', issues: 3 });
	});

	it('words the badge', () => {
		const running = workerView(
			{ state: 'running', issues_total: 2, running_jobs: 1, queued: 5 },
			false
		);
		expect(badgeLine(running)).toEqual({
			label: 'Worker: Running',
			detail: 'Queued: 5',
			title: 'Worker: Running · Queued: 5 · Issues: 2'
		});
		expect(badgeLine(workerView(null, true))).toEqual({
			label: 'Worker: Unreachable',
			detail: '',
			title: 'Worker: Unreachable'
		});
	});

	it('says how many jobs wait only while some do, whatever the state', () => {
		expect(badgeLine(workerView(info, false))).toEqual({
			label: 'Worker: Standby',
			detail: '',
			title: 'Worker: Standby'
		});
		expect(badgeLine(workerView({ ...info, state: 'running', running_jobs: 1 }, false))).toEqual({
			label: 'Worker: Running',
			detail: '',
			title: 'Worker: Running'
		});
		expect(badgeLine(workerView({ ...info, state: 'offline', queued: 5 }, false))).toEqual({
			label: 'Worker: Offline',
			detail: 'Queued: 5',
			title: 'Worker: Offline · Queued: 5'
		});
		expect(badgeLine(workerView(null, false)).title).toBe('Worker: …');
	});

	it('words the GPU', () => {
		expect(gpuLine({ gpu: 'loaded' })).toBe('GPU models: Loaded');
		expect(gpuLine({ gpu: 'asleep' })).toBe('GPU models: Not loaded');
		expect(gpuLine({ gpu: null })).toBeNull();
		expect(gpuLine(null)).toBeNull();
	});
});

describe('durations', () => {
	it('reads seconds in words', () => {
		expect(formatSeconds(0.25)).toBe('0.3 s');
		expect(formatSeconds(18.4)).toBe('18 s');
		expect(formatSeconds(220)).toBe('3 min 40 s');
		expect(formatSeconds(120)).toBe('2 min');
		expect(formatSeconds(7500)).toBe('2 h 5 min');
		expect(formatSeconds(null)).toBe('—');
	});

	it('measures a job, a running job, and its wait', () => {
		expect(jobSeconds(job())).toBe(18);
		const running = job({ state: 'running', finished_at: null });
		expect(jobSeconds(running, Date.parse('2026-12-18T10:01:00Z'))).toBe(60);
		expect(jobSeconds(job({ state: 'queued', started_at: null, finished_at: null }))).toBeNull();
		expect(waitedSeconds(job({ started_at: '2026-12-18T10:00:05Z' }))).toBe(5);
	});

	it('marks a job far past its kind’s typical duration', () => {
		const typical = { library_sync: 18 };
		const slow = job({ finished_at: '2026-12-18T10:01:40Z' }); // 100 s: > 90 s, 82 s more
		expect(slowMark(slow, typical)).toBe('Typical run time: 18 s');
		const notEnough = job({ finished_at: '2026-12-18T10:01:20Z' }); // 80 s: < 5 × 18
		expect(slowMark(notEnough, typical)).toBeNull();
		// Five times a tiny typical, but not a minute more.
		expect(
			slowMark(job({ finished_at: '2026-12-18T10:00:05Z' }), { library_sync: 0.5 })
		).toBeNull();
		expect(slowMark(slow, {})).toBeNull();
	});

	it('estimates what is left of a batch once two have finished', () => {
		expect(remainingSeconds(100, 1, 10)).toBeNull();
		expect(remainingSeconds(100, 2, 10)).toBe(400);
		expect(remainingSeconds(100, 10, 10)).toBeNull();
	});

	it('leaves a long wait out of a batch’s remaining time', () => {
		// Two of four done, 251 s after the first start; a run takes about 20 s.
		expect(remainingSeconds(251, 2, 4, 20)).toBe(40);
		expect(remainingSeconds(44, 2, 4, 20)).toBe(44);
	});
});

describe('batches', () => {
	it('names a batch by what queued it', () => {
		expect(batchName(job({ payload: { evaluation_id: 5, movies: 148 } }))).toBe(
			'Blind evaluation 5'
		);
		expect(batchName(job({ payload: { scope: 'needs-poster', movies: 5 } }))).toBe('Run missing');
		expect(batchName(job({ payload: { scope: 'never-run', movies: 2 } }))).toBe('Run new movies');
		expect(batchName(job({ payload: { scope: 'jump-start', movies: 36 } }))).toBe('Jump start');
		expect(batchName(job({ payload: { movies: 21, rerun: true } }))).toBe('Rerun all');
		expect(batchName(job({ payload: { movies: 21 } }))).toBe('Run selected movies');
		expect(batchName(job({ payload: { scope: 'no-poster', movies: 5 } }))).toBe(
			'Run movies with no poster'
		);
		expect(batchName(job({ payload: { scope: 'all', movies: 5 } }))).toBe('Run all movies');
		expect(batchName(job({ payload: {} }))).toBe('Batch');
	});

	const children = { queued: 8, running: 1, succeeded: 12, failed: 0, cancelled: 0, total: 21 };

	it('counts its movies and draws its segments', () => {
		expect(batchSize(job({ children }))).toBe('Movies: 21');
		expect(batchSize(job({ payload: { movies: 1 } }))).toBe('Movies: 1');
		expect(batchSegments(children).map((s) => [s.state, s.count])).toEqual([
			['succeeded', 12],
			['running', 1],
			['queued', 8]
		]);
		expect(batchSegments(null)).toEqual([]);
	});

	it('words its result while running and when done', () => {
		expect(batchResult(job({ state: 'running', children })).text).toBe(
			'Succeeded: 12 · Running: 1 · Queued: 8'
		);
		// Each child once: the parts add up to the total, a part at zero left out.
		const mixed = { queued: 0, running: 1, succeeded: 1, failed: 0, cancelled: 1, total: 3 };
		expect(batchResult(job({ state: 'running', children: mixed })).text).toBe(
			'Succeeded: 1 · Running: 1 · Canceled: 1'
		);
		const some = { queued: 2, running: 1, succeeded: 3, failed: 1, cancelled: 1, total: 8 };
		expect(batchResult(job({ state: 'running', children: some })).text).toBe(
			'Succeeded: 3 · Running: 1 · Queued: 2 · Failed: 1 · Canceled: 1'
		);
		const started = { ...some, succeeded: 0, failed: 0, cancelled: 0, total: 3 };
		expect(batchResult(job({ state: 'running', children: started })).text).toBe(
			'Running: 1 · Queued: 2'
		);
		const done = { ...children, queued: 0, running: 0, succeeded: 20, failed: 1 };
		expect(batchResult(job({ state: 'failed', children: done }))).toEqual({
			text: 'Succeeded: 20 of 21 · Failed: 1',
			tone: 'bad'
		});
		const all = { ...done, succeeded: 21, failed: 0 };
		expect(batchResult(job({ children: all })).text).toBe('Succeeded: 21 of 21');
	});
});

describe('results', () => {
	const ok = (kind: string, result: unknown) => resultLine(job({ kind, result })).text;

	it('words every kind it knows', () => {
		expect(ok('poster_run', { counts: { ranked: 22, downloaded: 96 } })).toBe('Ranked: 22 of 96');
		expect(ok('poster_run', { run_type: 'unranked', posters: 83, designs: 31 })).toBe(
			'Posters: 83 · Designs: 31'
		);
		expect(ok('poster_run_masked', { counts: { ranked: 1, downloaded: 12 } })).toBe(
			'Ranked: 1 of 12'
		);
		expect(ok('library_sync', { movies_listed: 489, created: 1, updated: 2, retired: 0 })).toBe(
			'Movies: 489 · Changed: 3'
		);
		expect(ok('db_backup', { kept: 1, keep: 14 })).toBe('Backups kept: 1 · Limit: 14');
		expect(ok('db_backup', { keep: 14 })).toBe('Limit: 14');
		expect(ok('db_backup', { kind: 'manual' })).toBe('Manual backup');
		expect(ok('retention', { count: 0, bytes: 0 })).toBe('Deleted: 0');
		expect(ok('retention', { count: 4, bytes: 31_457_280 })).toBe('Deleted: 4 · Freed: 30.0 MB');
		expect(ok('health_check', { checks: 4, failed: 0 })).toBe('Checks passed: 4 of 4');
		expect(ok('poster_deploy', { outcome: 'written' })).toBe('Deployed');
		expect(ok('poster_deploy', { outcome: 'already_in_place' })).toBe('Already in place');
		expect(ok('poster_restore', { outcome: 'written' })).toBe('Restored');
		expect(ok('poster_restore', { outcome: 'removed' })).toBe('Restored');
		expect(ok('poster_recovery', { checked: 59, restored: 2, backfilled: 0 })).toBe(
			'Restored: 2 · Checked: 59'
		);
		expect(ok('poster_recovery', { checked: 59, restored: 1, backfilled: 14 })).toBe(
			'Restored: 1 · Backed up: 14'
		);
		expect(ok('taste_rebuild', { movies: 148 })).toBe('Posters: 148');
		expect(ok('taste_map', { rows: 148 })).toBe('Posters: 148');
	});

	it('shows nothing for a kind it does not know, or a job not finished', () => {
		expect(ok('gpu_selftest', { seconds: 1 })).toBe('');
		expect(resultLine(job({ state: 'running', result: null })).text).toBe('');
		expect(ok('poster_run', null)).toBe('');
	});

	it('gives a failed job its error and attempts, in the failed colour', () => {
		expect(
			resultLine(
				job({ state: 'failed', error: 'Radarr: Request timed out', attempt: 3, max_attempts: 3 })
			)
		).toEqual({ text: 'Radarr: Request timed out · Attempt: 3 of 3', tone: 'bad' });
		expect(resultLine(job({ state: 'failed', error: 'boom' })).text).toBe('Boom');
	});

	it('says what a job that stepped aside skipped', () => {
		expect(ok('poster_deploy', { skipped: 'Replaced by job 9' })).toBe(
			'Skipped: Replaced by job 9'
		);
		expect(ok('poster_deploy', { skipped: true, note: 'Deploy policy: Off' })).toBe(
			'Skipped: Deploy policy: Off'
		);
		// A sync names its reason in a field of its own.
		expect(ok('library_sync', { skipped: true, reason: 'Another library sync is running' })).toBe(
			'Skipped: Another library sync is running'
		);
	});
});

describe('a run’s stages', () => {
	const result = {
		stages: [
			{ stage: 'fetch', seconds: 2, survivors: 12 },
			{ stage: 'sha256', seconds: 0, survivors: 12 },
			{ stage: 'style-features', seconds: 1, survivors: 12 },
			{ stage: 'gate-style', seconds: 1, survivors: 10 },
			{ stage: 'ocr', seconds: 6, survivors: 1 }
		]
	};

	it('names each stage plainly, joins the two style steps, and shares the time', () => {
		const parts = stageParts(result);
		expect(parts.map((p) => p.name)).toEqual(['Download', 'Duplicates', 'Style', 'Reading text']);
		expect(parts.map((p) => p.seconds)).toEqual([2, 0, 2, 6]);
		expect(parts[3].share).toBe(0.6);
		expect(stageCount(parts[2])).toBe('Posters: 12 → 10');
		expect(stageCount(parts[0])).toBe('Posters: 12');
		expect(stageCount(parts[3])).toBe('Posters: 10 → 1');
		expect(stageParts({})).toEqual([]);
	});

	it('gives an unranked run the stages it ran, and no other', () => {
		const parts = stageParts({
			stages: [
				{ stage: 'fetch', seconds: 3, survivors: 84 },
				{ stage: 'sha256', seconds: 0, survivors: 83 },
				{ stage: 'designs', seconds: 1, survivors: 83 }
			]
		});
		expect(parts.map((p) => p.name)).toEqual(['Download', 'Duplicates', 'Designs']);
	});

	it('reads a running job’s stage from its progress', () => {
		expect(
			activeLine(
				job({
					kind: 'poster_run',
					subject: { movie_id: 1, title: 'Deadpool', year: 2016 },
					progress: { current: null, total: null, message: 'ocr start' }
				})
			)
		).toBe('Run · Deadpool (2016) · Reading text');
		expect(
			activeLine(
				job({
					kind: 'taste_map',
					progress: { current: null, total: null, message: 'Laying out the posters' }
				})
			)
		).toBe('Taste map · Laying out the posters');
	});
});

describe('day headers', () => {
	const now = new Date('2026-12-18T20:00:00Z');

	it('says Today, Yesterday, then the date', () => {
		expect(dayHeader('2026-12-18', now, 'UTC')).toBe('Today');
		expect(dayHeader('2026-12-17', now, 'UTC')).toBe('Yesterday');
		expect(dayHeader('2026-12-14', now, 'UTC')).toMatch(/Dec 14|14 Dec/);
		expect(dayHeader('2025-12-14', now, 'UTC')).toMatch(/2025/);
	});

	it('puts a job under its local day, in order', () => {
		expect(localDay('2026-12-18T07:30:00Z', 'America/Los_Angeles')).toBe('2026-12-17');
		const groups = byDay(
			[
				job({ id: 3, started_at: '2026-12-18T09:00:00Z' }),
				job({ id: 2, started_at: '2026-12-18T07:30:00Z' }),
				job({ id: 1, started_at: null, created_at: '2026-12-17T07:00:00Z' })
			],
			'America/Los_Angeles'
		);
		expect(groups.map((g) => [g.day, g.jobs.map((j) => j.id)])).toEqual([
			['2026-12-18', [3]],
			['2026-12-17', [2]],
			['2026-12-16', [1]]
		]);
	});

	it('give a day one group, though a retried job starts again among older ones', () => {
		const groups = byDay(
			[
				job({ id: 4, started_at: null, created_at: '2026-12-17T21:00:00Z' }),
				job({ id: 3, started_at: '2026-12-18T09:00:00Z' }),
				job({ id: 2, started_at: '2026-12-17T07:30:00Z' }),
				job({ id: 1, started_at: '2026-12-18T10:00:00Z' })
			],
			'UTC'
		);
		expect(groups.map((g) => [g.day, g.jobs.map((j) => j.id)])).toEqual([
			['2026-12-18', [3, 1]],
			['2026-12-17', [4, 2]]
		]);
	});
});

describe('issues', () => {
	const date = () => 'Dec 16';

	it('words each kind and offers its button', () => {
		const lines = (issue: Partial<WorkerIssue>) =>
			issueLine({ kind: 'connection', ...issue } as WorkerIssue, date);
		expect(lines({ connection_kind: 'radarr', connection_status: 'unreachable' })).toEqual({
			text: 'Radarr: Unreachable',
			action: 'connections'
		});
		expect(lines({ connection_kind: 'tmdb', connection_status: 'not_set' }).text).toBe(
			'TMDB: Not set'
		);
		expect(lines({ kind: 'library_folders' })).toEqual({
			text: 'Library folders: Not set',
			action: 'connections'
		});
		expect(lines({ kind: 'developer_mode' })).toEqual({
			text: 'Developer mode: On',
			action: 'general'
		});
		expect(
			lines({
				kind: 'failed_job',
				job: job({ id: 982, state: 'failed', attempt: 3, max_attempts: 3 })
			})
		).toEqual({
			text: 'Library sync: Failed · Job 982 · Attempt: 3 of 3',
			action: 'retry_dismiss'
		});
		expect(
			lines({
				kind: 'retry_waiting',
				job: job({ id: 982, state: 'queued', attempt: 2, max_attempts: 3 })
			})
		).toEqual({ text: 'Library sync: Retrying · Job 982 · Attempt: 2 of 3', action: null });
		// One attempt allowed: no attempt line.
		expect(
			lines({
				kind: 'failed_job',
				job: job({ id: 12, state: 'failed', attempt: 1, max_attempts: 1 })
			}).text
		).toBe('Library sync: Failed · Job 12');
		expect(lines({ kind: 'health_check', failed_checks: 2 })).toEqual({
			text: 'Health check: Failed · Checks: 2',
			action: 'health'
		});
		expect(lines({ kind: 'backup', backup_newest_at: '2026-12-16T22:00:00Z' })).toEqual({
			text: 'Database backup: Overdue · Newest: Dec 16',
			action: 'backups'
		});
		expect(lines({ kind: 'backup', backup_newest_at: null }).text).toBe(
			'Database backup: Overdue · Newest: None'
		);
	});

	it('names the movie of a failed run', () => {
		const run = job({
			id: 7,
			kind: 'poster_run',
			state: 'failed',
			subject: { movie_id: 1, title: 'Heat', year: 1995 }
		});
		expect(issueLine({ kind: 'failed_job', job: run } as WorkerIssue).text).toBe(
			'Run · Heat (1995): Failed · Job 7'
		);
	});
});

describe('the address', () => {
	const read = (query: string) => viewFromParams(new URLSearchParams(query), KINDS);

	it('reads chips, search, page, and the open job, and writes them back', () => {
		const view = read('state=queued&state=running&type=runs&q=heat&page=2&job=9');
		expect(view).toEqual({
			states: ['queued', 'running'],
			kinds: [],
			type: 'runs',
			q: 'heat',
			page: 2,
			job: 9
		});
		expect(stateChip(view.states)).toBe('active');
		expect(paramsFromView(view).toString()).toBe(
			'state=queued&state=running&type=runs&q=heat&page=2&job=9'
		);
	});

	it('keeps older links working and drops what it does not know', () => {
		const old = read('state=succeeded&kind=poster_run&kind=nope&type=x&page=0&job=abc');
		expect(old).toMatchObject({
			states: ['succeeded'],
			kinds: ['poster_run'],
			type: null,
			page: 1,
			job: null
		});
		expect(stateChip(old.states)).toBeNull();
		expect(stateChip([])).toBe('all');
		expect(stateChip(['failed'])).toBe('failed');
		expect(paramsFromView({ ...old, page: 1, job: null }).toString()).toBe(
			'state=succeeded&kind=poster_run'
		);
	});

	it('ignores a state, kind, page, or job it does not allow', () => {
		expect(read('state=lost&kind=rm -rf&page=0&job=-1')).toMatchObject({
			states: [],
			kinds: [],
			page: 1,
			job: null
		});
		expect(read('page=2.5&job=1e3')).toMatchObject({ page: 1, job: null });
		expect(paramsFromView(read('')).toString()).toBe('');
	});

	it('turns a Type chip into kinds', () => {
		expect(kindsFor(read('type=runs'), KINDS)).toEqual([...RUN_KINDS]);
		expect(kindsFor(read('type=maintenance'), KINDS)).toEqual(['library_sync', 'db_backup']);
		expect(kindsFor(read('kind=db_backup'), KINDS)).toEqual(['db_backup']);
		expect(kindsFor(read(''), KINDS)).toEqual([]);
	});
});
