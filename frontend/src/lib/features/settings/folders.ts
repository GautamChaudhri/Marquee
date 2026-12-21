/** The Library folders card's logic: one row per root folder Radarr reports, the line under
 *  each, the header's summary, what a save sends, and how the folder picker reads a typed
 *  path. Kept here so it is tested without a page. */
import type { LibraryFoldersInfo, LibraryRootFolder } from '#lib/api/types.ts';

/** One editable row: Radarr's folder and the folder typed or chosen here. `root` is what the
 *  API found for that row; a saved pair Radarr does not report has none. */
export type FolderRow = {
	radarr: string;
	local: string;
	saved: string;
	root: LibraryRootFolder | null;
};

export type Tone = 'good' | 'bad' | 'muted';
export type StatusLine = { tone: Tone; text: string };

/** The rows: one per root folder Radarr reports, or, when Radarr did not answer, one per
 *  pair that applies. */
export function rowsOf(info: LibraryFoldersInfo): FolderRow[] {
	if (info.roots) {
		return info.roots.map((root) => {
			const local = root.local ?? '';
			// The pair that covers this root may be its parent; the field shows the root's
			// own folder here, which is what a save then stores for it.
			return { radarr: root.radarr, local, saved: local, root };
		});
	}
	return info.pairs.map((pair) => ({
		radarr: pair.radarr,
		local: pair.local,
		saved: pair.local,
		root: null
	}));
}

/** "Found: 2 of 3", counting the root folders found here. Empty when Radarr did not say. */
export function summary(info: LibraryFoldersInfo): string {
	if (!info.roots || info.roots.length === 0) return '';
	const found = info.roots.filter((root) => root.state === 'found').length;
	return `Found: ${found} of ${info.roots.length}`;
}

function movieLine(root: LibraryRootFolder): StatusLine {
	if (root.movies_total === 0)
		return { tone: 'good', text: 'Found. Movie folders: none listed yet.' };
	if (root.movies_found === null || root.movies_found === undefined) {
		return { tone: 'muted', text: 'Found. Movie folders: not counted (no answer in time).' };
	}
	const counted = `Movie folders: ${root.movies_found} of ${root.movies_total} found.`;
	if (root.movies_found < root.movies_total) {
		return { tone: 'bad', text: `${counted} Missing: ${root.movies_total - root.movies_found}.` };
	}
	return { tone: 'good', text: counted };
}

/** The one line under a row: what was found at its saved folder. A failure is in the bad
 *  tone, and each kind of failure says something different. */
export function statusLine(root: LibraryRootFolder | null, inContainer: boolean): StatusLine {
	if (!root) return { tone: 'muted', text: 'Not checked: Radarr did not answer.' };
	switch (root.state) {
		case 'not_set':
			return { tone: 'bad', text: 'No folder chosen.' };
		case 'not_found':
			return {
				tone: 'bad',
				text: inContainer
					? 'Not found in this container. compose.yaml mounts the library at /media/movies.'
					: 'Not found on this machine.'
			};
		case 'not_a_folder':
			return { tone: 'bad', text: 'Not a folder.' };
		case 'unreadable':
			return { tone: 'bad', text: 'Cannot be read.' };
	}
	const line = movieLine(root);
	if (root.writable === false) {
		return { tone: 'bad', text: `${line.text} Not writable by the worker.` };
	}
	if (root.writable === true) return { tone: line.tone, text: `${line.text} Writable.` };
	return line;
}

/** When the worker last judged a row's folder writable, or null when it has not. */
export function checkedAt(root: LibraryRootFolder | null): string | null {
	return root?.writable === null || root?.writable === undefined
		? null
		: (root.writable_checked_at ?? null);
}

/** What a save sends: one pair per row with a folder, then the saved pairs Radarr does not
 *  report that were kept. A typed path is sent as typed, apart from surrounding spaces. */
export function pairsToSave(
	rows: FolderRow[],
	kept: { radarr: string; local: string }[]
): { radarr: string; local: string }[] {
	return [
		...rows
			.map((row) => ({ radarr: row.radarr, local: row.local.trim() }))
			.filter((pair) => pair.local !== ''),
		...kept
	];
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
	not_absolute: 'Type a path that starts with /.',
	not_found: 'No such folder.',
	not_a_folder: 'Not a folder.',
	permission_denied: 'Cannot be read: permission denied.'
};
