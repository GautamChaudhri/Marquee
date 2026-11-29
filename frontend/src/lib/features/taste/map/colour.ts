/** The taste map's colour settings: one table, and one function that decides every point's
 *  class and colour. The canvas and the legend read only what `colourise` returns, so the
 *  dots and the legend can never disagree. No DOM: the colours come in as a palette the
 *  page reads from the theme's tokens. */
import type { MapGroup, MapPoint } from '#lib/api/types.ts';
import { landingKey, OUTCOMES } from '#lib/features/taste/evaluation.ts';

export type SettingKey =
	| 'genre'
	| 'landing'
	| 'decade'
	| 'group'
	| 'source'
	| 'darkness'
	| 'colourfulness'
	| 'aesthetic'
	| 'faces';

type Kind = 'category' | 'fixed' | 'ordered' | 'number';
type Measure = 'darkness' | 'global_colorfulness' | 'aesthetic' | 'face_count';

export interface Setting {
	readonly key: SettingKey;
	/** The plain label, first. */
	readonly label: string;
	/** The engine's term, beneath it; null where the label is the term. */
	readonly term: string | null;
	readonly kind: Kind;
	/** What the setting means, in a few words, under the legend. */
	readonly caption: string;
	readonly measure?: Measure;
}

export const SETTINGS: readonly Setting[] = [
	{
		key: 'genre',
		label: 'Genre',
		term: null,
		kind: 'category',
		caption: 'Each movie’s first genre'
	},
	{
		key: 'landing',
		label: 'Where it landed',
		term: 'blind evaluation',
		kind: 'fixed',
		caption: 'Where your poster landed in the newest blind evaluation'
	},
	{
		key: 'decade',
		label: 'Decade',
		term: null,
		kind: 'ordered',
		caption: 'When the movie came out'
	},
	{
		key: 'group',
		label: 'Group',
		term: 'cluster',
		kind: 'category',
		caption: 'Posters grouped by likeness, named by their genres'
	},
	{
		key: 'source',
		label: 'Where it came from',
		term: 'source',
		kind: 'fixed',
		caption: 'Your own pick, a poster from your answers, or one you disliked'
	},
	{
		key: 'darkness',
		label: 'Darkness',
		term: 'darkness',
		kind: 'number',
		caption: 'How dark the poster is, from light to dark',
		measure: 'darkness'
	},
	{
		key: 'colourfulness',
		label: 'Colourfulness',
		term: 'global colorfulness',
		kind: 'number',
		caption: 'How colourful the poster is, from muted to vivid',
		measure: 'global_colorfulness'
	},
	{
		key: 'aesthetic',
		label: 'Aesthetic',
		term: 'aesthetic',
		kind: 'number',
		caption: 'The aesthetic model’s score, from low to high',
		measure: 'aesthetic'
	},
	{
		key: 'faces',
		label: 'Faces',
		term: 'face count',
		kind: 'number',
		caption: 'How many faces were found on the poster',
		measure: 'face_count'
	}
];

export const DEFAULT_SETTING: SettingKey = 'genre';

export function settingOf(key: SettingKey): Setting {
	return SETTINGS.find((s) => s.key === key) ?? SETTINGS[0];
}

/** The colours, read from the theme's tokens by the page. */
export interface Palette {
	/** Eight category colours, in order. */
	readonly category: readonly string[];
	/** Five steps of one hue, faintest first. */
	readonly sequence: readonly string[];
	/** The grey of "other" and of "no value". */
	readonly other: string;
	/** Where a poster landed, by the Taste page's keys. */
	readonly landing: Readonly<Record<string, string>>;
}

export interface ColourClass {
	readonly key: string;
	readonly label: string;
	readonly colour: string;
	/** A ring for "no value", so a missing value is never drawn as a real one. */
	readonly shape: 'disc' | 'ring';
	readonly count: number;
}

export interface Colourised {
	/** For each point, in the order given, the index of its class in `classes`. */
	readonly classOf: readonly number[];
	/** Every class with at least one point, in the legend's order. */
	readonly classes: readonly ColourClass[];
}

export type MapPointLike = Pick<
	MapPoint,
	'genres' | 'year' | 'group' | 'liked' | 'source' | 'landing' | 'measures'
>;

const NO_VALUE = 'none';

function valueOf(point: MapPointLike, setting: Setting): string | number | null {
	switch (setting.key) {
		case 'genre':
			return point.genres[0] ?? null;
		case 'landing':
			return landingKey(point.landing);
		case 'decade':
			return point.year ? Math.floor(point.year / 10) * 10 : null;
		case 'group':
			return point.group ?? null;
		case 'source':
			return !point.liked ? 'disliked' : point.source === 'feedback' ? 'answers' : 'yours';
		default: {
			const v = point.measures[setting.measure as Measure];
			return v === null || v === undefined || !Number.isFinite(v) ? null : v;
		}
	}
}

/** Why a setting has nothing to show for these points, or null when it can be used. A
 *  setting with a reason stays in the menu, disabled, with the reason in its words. */
export function unavailable(
	setting: Setting,
	points: readonly MapPointLike[],
	groups: readonly MapGroup[]
): string | null {
	if (setting.key === 'source') return null;
	if (setting.key === 'group' && groups.length === 0) return 'needs 12 posters';
	const some = points.some((p) => valueOf(p, setting) !== null);
	if (some) return null;
	switch (setting.key) {
		case 'landing':
			return 'no blind evaluation yet';
		case 'genre':
			return 'no genres known';
		case 'decade':
			return 'no years known';
		default:
			return 'not measured';
	}
}

function noValueLabel(setting: Setting): string {
	switch (setting.key) {
		case 'landing':
			return 'Not evaluated';
		case 'genre':
			return 'No genre';
		case 'decade':
			return 'No year';
		case 'group':
			return 'No group';
		default:
			return 'Not measured';
	}
}

const OTHER_LABEL: Partial<Record<SettingKey, string>> = {
	genre: 'Other genres',
	group: 'Other groups'
};

interface Draft {
	key: string;
	label: string;
	colour: string;
	shape: 'disc' | 'ring';
}

/** Five bins of equal width between the 5th and 95th percentile (values outside join the end
 *  bins), or one bin per value when there are fewer than five, each with its label. */
export function numberBins(values: readonly number[]): {
	bin: (v: number) => number;
	labels: string[];
} {
	const sorted = [...values].sort((a, b) => a - b);
	const distinct = [...new Set(sorted)];
	if (distinct.length < 5) {
		const digits = decimalsFor(distinct.length > 1 ? distinct[1] - distinct[0] : 1, distinct);
		return {
			bin: (v) => Math.max(0, distinct.indexOf(v)),
			labels: distinct.map((v) => format(v, digits))
		};
	}
	let lo = percentile(sorted, 0.05);
	let hi = percentile(sorted, 0.95);
	if (!(hi > lo)) {
		lo = sorted[0];
		hi = sorted[sorted.length - 1];
	}
	const step = (hi - lo) / 5;
	const digits = decimalsFor(step, sorted);
	const edge = (k: number) => format(lo + k * step, digits);
	return {
		bin: (v) => Math.max(0, Math.min(4, Math.floor((v - lo) / step))),
		labels: [
			`Up to ${edge(1)}`,
			`${edge(1)} to ${edge(2)}`,
			`${edge(2)} to ${edge(3)}`,
			`${edge(3)} to ${edge(4)}`,
			`${edge(4)} and over`
		]
	};
}

function percentile(sorted: readonly number[], q: number): number {
	const at = q * (sorted.length - 1);
	const lo = Math.floor(at);
	const hi = Math.ceil(at);
	return sorted[lo] + (sorted[hi] - sorted[lo]) * (at - lo);
}

function decimalsFor(step: number, values: readonly number[]): number {
	if (values.every((v) => Number.isInteger(v)) && step >= 1) return 0;
	if (!(step > 0)) return 2;
	return Math.max(0, Math.min(3, Math.ceil(-Math.log10(step)) + 1));
}

function format(v: number, digits: number): string {
	return v.toFixed(digits);
}

/** Spread `n` steps of the five-step sequence from faint to strong. */
function sequenceColour(palette: Palette, index: number, n: number): string {
	if (n <= 1) return palette.sequence[palette.sequence.length - 1];
	const at = Math.round((index * (palette.sequence.length - 1)) / (n - 1));
	return palette.sequence[at];
}

/** Every point's class and colour under one setting, and the legend's classes. The classes
 *  are decided from all the points, never from the ones a filter shows, so a filter never
 *  repaints anything. */
export function colourise(
	points: readonly MapPointLike[],
	settingKey: SettingKey,
	palette: Palette,
	groups: readonly MapGroup[] = []
): Colourised {
	const setting = settingOf(settingKey);
	const values = points.map((p) => valueOf(p, setting));
	const drafts: Draft[] = [];
	const draftOf: (string | number)[] = [];
	let assign: (v: string | number) => number;

	if (setting.kind === 'fixed') {
		const fixed: Draft[] =
			setting.key === 'landing'
				? OUTCOMES.map((o) => ({
						key: o.key,
						label: o.label,
						colour: palette.landing[o.key] ?? palette.other,
						shape: 'disc' as const
					}))
				: [
						{ key: 'yours', label: 'Yours', colour: palette.category[0], shape: 'disc' },
						{
							key: 'answers',
							label: 'From your answers',
							colour: palette.category[2],
							shape: 'disc'
						},
						{ key: 'disliked', label: 'Disliked', colour: palette.category[1], shape: 'disc' }
					];
		drafts.push(...fixed);
		assign = (v) => fixed.findIndex((d) => d.key === v);
	} else if (setting.kind === 'number') {
		const present = values.filter((v): v is number => typeof v === 'number');
		const { bin, labels } = numberBins(present);
		labels.forEach((label, i) =>
			drafts.push({
				key: `bin-${i}`,
				label,
				colour: sequenceColour(palette, i, labels.length),
				shape: 'disc'
			})
		);
		assign = (v) => bin(v as number);
	} else if (setting.kind === 'ordered') {
		// Decades, oldest first, on the five-step sequence; the oldest fold into "Before" when
		// there are more than five.
		const decades = [...new Set(values.filter((v): v is number => typeof v === 'number'))].sort(
			(a, b) => a - b
		);
		const kept = decades.length > 5 ? decades.slice(decades.length - 4) : decades;
		const folded = decades.length > 5;
		const labels = [...(folded ? [`Before ${kept[0]}`] : []), ...kept.map((d) => `${d}s`)];
		labels.forEach((label, i) =>
			drafts.push({
				key: `decade-${i}`,
				label,
				colour: sequenceColour(palette, i, labels.length),
				shape: 'disc'
			})
		);
		assign = (v) => {
			const at = kept.indexOf(v as number);
			return at < 0 ? 0 : at + (folded ? 1 : 0);
		};
	} else {
		// Categories: by how many points carry each value (ties by name); up to eight take
		// the eight colours, and past eight the seven most common do and the rest are one
		// grey "other".
		const counts = new Map<string | number, number>();
		for (const v of values) if (v !== null) counts.set(v, (counts.get(v) ?? 0) + 1);
		const name = (v: string | number) =>
			setting.key === 'group'
				? (groups.find((g) => g.id === v)?.name ?? `Group ${Number(v) + 1}`)
				: String(v);
		const ranked = [...counts.keys()].sort(
			(a, b) =>
				(setting.key === 'group' ? 0 : (counts.get(b) ?? 0) - (counts.get(a) ?? 0)) ||
				(setting.key === 'group' ? Number(a) - Number(b) : name(a).localeCompare(name(b)))
		);
		const room =
			ranked.length <= palette.category.length ? ranked.length : palette.category.length - 1;
		const coloured = ranked.slice(0, room);
		coloured.forEach((v, i) =>
			drafts.push({ key: `value-${v}`, label: name(v), colour: palette.category[i], shape: 'disc' })
		);
		const rest = ranked.length - coloured.length;
		if (rest > 0) {
			const word = rest === 1 ? 'value' : 'values';
			drafts.push({
				key: 'other',
				label: `${OTHER_LABEL[setting.key] ?? 'Other'} (${rest} ${word})`,
				colour: palette.other,
				shape: 'disc'
			});
		}
		assign = (v) => {
			const at = coloured.indexOf(v);
			return at < 0 ? coloured.length : at;
		};
	}

	const noValue = drafts.length;
	drafts.push({
		key: NO_VALUE,
		label: noValueLabel(setting),
		colour: palette.other,
		shape: 'ring'
	});
	for (const v of values) draftOf.push(v === null ? noValue : assign(v));

	const counts = new Array<number>(drafts.length).fill(0);
	for (const d of draftOf as number[]) counts[d] += 1;
	const index = new Array<number>(drafts.length).fill(-1);
	const classes: ColourClass[] = [];
	drafts.forEach((d, i) => {
		if (counts[i] === 0) return;
		index[i] = classes.length;
		classes.push({ ...d, count: counts[i] });
	});
	return { classOf: (draftOf as number[]).map((d) => index[d]), classes };
}

/** The lit classes as indices into `classes`, from the keys the page keeps. A key no longer
 *  among the classes is dropped; none left, or every class lit, is null (all lit). Keys, not
 *  positions, so a map that reloads with its classes in another order lights the same ones. */
export function litIndices(
	classes: readonly ColourClass[],
	keys: ReadonlySet<string> | null
): Set<number> | null {
	if (keys === null) return null;
	const lit = new Set<number>();
	classes.forEach((c, i) => {
		if (keys.has(c.key)) lit.add(i);
	});
	return lit.size === 0 || lit.size === classes.length ? null : lit;
}

/** The kept keys after a legend click on `key`: alone (again: all), or, with `add`, added or
 *  removed. Null is all lit. */
export function toggleLit(
	classes: readonly ColourClass[],
	keys: ReadonlySet<string> | null,
	key: string,
	add: boolean
): Set<string> | null {
	const current = litIndices(classes, keys);
	const now = current === null ? [] : [...current].map((i) => classes[i].key);
	if (!add) return now.length === 1 && now[0] === key ? null : new Set([key]);
	const next = now.includes(key) ? now.filter((k) => k !== key) : [...now, key];
	return next.length === 0 || next.length === classes.length ? null : new Set(next);
}
