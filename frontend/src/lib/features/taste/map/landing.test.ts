import { describe, expect, it } from 'vitest';
import { landingText } from './landing';

describe('where it landed, in the detail panel', () => {
	it('says Top pick for the top pick and the rank for any other ranked landing', () => {
		expect(landingText({ outcome: 'ranked', card: 1, same_design: true })).toBe('Top pick');
		expect(landingText({ outcome: 'ranked', card: 3, same_design: false })).toBe('Rank 3');
		expect(landingText({ outcome: 'ranked', card: 5, same_design: false })).toBe('Rank 5');
		expect(landingText({ outcome: 'ranked', card: 9, same_design: false })).toBe('Rank 9');
	});

	it('keeps the Taste page’s words for the rest, and falls back to them with no card', () => {
		expect(landingText({ outcome: 'gated', card: null, same_design: null })).toBe(
			'Removed by a gate'
		);
		expect(landingText({ outcome: 'not_offered', card: null, same_design: null })).toBe(
			'Not on TMDB'
		);
		expect(landingText({ outcome: 'failed', card: null, same_design: null })).toBe(
			'Did not finish'
		);
		expect(landingText(null)).toBe('Not evaluated');
		expect(landingText({ outcome: 'ranked', card: null, same_design: false })).toBe('Lower');
	});
});
