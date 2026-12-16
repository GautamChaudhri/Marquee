/** What the Settings page's Engine tab decides without the browser: the weights' rows and
 *  labels (the Review page's), the text modes' words, what a save sends, the estimate's
 *  verdict, and the options the filters offer. */
import type {
	EngineFigures,
	EngineSettingsUpdate,
	EngineValues,
	EngineWeights,
	TextCategory,
	TextMode
} from '#lib/api/types.ts';
import { FAMILIES, familyOf, featureLabel } from '#lib/features/review/score.ts';

export type WeightKey = keyof EngineWeights;

/** The eleven weights in the order the tab lists them, by family, as the Review page groups
 *  a score. */
export const WEIGHT_KEYS: readonly WeightKey[] = [
	'knn_sim',
	'taste_typicality',
	'dino_knn',
	'aesthetic',
	'quality_artifacts',
	'sharpness',
	'title_colorfulness',
	'face_area',
	'text_residual',
	'official_family',
	'provenance'
];

export const WEIGHT_MAX = 0.4;
export const WEIGHT_STEP = 0.01;

export interface WeightGroup {
	family: string;
	rows: { key: WeightKey; label: string }[];
}

/** The weights grouped under their family's label, in family order. */
export function weightGroups(): WeightGroup[] {
	return FAMILIES.map((family) => ({
		family: family.label,
		rows: WEIGHT_KEYS.filter((key) => familyOf(key) === family.key).map((key) => ({
			key,
			label: featureLabel(key)
		}))
	})).filter((group) => group.rows.length > 0);
}

export const TEXT_MODE_LABELS: Record<TextMode, string> = {
	title_only: 'Title only',
	custom: 'Custom'
};

export const TEXT_MODE_LINES: Record<TextMode, string> = {
	title_only: 'Rejects a poster with any text besides the title.',
	custom: 'Accepts the title and the selected text.'
};

export const CATEGORIES: readonly TextCategory[] = [
	'tagline',
	'studio',
	'director',
	'rating',
	'billing'
];

export const CATEGORY_LABELS: Record<TextCategory, string> = {
	tagline: 'Tagline',
	studio: 'Studio',
	director: 'Director',
	rating: 'Rating',
	billing: 'Billing block'
};

/** Two weights the slider cannot tell apart are the same. */
export function sameWeight(a: number, b: number): boolean {
	return Math.abs(a - b) < WEIGHT_STEP / 2;
}

export function sameWeights(a: EngineWeights, b: EngineWeights): boolean {
	return WEIGHT_KEYS.every((key) => sameWeight(a[key], b[key]));
}

function sameList(a: readonly string[], b: readonly string[]): boolean {
	return a.length === b.length && [...a].sort().join() === [...b].sort().join();
}

/** What a save sends: only the values the form changed. The categories go only with a
 *  custom mode, where they mean something. */
export function engineChanges(stored: EngineValues, form: EngineValues): EngineSettingsUpdate {
	const update: EngineSettingsUpdate = {};
	if (form.text_mode !== stored.text_mode) update.text_mode = form.text_mode;
	if (form.text_mode === 'custom' && !sameList(form.text_allowed, stored.text_allowed)) {
		update.text_allowed = CATEGORIES.filter((c) => form.text_allowed.includes(c));
	}
	if (form.learned_correction !== stored.learned_correction) {
		update.learned_correction = form.learned_correction;
	}
	if (!sameWeights(form.weights, stored.weights)) update.weights = { ...form.weights };
	for (const key of [
		'min_width',
		'min_aesthetic',
		'min_aesthetic_rescued',
		'group_similarity',
		'small_copy_retry',
		'second_read_rule',
		'title_piece_rule'
	] as const) {
		if (form[key] !== stored[key]) (update as Record<string, unknown>)[key] = form[key];
	}
	return update;
}

/** Whether the form can be saved: the minimum with a strong taste match is not above the
 *  plain one, and at least one weight is above 0. */
export function engineValid(form: EngineValues): boolean {
	return (
		form.min_aesthetic_rescued <= form.min_aesthetic &&
		WEIGHT_KEYS.some((key) => form.weights[key] > 0)
	);
}

/** Taste match below its default: the estimate undervalues it, because a blind run leaves
 *  the movie's own exemplar out. */
export function tasteBelowDefault(form: EngineWeights, defaults: EngineWeights): boolean {
	return form.knn_sim < defaults.knn_sim && !sameWeight(form.knn_sim, defaults.knn_sim);
}

/** A top-pick difference this small is within what two runs of one evaluation differ by. */
export const NO_CLEAR_CHANGE = 4;

export interface Verdict {
	text: string;
	tone: 'good' | 'bad' | 'muted';
}

/** What the line under the figures says. With the saved weights, when the newest blind
 *  evaluation measured the saved values (`savedMeasured`), it is measured, whatever the
 *  weights are; so is the default case when that evaluation's own figures are the defaults'
 *  estimate. Otherwise an estimate, "better" or "worse" only beyond a clear change. */
export function verdict(
	weights: EngineFigures,
	defaults: EngineFigures,
	atDefaults: boolean,
	measured: { id: number; figures: EngineFigures } | null,
	savedMeasured = false
): Verdict {
	// The saved weights, measured by the newest blind evaluation: whatever they are.
	if (savedMeasured && measured !== null) {
		return { text: `Measured: blind evaluation ${measured.id}`, tone: 'muted' };
	}
	if (atDefaults) {
		const same =
			measured !== null &&
			measured.figures.top_pick === defaults.top_pick &&
			measured.figures.first_three === defaults.first_three &&
			measured.figures.first_five === defaults.first_five;
		return same
			? { text: `Measured: blind evaluation ${measured.id}`, tone: 'muted' }
			: { text: 'Estimate', tone: 'muted' };
	}
	const difference = weights.top_pick - defaults.top_pick;
	if (Math.abs(difference) <= NO_CLEAR_CHANGE) {
		return { text: 'Estimate: no clear change', tone: 'muted' };
	}
	return difference > 0
		? { text: 'Estimate: better', tone: 'good' }
		: { text: 'Estimate: worse', tone: 'bad' };
}

export interface Option {
	value: number;
	label: string;
}

const PRESETS = {
	min_width: [500, 750, 1000, 1500, 2000],
	min_aesthetic: [3.5, 4, 4.5, 5, 5.5, 6],
	min_aesthetic_rescued: [1, 1.5, 2, 2.5, 3],
	group_similarity: [0.84, 0.86, 0.88, 0.9, 0.92]
} as const;

export type FilterKey = keyof typeof PRESETS;

function filterLabel(key: FilterKey, value: number): string {
	if (key === 'min_width') return `${value} px`;
	return key === 'group_similarity' ? value.toFixed(2) : value.toFixed(1);
}

/** A filter's options; a stored value that is not a preset is one more option, in order. */
export function filterOptions(key: FilterKey, ...kept: number[]): Option[] {
	const values = new Set<number>(PRESETS[key]);
	for (const value of kept) values.add(value);
	return [...values]
		.sort((a, b) => a - b)
		.map((value) => ({ value, label: filterLabel(key, value) }));
}
