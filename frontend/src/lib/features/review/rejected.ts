/** The review page's Rejected tab and its preview: the sections from the run response, what
 *  the preview's caption says, where the reader's boxes go on a picture, how the arrow keys
 *  move through the grid, and which tab the address names.
 *
 *  Every heading, hint, and reason comes from the API; nothing here knows an engine code. */
import type { Candidate, RunDetail } from '#lib/api/types.ts';

export type Tab = 'ranked' | 'rejected';
export const TABS: readonly Tab[] = ['ranked', 'rejected'];

/** One section of removed posters, as the run response names it, with its posters. */
export interface Section {
	key: string;
	label: string;
	hint: string;
	candidates: Candidate[];
}

/** The run's removed posters by section, in the order the API gives the sections. A poster
 *  whose group the run's sections do not name is never dropped: it joins a last section. */
export function sectionsOf(run: Pick<RunDetail, 'groups' | 'candidates'>): Section[] {
	const sections: Section[] = run.groups.map((group) => ({
		key: group.key,
		label: group.label,
		hint: group.hint,
		candidates: []
	}));
	const byKey = new Map(sections.map((section) => [section.key, section]));
	const stray: Candidate[] = [];
	for (const candidate of run.candidates) {
		if (candidate.group === 'ranked') continue;
		const section = byKey.get(candidate.group);
		if (section) section.candidates.push(candidate);
		else stray.push(candidate);
	}
	if (stray.length > 0) {
		sections.push({ key: 'unlisted', label: 'Other', hint: '', candidates: stray });
	}
	return sections.filter((section) => section.candidates.length > 0);
}

/** The removed posters in reading order: section by section, each section's in turn. */
export function rejectedInOrder(sections: Section[]): Candidate[] {
	return sections.flatMap((section) => section.candidates);
}

export function rankedCount(run: Pick<RunDetail, 'candidates'>): number {
	return run.candidates.filter((c) => c.group === 'ranked').length;
}

/** The poster the preview opens on: the top pick, else the best ranked, else the first
 *  removed one; null for a run with no candidates. */
export function initialPreview(run: Pick<RunDetail, 'groups' | 'candidates'>): number | null {
	const ranked = run.candidates
		.filter((c) => c.group === 'ranked' && c.rank !== null && c.rank !== undefined)
		.sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0));
	const pick = run.candidates.find((c) => c.is_pick) ?? ranked[0];
	if (pick) return pick.id;
	return rejectedInOrder(sectionsOf(run))[0]?.id ?? null;
}

/** "Previewing · top pick", "Previewing · rank 4", or "Previewing · rejected". */
export function previewCaption(candidate: Pick<Candidate, 'is_pick' | 'rank' | 'group'>): string {
	if (candidate.group !== 'ranked') return 'Previewing · rejected';
	if (candidate.is_pick || candidate.rank === 1) return 'Previewing · top pick';
	return candidate.rank === null || candidate.rank === undefined
		? 'Previewing'
		: `Previewing · rank ${candidate.rank}`;
}

/** Whether a section's grid labels each poster with its reason: only where the label
 *  tells posters apart (the section holds more than one reason) or names what the page
 *  does not know (the API's `other` section). */
export function showsReasons(section: Section): boolean {
	if (section.key === 'other' || section.key === 'unlisted') return true;
	return new Set(section.candidates.map((c) => c.reason)).size > 1;
}

/** Which kinds of box a picture carries, for the legend: the title's area, other text that
 *  counted against it, other text that did not, and other text with no count given. */
export function drawnKinds(boxes: { kind: 'title' | 'counted' | 'uncounted' | 'text' }[]) {
	return {
		title: boxes.some((b) => b.kind === 'title'),
		counted: boxes.some((b) => b.kind === 'counted'),
		uncounted: boxes.some((b) => b.kind === 'uncounted'),
		text: boxes.some((b) => b.kind === 'text')
	};
}

/** A grid poster's accessible name: its section, its place in it, and its reason. */
export function posterName(section: Section, index: number, reason: string | null): string {
	const place = `${section.label}, poster ${index + 1} of ${section.candidates.length}`;
	return reason && reason !== section.label ? `${place}: ${reason}` : place;
}

// ── The reader's boxes ────────────────────────────────────────────────────

export interface Frame {
	width: number;
	height: number;
}
/** Points as the API gives them: `[x, y]` pairs. */
export type Polygon = ReadonlyArray<ReadonlyArray<number>>;

/** A polygon from the frame the reader read in (the 500 px file) to another copy of the
 *  same picture, such as the large one: each axis scales on its own. */
export function scalePolygon(polygon: Polygon, from: Frame, to: Frame): [number, number][] {
	if (from.width <= 0 || from.height <= 0) return [];
	const sx = to.width / from.width;
	const sy = to.height / from.height;
	return polygon.map(([x = 0, y = 0]) => [x * sx, y * sy]);
}

/** A polygon as an SVG `points` attribute. */
export function pointsAttr(polygon: Polygon): string {
	return polygon.map(([x = 0, y = 0]) => `${round(x)},${round(y)}`).join(' ');
}

function round(value: number): number {
	return Math.round(value * 10) / 10;
}

// ── The keyboard in the grid ──────────────────────────────────────────────

/** Where an arrow key moves the selection in a grid of `count` posters, in reading order:
 *  Left and Up go back one, Right and Down forward one, Home and End to either end. Null for
 *  any other key. It stops at the ends. */
export function moveSelection(index: number, key: string, count: number): number | null {
	if (count <= 0) return null;
	const at = Math.min(Math.max(index, 0), count - 1);
	switch (key) {
		case 'ArrowLeft':
		case 'ArrowUp':
			return Math.max(at - 1, 0);
		case 'ArrowRight':
		case 'ArrowDown':
			return Math.min(at + 1, count - 1);
		case 'Home':
			return 0;
		case 'End':
			return count - 1;
		default:
			return null;
	}
}

// ── The tab in the address ────────────────────────────────────────────────

/** The tab the address names, or the one a run opens on: Ranked, unless it ranked nothing. */
export function tabFrom(params: Pick<URLSearchParams, 'get'>, rankedSomething: boolean): Tab {
	const named = params.get('tab');
	if (named === 'ranked' || named === 'rejected') return named;
	return rankedSomething ? 'ranked' : 'rejected';
}

/** The address with a tab in it; other query parameters stay as they are. */
export function withTab(url: Pick<URL, 'href'>, tab: Tab): string {
	const next = new URL(url.href);
	next.searchParams.set('tab', tab);
	return `${next.pathname}${next.search}${next.hash}`;
}
