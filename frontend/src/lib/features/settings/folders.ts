/** The Library folders card's logic: one row per root folder Radarr reports, the line under
 *  each, the header's summary, what a save sends, and how the folder picker reads a typed
 *  path. While MOVIE_ROOTS in the environment sets the library folders, each row is also
 *  tagged with where its folder comes from, and a save sends only the page's mappings.
 *  Kept here so it is tested without a page. */
import type { LibraryFoldersInfo, LibraryRootFolder } from '#lib/api/types.ts';

/** One editable row: Radarr's folder and the folder typed or chosen here. `root` is what the
 *  API found for that row; a saved pair Radarr does not report has none. `environment` is
 *  the folder the environment's pairs alone give it (null when they give none). */
export type FolderRow = {
	radarr: string;
	local: string;
	saved: string;
	root: LibraryRootFolder | null;
	environment: string | null;
};

type Pair = { radarr: string; local: string };

export type Tone = 'good' | 'bad' | 'muted';
/** `lead` is what the column's heading says, for a layout without the headings. */
export type StatusLine = { tone: Tone; text: string; lead?: string };

/** The rows: one per root folder Radarr reports, or, when Radarr did not answer, one per
 *  pair that applies. */
export function rowsOf(info: LibraryFoldersInfo): FolderRow[] {
	if (info.roots) {
		return info.roots.map((root) => {
			const local = root.local ?? '';
			// The pair that covers this root may be its parent; the field shows the root's
			// own folder here, which is what a save then stores for it.
			return {
				radarr: root.radarr,
				local,
				saved: local,
				root,
				environment: root.environment_local ?? null
			};
		});
	}
	return info.pairs.map((pair) => ({
		radarr: pair.radarr,
		local: pair.local,
		saved: pair.local,
		root: null,
		environment: null
	}));
}

export type Origin = 'environment' | 'page';

/** Where a row's folder comes from as it stands in the field, under the environment: the
 *  environment's pairs when it is their folder, otherwise this page. Null for a row with no
 *  folder, and for a row the API has not placed (Radarr did not answer). */
export function originOf(row: FolderRow): Origin | null {
	const local = row.local.trim();
	if (local === '') return null;
	if (row.environment !== null && local === row.environment) return 'environment';
	if (!row.root) return null;
	return 'page';
}

export const ORIGIN_LABEL: Record<Origin, string> = {
	environment: 'Environment',
	page: 'This page'
};

/** What Reset puts back: the environment's folder, or nothing when it gives none. */
export function resetValue(row: FolderRow): string {
	return row.environment ?? '';
}

/** The environment's folder, shown once under a "This page" row that differs from it. */
export function environmentNote(row: FolderRow): string | null {
	if (originOf(row) !== 'page' || row.environment === null) return null;
	return `Environment: ${row.environment}`;
}

/** "Found: 2 of 3", counting the root folders found here. Empty when Radarr did not say. */
export function summary(info: LibraryFoldersInfo): string {
	if (!info.roots || info.roots.length === 0) return '';
	const found = info.roots.filter((root) => root.state === 'found').length;
	return `Found: ${found} of ${info.roots.length}`;
}

function movieLine(root: LibraryRootFolder): StatusLine {
	if (root.movies_total === 0) return { tone: 'good', text: 'Found · Movie folders: None yet' };
	if (root.movies_found === null || root.movies_found === undefined) {
		return { tone: 'muted', text: 'Found · Movie folders: Not counted (timed out)' };
	}
	return {
		tone: root.movies_found < root.movies_total ? 'bad' : 'good',
		lead: 'Movie folders found:',
		text: `${root.movies_found} of ${root.movies_total}`
	};
}

/** The one line under a row: what was found at its saved folder. A failure is in the bad
 *  tone, and each kind of failure says something different. */
export function statusLine(root: LibraryRootFolder | null, inContainer: boolean): StatusLine {
	if (!root) return { tone: 'muted', text: 'Not checked: No answer from Radarr' };
	switch (root.state) {
		case 'not_set':
			return { tone: 'bad', text: 'Folder: Not set' };
		case 'not_found':
			return {
				tone: 'bad',
				text: inContainer
					? 'Not found in this container · Library mount in compose.yaml: /media/movies'
					: 'Not found on this machine'
			};
		case 'not_a_folder':
			return { tone: 'bad', text: 'Not a folder' };
		case 'unreadable':
			return { tone: 'bad', text: 'Not readable' };
	}
	const line = movieLine(root);
	if (root.writable === false) {
		return {
			...line,
			tone: 'bad',
			text: `${line.text} · Read-only: Posters cannot be deployed`
		};
	}
	if (root.writable === true) return { ...line, text: `${line.text} · Writable` };
	return line;
}

/** The whole line, for where no column heading stands above it. */
export function fullText(line: StatusLine): string {
	return line.lead ? `${line.lead} ${line.text}` : line.text;
}

/** What Detect found: how many folders it proposed and how many roots it found none for,
 *  whether it ran out of time, and that nothing is saved yet. */
export function detectedLine(proposed: number, missed: number, complete: boolean): string {
	if (proposed + missed === 0) return 'Detect: All folders already found';
	return [
		`Proposed: ${proposed}`,
		`Not found: ${missed}`,
		...(complete ? [] : ['Stopped: Time limit']),
		...(proposed > 0 ? ['Review, then save'] : [])
	].join(' · ');
}

/** What a save sends: one pair per row with a folder, then the saved pairs Radarr does not
 *  report that were kept. A typed path is sent as typed, apart from surrounding spaces.
 *  Under the environment only the page's mappings: a row that holds the environment's own
 *  folder (or is empty) is left out, and a kept mapping a row now replaces is dropped. */
export function pairsToSave(rows: FolderRow[], kept: Pair[], fromEnvironment = false): Pair[] {
	const sent = rows
		.map((row) => ({ radarr: row.radarr, local: row.local.trim(), environment: row.environment }))
		.filter((pair) => pair.local !== '')
		.filter((pair) => !fromEnvironment || pair.local !== pair.environment)
		.map(({ radarr, local }) => ({ radarr, local }));
	if (!fromEnvironment) return [...sent, ...kept];
	const named = new Set(sent.map((pair) => pair.radarr));
	return [...sent, ...kept.filter((pair) => !named.has(pair.radarr))];
}

/** A refusal ("Row 2: Folder in Marquee is outside MOVIE_ROOTS.") placed on the pair it
 *  names: its Radarr folder and the reason alone. Null when it names no row sent. */
export function refusalOf(
	message: string,
	sent: Pair[]
): { radarr: string; reason: string } | null {
	const match = /^Row (\d+): (.*)$/s.exec(message);
	if (!match) return null;
	const pair = sent[Number(match[1]) - 1];
	return pair ? { radarr: pair.radarr, reason: match[2] } : null;
}

export function isDirty(rows: FolderRow[], removed: number): boolean {
	return removed > 0 || rows.some((row) => row.local.trim() !== row.saved);
}

/** How the picker reads a typed path: the folder to list, and the start of a name to match
 *  in it. "/mnt/sh" lists "/mnt" for names starting "sh"; "/mnt/" lists "/mnt" whole. */
export function pickerQuery(typed: string): { folder: string; prefix: string } | null {
	const text = typed.trim();
	if (!text.startsWith('/')) return null;
	const cut = text.lastIndexOf('/');
	const folder = cut === 0 ? '/' : text.slice(0, cut);
	return { folder, prefix: text.slice(cut + 1) };
}

/** The listed folders whose name starts with the typed prefix, ignoring case. */
export function matching<T extends { name: string }>(children: T[], prefix: string): T[] {
	const start = prefix.toLowerCase();
	return children.filter((child) => child.name.toLowerCase().startsWith(start));
}

export const LISTING_ERRORS: Record<string, string> = {
	not_absolute: 'Path must start with /',
	not_found: 'Not found',
	not_a_folder: 'Not a folder',
	permission_denied: 'Not readable: Permission denied'
};
