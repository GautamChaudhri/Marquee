import { describe, expect, it } from 'vitest';
import type { CandidateEvidence } from '#lib/api/types.ts';
import { boxesOf } from './evidence';

const box = [
	[1, 2],
	[30, 2],
	[30, 9],
	[1, 9]
];

function evidence(values: Partial<CandidateEvidence> = {}): CandidateEvidence {
	return {
		candidate_id: 1,
		group: 'other_text',
		heading: 'Too much other text',
		reason: 'Other text',
		sentence: 'Made up.',
		lines: [],
		regions: [
			{ text: 'A', confidence: 0.9, kind: 'Title', counted: false, note: null, polygon: box },
			{ text: 'B', confidence: 0.9, kind: 'Billing', counted: true, note: null, polygon: box },
			{ text: 'C', confidence: 0.9, kind: 'Other text', counted: false, note: null, polygon: box },
			{ text: 'D', confidence: 0.9, kind: 'Tagline', counted: null, note: null, polygon: null }
		],
		title_area: box,
		drawable: true,
		drawable_note: null,
		frame: { width: 500, height: 750 },
		same_as: null,
		missing: [],
		...values
	};
}

describe('the boxes drawn over a poster', () => {
	it('are the title’s area, then each region with an outline, by kind', () => {
		expect(boxesOf(evidence()).map((b) => b.kind)).toEqual([
			'title',
			'title',
			'counted',
			'uncounted'
		]);
	});

	it('are drawn plain where the API leaves the count out', () => {
		const plain = evidence({
			title_area: null,
			regions: [
				{ text: 'IMAX', confidence: 0.9, kind: 'Tagline', counted: null, note: null, polygon: box }
			]
		});
		expect(boxesOf(plain).map((b) => b.kind)).toEqual(['text']);
	});

	it('are none for an older reader’s run or a poster whose file is gone', () => {
		expect(boxesOf(evidence({ drawable: false }))).toEqual([]);
		expect(boxesOf(evidence({ frame: null }))).toEqual([]);
	});
});
