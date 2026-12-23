import { describe, expect, it } from 'vitest';
import type { Candidate, RunDetail } from '#lib/api/types.ts';
import {
	initialPreview,
	moveSelection,
	pointsAttr,
	posterName,
	previewCaption,
	rejectedInOrder,
	scalePolygon,
	sectionsOf,
	showsReasons,
	tabFrom,
	withTab
} from './rejected';

function candidate(id: number, group: string, rank: number | null = null): Candidate {
	return {
		id,
		source_file: `c${id}.jpg`,
		provider: 'tmdb',
		creator: null,
		sha256: 'a'.repeat(64),
		stage_reached: rank === null ? 'ocr' : 'ranked',
		gate_decision: null,
		rejection_reason: rank === null ? 'made_up' : null,
		rank,
		final_score: rank === null ? null : 1 - rank / 100,
		stack: null,
		is_pick: rank === 1,
		image_url: `/api/runs/1/candidates/${id}/image`,
		large_image_url: null,
		score_parts: null,
		group,
		reason: rank === null ? `Reason ${id}` : null
	};
}

type Run = Pick<RunDetail, 'groups' | 'candidates'>;

const groups: RunDetail['groups'] = [
	{ key: 'duplicate', label: 'Duplicate', count: 1 },
	{ key: 'other_text', label: 'Excess text', count: 2 }
];

describe('the rejected sections', () => {
	const run: Run = {
		groups,
		candidates: [
			candidate(1, 'ranked', 1),
			candidate(2, 'other_text'),
			candidate(3, 'ranked', 2),
			candidate(4, 'duplicate'),
			candidate(5, 'other_text')
		]
	};

	it('follow the order the API gives, with each section’s posters', () => {
		const sections = sectionsOf(run);
		expect(sections.map((s) => [s.key, s.label, s.candidates.map((c) => c.id)])).toEqual([
			['duplicate', 'Duplicate', [4]],
			['other_text', 'Excess text', [2, 5]]
		]);
		expect(rejectedInOrder(sections).map((c) => c.id)).toEqual([4, 2, 5]);
	});

	it('never drop a poster whose section the run does not list', () => {
		const sections = sectionsOf({ groups: [], candidates: [candidate(9, 'brand_new')] });
		expect(sections.map((s) => [s.label, s.candidates.length])).toEqual([['Other', 1]]);
	});

	it('leave out a section with no posters', () => {
		expect(sectionsOf({ groups, candidates: [candidate(2, 'other_text')] })).toHaveLength(1);
	});

	it('name each poster by its section, place, and reason', () => {
		const [, text] = sectionsOf(run);
		expect(posterName(text!, 1, 'Counted twice')).toBe('Excess text, poster 2 of 2: Counted twice');
		expect(posterName(text!, 0, 'Excess text')).toBe('Excess text, poster 1 of 2');
	});
});

describe('the preview', () => {
	it('opens on the top pick, else the first removed poster', () => {
		expect(
			initialPreview({
				run_type: 'ranked',
				groups,
				candidates: [candidate(3, 'ranked', 2), candidate(1, 'ranked', 1)]
			})
		).toBe(1);
		expect(
			initialPreview({
				run_type: 'ranked',
				groups,
				candidates: [candidate(2, 'other_text'), candidate(4, 'duplicate')]
			})
		).toBe(4);
		expect(initialPreview({ run_type: 'ranked', groups: [], candidates: [] })).toBeNull();
	});

	it('opens on an unranked run’s first poster, and never on one it skipped', () => {
		const run = { run_type: 'unranked' as const, groups: [] };
		const skipped = candidate(1, 'too_small');
		expect(
			initialPreview({
				...run,
				candidates: [skipped, candidate(5, 'shown'), candidate(2, 'shown')]
			})
		).toBe(5);
		expect(initialPreview({ ...run, candidates: [skipped] })).toBeNull();
	});

	it('gives an unranked poster no place, and no section of rejected ones', () => {
		expect(previewCaption(candidate(1, 'shown'), 3)).toBe('Preview');
		expect(sectionsOf({ groups: [], candidates: [candidate(1, 'shown')] })).toEqual([]);
	});

	it('says what it shows', () => {
		expect(previewCaption(candidate(1, 'ranked', 1))).toBe('Preview: Top pick');
		expect(previewCaption(candidate(3, 'ranked', 7), 2)).toBe('Preview: #2');
		expect(previewCaption(candidate(3, 'ranked', 7))).toBe('Preview');
		expect(previewCaption(candidate(2, 'other_text'))).toBe('Preview: Rejected');
	});
});

describe('the reader’s boxes', () => {
	const box = [
		[10, 20],
		[110, 20],
		[110, 44],
		[10, 44]
	] as const;

	it('scale from the 500 px file to a large copy', () => {
		expect(scalePolygon(box, { width: 500, height: 750 }, { width: 1500, height: 2250 })).toEqual([
			[30, 60],
			[330, 60],
			[330, 132],
			[30, 132]
		]);
	});

	it('scale each axis on its own, and give nothing for an empty frame', () => {
		expect(
			scalePolygon([[50, 75]], { width: 500, height: 750 }, { width: 1000, height: 750 })
		).toEqual([[100, 75]]);
		expect(scalePolygon(box, { width: 0, height: 750 }, { width: 10, height: 10 })).toEqual([]);
	});

	it('become an SVG points attribute', () => {
		expect(
			pointsAttr([
				[1.234, 5.67],
				[8, 9]
			])
		).toBe('1.2,5.7 8,9');
	});
});

describe('the arrow keys', () => {
	it('move through the posters in reading order and stop at the ends', () => {
		expect(moveSelection(0, 'ArrowRight', 3)).toBe(1);
		expect(moveSelection(1, 'ArrowDown', 3)).toBe(2);
		expect(moveSelection(2, 'ArrowRight', 3)).toBe(2);
		expect(moveSelection(2, 'ArrowLeft', 3)).toBe(1);
		expect(moveSelection(1, 'ArrowUp', 3)).toBe(0);
		expect(moveSelection(0, 'ArrowLeft', 3)).toBe(0);
		expect(moveSelection(1, 'End', 3)).toBe(2);
		expect(moveSelection(2, 'Home', 3)).toBe(0);
	});

	it('ignore other keys and an empty grid', () => {
		expect(moveSelection(0, 'Enter', 3)).toBeNull();
		expect(moveSelection(0, 'ArrowRight', 0)).toBeNull();
	});
});

describe('the tab in the address', () => {
	it('is the one named, else Ranked, or Rejected when nothing ranked', () => {
		expect(tabFrom(new URLSearchParams('tab=rejected'), true)).toBe('rejected');
		expect(tabFrom(new URLSearchParams('tab=ranked'), false)).toBe('ranked');
		expect(tabFrom(new URLSearchParams(''), true)).toBe('ranked');
		expect(tabFrom(new URLSearchParams('tab=nonsense'), false)).toBe('rejected');
	});

	it('is written into the address, keeping what else is there', () => {
		expect(withTab(new URL('http://x/review/12?a=1#top'), 'rejected')).toBe(
			'/review/12?a=1&tab=rejected#top'
		);
		expect(withTab(new URL('http://x/review/12?tab=rejected'), 'ranked')).toBe(
			'/review/12?tab=ranked'
		);
	});
});

describe('what a section shows', () => {
	it('labels posters only where the reason tells them apart or names an unknown one', () => {
		const one = { key: 'other_text', label: 'Excess text', candidates: [] };
		const same = [candidate(1, 'other_text'), candidate(2, 'other_text')].map((c) => ({
			...c,
			reason: 'Excess text'
		}));
		expect(showsReasons({ ...one, candidates: same })).toBe(false);
		const mixed = [
			{ ...candidate(3, 'duplicate'), reason: 'Same file' },
			{ ...candidate(4, 'duplicate'), reason: 'Same picture' }
		];
		expect(showsReasons({ ...one, key: 'duplicate', candidates: mixed })).toBe(true);
		expect(showsReasons({ ...one, key: 'other', candidates: [candidate(5, 'other')] })).toBe(true);
	});
});
