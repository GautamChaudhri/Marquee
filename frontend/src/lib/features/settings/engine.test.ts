import { describe, expect, it } from 'vitest';
import type { EngineValues } from '#lib/api/types.ts';
import {
	engineChanges,
	engineValid,
	filterOptions,
	sameWeights,
	tasteBelowDefault,
	verdict,
	WEIGHT_KEYS,
	weightGroups
} from './engine.ts';

const DEFAULTS: EngineValues = {
	text_mode: 'title_only',
	text_allowed: [],
	learned_correction: 'auto',
	weights: {
		knn_sim: 0.2,
		taste_typicality: 0.18,
		dino_knn: 0.03,
		aesthetic: 0.1,
		quality_artifacts: 0.1,
		sharpness: 0.06,
		title_colorfulness: 0.04,
		face_area: 0.19,
		text_residual: 0.14,
		official_family: 0.18,
		provenance: 0.04
	},
	min_width: 500,
	min_aesthetic: 4.5,
	min_aesthetic_rescued: 2,
	group_similarity: 0.88,
	small_copy_retry: true,
	second_read_rule: true,
	title_piece_rule: false
};

function form(changes: Partial<EngineValues> = {}): EngineValues {
	return { ...structuredClone(DEFAULTS), ...changes };
}

const FIGURES = { top_pick: 77, first_three: 109, first_five: 121, total: 147 };

describe('the weights', () => {
	it('lists all eleven under the Review page families and labels', () => {
		const groups = weightGroups();
		expect(groups.map((g) => g.family)).toEqual(['Taste', 'Look', 'Content', 'Source']);
		expect(groups.flatMap((g) => g.rows.map((r) => r.key)).sort()).toEqual([...WEIGHT_KEYS].sort());
		const source = groups.find((g) => g.family === 'Source')!;
		expect(source.rows.map((r) => r.label)).toEqual(['Official artwork', 'TMDB rating']);
	});

	it('treats a difference the slider cannot show as none', () => {
		expect(sameWeights(DEFAULTS.weights, { ...DEFAULTS.weights, knn_sim: 0.2000001 })).toBe(true);
		expect(sameWeights(DEFAULTS.weights, { ...DEFAULTS.weights, knn_sim: 0.21 })).toBe(false);
	});

	it('warns only when taste match is below its default', () => {
		expect(tasteBelowDefault({ ...DEFAULTS.weights, knn_sim: 0.19 }, DEFAULTS.weights)).toBe(true);
		expect(tasteBelowDefault(DEFAULTS.weights, DEFAULTS.weights)).toBe(false);
		expect(tasteBelowDefault({ ...DEFAULTS.weights, knn_sim: 0.3 }, DEFAULTS.weights)).toBe(false);
	});
});

describe('a save', () => {
	it('sends nothing when nothing changed', () => {
		expect(engineChanges(DEFAULTS, form())).toEqual({});
	});

	it('sends only what changed, the weights as a whole', () => {
		const changed = form({ min_width: 1000, title_piece_rule: true });
		changed.weights.face_area = 0.3;
		expect(engineChanges(DEFAULTS, changed)).toEqual({
			min_width: 1000,
			title_piece_rule: true,
			weights: { ...DEFAULTS.weights, face_area: 0.3 }
		});
	});

	it('sends the categories only with a custom mode, in the page order', () => {
		expect(engineChanges(DEFAULTS, form({ text_allowed: ['rating'] }))).toEqual({});
		expect(
			engineChanges(DEFAULTS, form({ text_mode: 'custom', text_allowed: ['rating', 'tagline'] }))
		).toEqual({ text_mode: 'custom', text_allowed: ['tagline', 'rating'] });
		const stored = form({ text_mode: 'custom', text_allowed: ['tagline', 'rating'] });
		expect(
			engineChanges(stored, form({ text_mode: 'custom', text_allowed: ['rating', 'tagline'] }))
		).toEqual({});
	});

	it('allows custom with nothing chosen, and refuses the two broken forms', () => {
		expect(engineValid(form({ text_mode: 'custom', text_allowed: [] }))).toBe(true);
		expect(engineValid(form({ min_aesthetic: 3, min_aesthetic_rescued: 3.5 }))).toBe(false);
		const none = form();
		for (const key of WEIGHT_KEYS) none.weights[key] = 0;
		expect(engineValid(none)).toBe(false);
	});
});

describe('the verdict', () => {
	it('says measured at the defaults when the evaluation measured them', () => {
		expect(verdict(FIGURES, FIGURES, true, { id: 5, figures: FIGURES })).toEqual({
			text: 'Measured: blind evaluation 5',
			tone: 'muted'
		});
	});

	it('says estimate at the defaults when nothing measured them', () => {
		expect(verdict(FIGURES, FIGURES, true, null).text).toBe('Estimate');
		const other = { ...FIGURES, top_pick: 70 };
		expect(verdict(FIGURES, FIGURES, true, { id: 6, figures: other }).text).toBe('Estimate');
	});

	it('says measured for saved weights an evaluation measured, whatever they are', () => {
		const other = { ...FIGURES, top_pick: 90 };
		expect(verdict(other, FIGURES, false, { id: 6, figures: other }, true)).toEqual({
			text: 'Measured: blind evaluation 6',
			tone: 'muted'
		});
		// Not measured, or no evaluation: the estimate's words.
		expect(verdict(other, FIGURES, false, { id: 6, figures: other }, false).text).toBe(
			'Estimate: better'
		);
		expect(verdict(other, FIGURES, false, null, true).text).toBe('Estimate: better');
	});

	it('calls four top picks or fewer no clear change, beyond that better or worse', () => {
		const at = (top: number) => verdict({ ...FIGURES, top_pick: top }, FIGURES, false, null);
		expect(at(81).text).toBe('Estimate: no clear change');
		expect(at(73).text).toBe('Estimate: no clear change');
		expect(at(82)).toEqual({ text: 'Estimate: better', tone: 'good' });
		expect(at(72)).toEqual({ text: 'Estimate: worse', tone: 'bad' });
	});
});

describe('the filters', () => {
	it('offers the presets with their units', () => {
		expect(filterOptions('min_width').map((o) => o.label)).toEqual([
			'500 px',
			'750 px',
			'1000 px',
			'1500 px',
			'2000 px'
		]);
		expect(filterOptions('group_similarity').map((o) => o.label)).toContain('0.88');
		expect(filterOptions('min_aesthetic').map((o) => o.label)).toContain('4.5');
	});

	it('adds a stored value that is not a preset, in order, once', () => {
		const options = filterOptions('min_width', 640, 500);
		expect(options.map((o) => o.value)).toEqual([500, 640, 750, 1000, 1500, 2000]);
	});
});
