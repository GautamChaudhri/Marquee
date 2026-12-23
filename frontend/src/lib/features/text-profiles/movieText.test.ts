import { describe, expect, it } from 'vitest';
import {
	movieDraftChanged,
	movieDraftOf,
	movieTags,
	PHRASE_MAX,
	PHRASES_MAX,
	phraseError,
	runLine
} from './movieText.ts';

describe('a phrase of additional allowed text', () => {
	it('is refused when empty or only spaces', () => {
		expect(phraseError('', [])).toBe('Text: Required');
		expect(phraseError('   ', [])).toBe('Text: Required');
	});

	it('is at most 80 characters once trimmed', () => {
		expect(phraseError('a'.repeat(PHRASE_MAX), [])).toBeNull();
		expect(phraseError(`  ${'a'.repeat(PHRASE_MAX)}  `, [])).toBeNull();
		expect(phraseError('a'.repeat(PHRASE_MAX + 1), [])).toBe('Text: 80 characters maximum');
	});

	it('is listed once, without regard to case', () => {
		expect(phraseError('Pixar', ['PIXAR'])).toBe('Text: Already listed');
		expect(phraseError(' pixar ', ['Pixar'])).toBe('Text: Already listed');
		expect(phraseError('Disney', ['Pixar'])).toBeNull();
	});

	it('is one of at most 10', () => {
		const full = Array.from({ length: PHRASES_MAX }, (_, i) => `Phrase ${i}`);
		expect(phraseError('One more', full)).toBe('Additional allowed text: 10 entries maximum');
		expect(phraseError('One more', full.slice(1))).toBeNull();
	});
});

describe("the movie's button", () => {
	it('carries a tag for an override and one for its text', () => {
		expect(movieTags({ profile_id: null, extra_allowed: [] })).toEqual([]);
		expect(movieTags({ profile_id: 3, extra_allowed: [] })).toEqual(['Override']);
		expect(movieTags({ profile_id: null, extra_allowed: ['A', 'B'] })).toEqual(['Allowed text: 2']);
		expect(movieTags({ profile_id: 3, extra_allowed: ['A'] })).toEqual([
			'Override',
			'Allowed text: 1'
		]);
	});
});

describe("the movie's draft", () => {
	const saved = { profile_id: null, extra_allowed: ['Pixar'] };

	it('starts as saved and is a copy', () => {
		const draft = movieDraftOf(saved);
		expect(draft).toEqual({ profileId: null, phrases: ['Pixar'] });
		draft.phrases.push('Disney');
		expect(saved.extra_allowed).toEqual(['Pixar']);
	});

	it('has changed when the profile or any phrase differs', () => {
		expect(movieDraftChanged(movieDraftOf(saved), saved)).toBe(false);
		expect(movieDraftChanged({ profileId: 2, phrases: ['Pixar'] }, saved)).toBe(true);
		expect(movieDraftChanged({ profileId: null, phrases: [] }, saved)).toBe(true);
		expect(movieDraftChanged({ profileId: null, phrases: ['Disney'] }, saved)).toBe(true);
	});
});

describe("the footer's line about the run awaiting review", () => {
	it('says nothing without such a run or when it is current', () => {
		expect(runLine({ state: 'none', run_id: null, sorted_with: null, reason: null })).toBeNull();
		expect(
			runLine({ state: 'current', run_id: 7, sorted_with: 'Title only', reason: null })
		).toBeNull();
	});

	it('names the profile and offers a re-sort when it can be re-sorted', () => {
		expect(
			runLine({ state: 'stale', run_id: 796, sorted_with: 'Title only', reason: null })
		).toEqual({ text: 'Run 796 · Sorted with: Title only', resortable: true });
	});

	it('says a rerun is required when it cannot be', () => {
		expect(
			runLine({
				state: 'rerun_required',
				run_id: 796,
				sorted_with: 'Title only',
				reason: 'A run of this movie is queued or running'
			})
		).toEqual({
			text: 'Run 796: Rerun required (A run of this movie is queued or running)',
			resortable: false
		});
	});
});
