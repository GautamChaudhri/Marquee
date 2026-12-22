import { describe, expect, it } from 'vitest';
import type { HealthCheck, HealthRow, SystemInfo, WorkerInfo } from '#lib/api/types.ts';
import { countLine, coveredByLive, headLine, rowLink, shownRows } from './health.ts';

function row(check: string, state: HealthRow['state']): HealthRow {
	return { check, name: check, state, line: state === 'passed' ? null : 'A line.' };
}

const ROWS = [
	row('Worker', 'failed'),
	row('GPU', 'not_checked'),
	row('Database dumps', 'warning'),
	row('Python', 'passed')
];

function system(changes: Record<string, unknown> = {}): SystemInfo {
	return {
		schema: { at_head: true },
		models: { manifest: 'found', files: [] },
		backups: { stale: false, last_job: null },
		...changes
	} as unknown as SystemInfo;
}

describe('the health check', () => {
	it('leaves out a problem a live fact already names, and shows passed rows only with all', () => {
		const covered = coveredByLive(system(), { running: false } as WorkerInfo);
		expect([...covered]).toEqual(['Worker']);
		expect(shownRows(ROWS, covered, false).map((r) => r.check)).toEqual(['GPU', 'Database dumps']);
		expect(shownRows(ROWS, covered, true).map((r) => r.check)).toEqual([
			'GPU',
			'Database dumps',
			'Python'
		]);
	});

	it('knows which checks each live fact covers', () => {
		const covered = coveredByLive(
			system({
				schema: { at_head: false },
				models: { manifest: 'missing', files: [{ present: false }] },
				backups: { stale: true, last_job: null }
			}),
			{ running: true } as WorkerInfo
		);
		expect(covered).toEqual(
			new Set(['Database', 'Model manifest', 'Core models', 'Style models', 'Database dumps'])
		);
	});

	it('says its count and when it ran', () => {
		const check = {
			id: 1,
			started_at: '2026-12-17T10:00:00Z',
			finished_at: '2026-12-17T10:00:20Z',
			running: false,
			rows: ROWS,
			passed: 18,
			total: 20
		} as HealthCheck;
		expect(countLine(check)).toBe('Passed: 18 of 20');
		expect(headLine(check)).toMatch(/^Last check: /);
		expect(headLine({ ...check, running: true })).toBe('Checking…');
		expect(headLine(null)).toBe('Last check: None');
	});

	it('links failing or warning connection and activity rows', () => {
		expect(rowLink(row('TMDB', 'failed'))).toEqual({
			href: '/settings?tab=connections',
			label: 'Connections'
		});
		expect(rowLink(row('Worker', 'failed'))).toEqual({
			href: '/activity',
			label: 'View in Activity'
		});
		expect(rowLink(row('Database dumps', 'warning'))).toEqual({
			href: '/activity',
			label: 'View in Activity'
		});
		expect(rowLink(row('Library folders', 'failed'))).toEqual({
			href: '/settings?tab=connections',
			label: 'Connections'
		});
		expect(rowLink(row('TMDB', 'passed'))).toBeNull();
		expect(rowLink(row('Python', 'failed'))).toBeNull();
	});
});
