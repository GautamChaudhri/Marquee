import { describe, expect, it } from 'vitest';
import type { LibraryFoldersInfo, LibraryRootFolder } from '#lib/api/types.ts';
import {
	detectedLine,
	environmentNote,
	fullText,
	isDirty,
	originOf,
	refusalOf,
	resetValue,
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
		origin: 'page',
		environment_local: null,
		...over
	};
}

function info(over: Partial<LibraryFoldersInfo> = {}): LibraryFoldersInfo {
	return {
		source: 'settings',
		pairs: [{ radarr: '/data/movies', local: '/media/movies' }],
		movie_roots: [],
		roots: [root(), root({ radarr: '/data/movies/1080p', local: null, state: 'not_set' })],
		radarr_note: null,
		unreported: [],
		ignored: [],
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
			{
				radarr: '/data/movies',
				local: '/media/movies',
				saved: '/media/movies',
				root: null,
				environment: null
			}
		]);
		expect(summary(info({ roots: null }))).toBe('');
		expect(statusLine(null, false)).toEqual({
			tone: 'muted',
			text: 'Not checked: No answer from Radarr'
		});
	});
});

describe('the line under a row', () => {
	it('says found and writable in the good tone', () => {
		expect(statusLine(root(), false)).toEqual({
			tone: 'good',
			lead: 'Movie folders found:',
			text: '412 of 412 · Writable'
		});
	});

	it('leaves writability out when it is not known', () => {
		const unchecked = root({ writable: null });
		expect(fullText(statusLine(unchecked, false))).toBe('Movie folders found: 412 of 412');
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
		expect(lines.map(fullText)).toEqual([
			'Folder: Not set',
			'Not found on this machine',
			'Not found in this container · Library mount in compose.yaml: /media/movies',
			'Not a folder',
			'Not readable',
			'Movie folders found: 410 of 412 · Writable',
			'Movie folders found: 412 of 412 · Read-only: Posters cannot be deployed'
		]);
		expect(new Set(lines.map((line) => line.text)).size).toBe(lines.length);
	});

	it('says when there is nothing to count yet, or the count ran out of time', () => {
		expect(statusLine(root({ movies_total: 0, movies_found: 0, writable: null }), false)).toEqual({
			tone: 'good',
			text: 'Found · Movie folders: None yet'
		});
		expect(statusLine(root({ movies_found: null, writable: null }), false)).toEqual({
			tone: 'muted',
			text: 'Found · Movie folders: Not counted (timed out)'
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

describe('under the environment', () => {
	const env = (over: Partial<LibraryFoldersInfo> = {}) =>
		info({
			source: 'environment',
			movie_roots: ['/lib/Movies'],
			roots: [
				root({
					radarr: '/radarr-side/movies/1080p',
					local: '/lib/Movies/1080p',
					origin: 'environment',
					environment_local: '/lib/Movies/1080p'
				}),
				root({
					radarr: '/radarr-side/movies/4K',
					local: '/lib/Movies/UHD',
					origin: 'page',
					environment_local: '/lib/Movies/4K'
				}),
				root({
					radarr: '/radarr-side/tv',
					local: null,
					state: 'not_set',
					origin: null,
					environment_local: null
				})
			],
			...over
		});

	it('tags each row by where its folder comes from, and none without a folder', () => {
		const rows = rowsOf(env());
		expect(rows.map(originOf)).toEqual(['environment', 'page', null]);
		// Typing over the environment's folder makes it the page's; typing it back, the
		// environment's again.
		rows[0].local = '/lib/Movies/Other';
		expect(originOf(rows[0])).toBe('page');
		rows[0].local = ' /lib/Movies/1080p ';
		expect(originOf(rows[0])).toBe('environment');
		rows[2].local = '/lib/Movies/TV';
		expect(originOf(rows[2])).toBe('page');
	});

	it("shows the environment's folder once under a page row that differs from it", () => {
		const rows = rowsOf(env());
		expect(rows.map(environmentNote)).toEqual([null, 'Environment: /lib/Movies/4K', null]);
	});

	it("puts the environment's folder back on Reset, or empties a row it gives none", () => {
		const rows = rowsOf(env());
		expect(resetValue(rows[1])).toBe('/lib/Movies/4K');
		expect(resetValue(rows[2])).toBe('');
		rows[1].local = resetValue(rows[1]);
		expect(originOf(rows[1])).toBe('environment');
		expect(isDirty(rows, 0)).toBe(true);
	});

	it("sends only the page's mappings", () => {
		const rows = rowsOf(env());
		const ignored = { radarr: '/radarr-side/movies/4K', local: '/gone/UHD' };
		const unreported = { radarr: '/radarr-side/old', local: '/lib/Movies/old' };
		expect(pairsToSave(rows, [unreported, ignored], true)).toEqual([
			{ radarr: '/radarr-side/movies/4K', local: '/lib/Movies/UHD' },
			unreported
		]);
		// Reset and emptied rows whose root has an environment folder send nothing.
		rows[1].local = '';
		expect(pairsToSave(rows, [], true)).toEqual([]);
		rows[2].local = '/lib/Movies/TV';
		expect(pairsToSave(rows, [ignored], true)).toEqual([
			{ radarr: '/radarr-side/tv', local: '/lib/Movies/TV' },
			ignored
		]);
		// Settings mode sends every row with a folder, as it always has.
		expect(pairsToSave(rowsOf(env()), [], false)).toHaveLength(2);
	});

	it('places a refusal on the pair its row number names', () => {
		const sent = [
			{ radarr: '/radarr-side/movies/4K', local: '/lib/Movies/UHD' },
			{ radarr: '/radarr-side/tv', local: '/elsewhere' }
		];
		expect(refusalOf('Row 2: Folder in Marquee is outside MOVIE_ROOTS.', sent)).toEqual({
			radarr: '/radarr-side/tv',
			reason: 'Folder in Marquee is outside MOVIE_ROOTS.'
		});
		expect(refusalOf('Row 3: Folder in Radarr appears twice.', sent)).toBeNull();
		expect(refusalOf('At most 50 library folders can be saved.', sent)).toBeNull();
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

describe('detectedLine', () => {
	it('gives both counts, a search cut short, and what to do with a proposal', () => {
		expect(detectedLine(0, 0, true)).toBe('Detect: All folders already found');
		expect(detectedLine(2, 1, true)).toBe('Proposed: 2 · Not found: 1 · Review, then save');
		expect(detectedLine(0, 2, false)).toBe('Proposed: 0 · Not found: 2 · Stopped: Time limit');
	});
});
