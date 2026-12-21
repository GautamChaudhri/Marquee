import { describe, expect, it } from 'vitest';
import type { LibraryFoldersInfo, LibraryRootFolder } from '#lib/api/types.ts';
import {
	checkedAt,
	isDirty,
	matching,
	pairsToSave,
	pickerQuery,
	rowsOf,
	statusLine,
	summary
} from './folders.ts';

function root(over: Partial<LibraryRootFolder> = {}): LibraryRootFolder {
	return {
		radarr: '/data/movies/4K',
		local: '/media/movies/4K',
		state: 'found',
		movies_total: 412,
		movies_found: 412,
		writable: true,
		writable_checked_at: '2026-12-20T12:00:00Z',
		...over
	};
}

function info(over: Partial<LibraryFoldersInfo> = {}): LibraryFoldersInfo {
	return {
		source: 'settings',
		pairs: [{ radarr: '/data/movies', local: '/media/movies' }],
		roots: [root(), root({ radarr: '/data/movies/1080p', local: null, state: 'not_set' })],
		radarr_note: null,
		unreported: [],
		example: null,
		in_container: false,
		...over
	};
}

describe('rows and summary', () => {
	it('has one row per root folder Radarr reports, each with its own folder', () => {
		expect(rowsOf(info()).map((row) => [row.radarr, row.local])).toEqual([
			['/data/movies/4K', '/media/movies/4K'],
			['/data/movies/1080p', '']
		]);
		expect(summary(info())).toBe('Found: 1 of 2');
	});

	it('falls back to the pairs when Radarr did not answer', () => {
		const rows = rowsOf(info({ roots: null }));
		expect(rows).toEqual([
			{ radarr: '/data/movies', local: '/media/movies', saved: '/media/movies', root: null }
		]);
		expect(summary(info({ roots: null }))).toBe('');
		expect(statusLine(null, false)).toEqual({
			tone: 'muted',
			text: 'Not checked: Radarr did not answer.'
		});
	});
});

describe('the line under a row', () => {
	it('says found and writable in the good tone', () => {
		expect(statusLine(root(), false)).toEqual({
			tone: 'good',
			text: 'Movie folders: 412 of 412 found. Writable.'
		});
		expect(checkedAt(root())).toBe('2026-12-20T12:00:00Z');
	});

	it('leaves writability out until the worker has judged it', () => {
		const unchecked = root({ writable: null, writable_checked_at: null });
		expect(statusLine(unchecked, false).text).toBe('Movie folders: 412 of 412 found.');
		expect(checkedAt(unchecked)).toBeNull();
	});

	it('gives each failure its own words, in the bad tone', () => {
		const lines = [
			statusLine(root({ state: 'not_set', local: null }), false),
			statusLine(root({ state: 'not_found' }), false),
			statusLine(root({ state: 'not_found' }), true),
			statusLine(root({ state: 'not_a_folder' }), false),
			statusLine(root({ state: 'unreadable' }), false),
			statusLine(root({ movies_found: 410 }), false),
			statusLine(root({ writable: false }), false)
		];
		expect(lines.every((line) => line.tone === 'bad')).toBe(true);
		expect(lines.map((line) => line.text)).toEqual([
			'No folder chosen.',
			'Not found on this machine.',
			'Not found in this container. compose.yaml mounts the library at /media/movies.',
			'Not a folder.',
			'Cannot be read.',
			'Movie folders: 410 of 412 found. Missing: 2. Writable.',
			'Movie folders: 412 of 412 found. Not writable by the worker.'
		]);
		expect(new Set(lines.map((line) => line.text)).size).toBe(lines.length);
	});

	it('says when there is nothing to count yet, or the count ran out of time', () => {
		expect(statusLine(root({ movies_total: 0, movies_found: 0, writable: null }), false)).toEqual({
			tone: 'good',
			text: 'Found. Movie folders: none listed yet.'
		});
		expect(statusLine(root({ movies_found: null, writable: null }), false)).toEqual({
			tone: 'muted',
			text: 'Found. Movie folders: not counted (no answer in time).'
		});
	});
});

describe('saving', () => {
	it('sends a pair per row with a folder, as typed, then the kept ones', () => {
		const rows = rowsOf(info());
		rows[1].local = '  /media/movies/1080p/ ';
		expect(isDirty(rows, 0)).toBe(true);
		expect(pairsToSave(rows, [{ radarr: '/old', local: '/srv/old' }])).toEqual([
			{ radarr: '/data/movies/4K', local: '/media/movies/4K' },
			{ radarr: '/data/movies/1080p', local: '/media/movies/1080p/' },
			{ radarr: '/old', local: '/srv/old' }
		]);
	});

	it('is dirty after a removal and clean when nothing changed', () => {
		const rows = rowsOf(info());
		expect(isDirty(rows, 0)).toBe(false);
		expect(isDirty(rows, 1)).toBe(true);
	});
});

describe('the folder picker', () => {
	it('lists the parent of what is being typed', () => {
		expect(pickerQuery('/mnt/sh')).toEqual({ folder: '/mnt', prefix: 'sh' });
		expect(pickerQuery('/mnt/')).toEqual({ folder: '/mnt', prefix: '' });
		expect(pickerQuery('/m')).toEqual({ folder: '/', prefix: 'm' });
		expect(pickerQuery('/')).toEqual({ folder: '/', prefix: '' });
		expect(pickerQuery('mnt')).toBeNull();
	});

	it('matches names by their start, ignoring case', () => {
		const children = [{ name: 'Movies' }, { name: 'music' }, { name: 'tv' }];
		expect(matching(children, 'm').map((child) => child.name)).toEqual(['Movies', 'music']);
		expect(matching(children, '')).toHaveLength(3);
	});
});
