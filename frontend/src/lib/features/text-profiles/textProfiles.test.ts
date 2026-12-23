import { describe, expect, it } from 'vitest';
import type { TextElement, TextProfile, TextProfileList } from '#lib/api/types.ts';
import {
	changed,
	draftOf,
	duplicateDraft,
	ELEMENT_LABELS,
	footerActions,
	nameError,
	newDraft,
	percent,
	reliabilityTone,
	reliabilityWords,
	rulesOf,
	sameRules,
	titleOnlyRules,
	updateOf,
	withoutProfile,
	withOverride,
	withSaved
} from './textProfiles.ts';

const TITLE_ONLY: TextProfile = {
	id: 1,
	key: 'title_only',
	name: 'Title only',
	builtin: true,
	active: true,
	rules: titleOnlyRules(),
	reliability: null,
	movies: 0
};
const TEXTLESS: TextProfile = {
	...TITLE_ONLY,
	id: 2,
	key: 'textless',
	name: 'Textless',
	active: false,
	rules: { ...titleOnlyRules(), title: 'not_allowed' },
	reliability: { fit: 31, sample: 36 }
};
const STUDIO: TextProfile = {
	id: 3,
	key: 'custom-3',
	name: 'Title and studio',
	builtin: false,
	active: false,
	rules: { ...titleOnlyRules(), studio: 'optional' },
	reliability: null,
	movies: 0
};
const ALL = [TITLE_ONLY, TEXTLESS, STUDIO];

describe('reliability', () => {
	it('is a whole percentage with its words', () => {
		expect(percent({ fit: 24, sample: 25 })).toBe(96);
		expect(percent({ fit: 31, sample: 36 })).toBe(86);
		expect(percent({ fit: 0, sample: 0 })).toBe(0);
		expect(reliabilityWords({ fit: 24, sample: 25 })).toBe('Posters: 24 of 25');
	});

	it('is good from 90%, warn from 70%, low under that', () => {
		expect(reliabilityTone({ fit: 24, sample: 25 })).toBe('good');
		expect(reliabilityTone({ fit: 9, sample: 10 })).toBe('good');
		expect(reliabilityTone({ fit: 21, sample: 25 })).toBe('warn');
		expect(reliabilityTone({ fit: 7, sample: 10 })).toBe('warn');
		expect(reliabilityTone({ fit: 12, sample: 25 })).toBe('low');
	});
});

describe('elements and rules', () => {
	it('labels every element, in order', () => {
		expect(Object.values(ELEMENT_LABELS)).toEqual([
			'Movie title',
			'Tagline',
			'Cast and credits',
			'Director credit',
			'Studio marks',
			'Rating marks',
			'Format marks',
			'Other text'
		]);
	});

	it('shows the rules an element takes, in the control order', () => {
		const other: TextElement = {
			key: 'other',
			rules: ['optional', 'not_allowed'],
			reliability: null
		};
		const title: TextElement = {
			key: 'title',
			rules: ['required', 'optional', 'not_allowed'],
			reliability: null
		};
		expect(rulesOf(other)).toEqual(['not_allowed', 'optional']);
		expect(rulesOf(title)).toEqual(['not_allowed', 'optional', 'required']);
	});
});

describe('drafts', () => {
	it('starts a new profile from Title only with no name', () => {
		const draft = newDraft();
		expect(draft).toEqual({ id: null, name: '', rules: titleOnlyRules() });
		expect(changed(draft, null)).toBe(true);
	});

	it('duplicates as "<name> copy", unsaved, cut to fit', () => {
		expect(duplicateDraft(STUDIO)).toEqual({
			id: null,
			name: 'Title and studio copy',
			rules: STUDIO.rules
		});
		const long = { ...STUDIO, name: 'x'.repeat(64) };
		expect(duplicateDraft(long).name).toHaveLength(64);
		expect(duplicateDraft(long).name.endsWith(' copy')).toBe(true);
	});

	it('changes only when the trimmed name or a rule differs', () => {
		const draft = draftOf(STUDIO);
		expect(changed(draft, STUDIO)).toBe(false);
		expect(changed({ ...draft, name: ' Title and studio ' }, STUDIO)).toBe(false);
		expect(changed({ ...draft, name: 'Other' }, STUDIO)).toBe(true);
		const ruled = { ...draft, rules: { ...draft.rules, rating: 'optional' as const } };
		expect(changed(ruled, STUDIO)).toBe(true);
		expect(sameRules(STUDIO.rules, { ...STUDIO.rules })).toBe(true);
	});

	it('sends only what changed', () => {
		const draft = draftOf(STUDIO);
		expect(updateOf(draft, STUDIO)).toEqual({});
		expect(updateOf({ ...draft, name: ' New ' }, STUDIO)).toEqual({ name: 'New' });
		const rules = { ...draft.rules, other: 'optional' as const };
		expect(updateOf({ ...draft, rules }, STUDIO)).toEqual({ rules });
	});
});

describe('names', () => {
	it('needs a name, unique without regard to case', () => {
		expect(nameError(newDraft(), ALL)).toBe('Name: Required');
		expect(nameError({ ...newDraft(), name: '   ' }, ALL)).toBe('Name: Required');
		expect(nameError({ ...newDraft(), name: 'title ONLY' }, ALL)).toBe('Name: Already in use');
		expect(nameError({ ...newDraft(), name: 'Title and rating' }, ALL)).toBeNull();
		// A profile keeps its own name.
		expect(nameError(draftOf(STUDIO), ALL)).toBeNull();
	});
});

describe('footer', () => {
	it('offers what applies to a built-in', () => {
		expect(footerActions(TITLE_ONLY, null, false)).toEqual({
			delete: false,
			duplicate: true,
			save: false,
			activate: false
		});
		expect(footerActions(TEXTLESS, null, false)).toEqual({
			delete: false,
			duplicate: true,
			save: false,
			activate: true
		});
	});

	it('offers what applies to a custom profile, with and without changes', () => {
		const draft = draftOf(STUDIO);
		expect(footerActions(STUDIO, draft, false)).toEqual({
			delete: true,
			duplicate: true,
			save: false,
			activate: true
		});
		expect(footerActions(STUDIO, draft, true)).toEqual({
			delete: true,
			duplicate: true,
			save: true,
			activate: false
		});
		expect(footerActions({ ...STUDIO, active: true }, draft, false)).toEqual({
			delete: false,
			duplicate: true,
			save: false,
			activate: false
		});
	});

	it('offers only Save to a new profile', () => {
		expect(footerActions(null, newDraft(), true)).toEqual({
			delete: false,
			duplicate: false,
			save: true,
			activate: false
		});
	});
});

describe('the list after a change', () => {
	const custom = (id: number, name: string, movies = 0): TextProfile => ({
		...TITLE_ONLY,
		id,
		key: `custom-${id}`,
		name,
		builtin: false,
		active: false,
		movies
	});
	const list: TextProfileList = {
		profiles: [TITLE_ONLY, TEXTLESS, custom(3, 'Studio', 2)],
		elements: []
	};
	const names = (of: TextProfileList) => of.profiles.map((p) => p.name);

	it('has a new profile among the custom ones, by name', () => {
		const next = withSaved(list, custom(4, 'rating'));
		expect(names(next)).toEqual(['Title only', 'Textless', 'rating', 'Studio']);
		expect(names(list)).toHaveLength(3);
	});

	it('has a changed profile in its new place, and keeps its count of movies', () => {
		const both = withSaved(list, custom(4, 'Rating'));
		const next = withSaved(both, custom(3, 'Director'));
		expect(names(next)).toEqual(['Title only', 'Textless', 'Director', 'Rating']);
		expect(next.profiles[2]!.movies).toBe(2);
	});

	it('no longer has a deleted one', () => {
		expect(names(withoutProfile(list, 3))).toEqual(['Title only', 'Textless']);
	});

	it('counts a movie with the profile it overrides with now', () => {
		const counts = (from: number | null, to: number | null) =>
			withOverride(list, from, to).profiles.map((p) => p.movies);
		expect(counts(null, 3)).toEqual([0, 0, 3]);
		expect(counts(3, 2)).toEqual([0, 1, 1]);
		expect(counts(3, null)).toEqual([0, 0, 1]);
		expect(counts(3, 3)).toEqual([0, 0, 2]);
	});
});
