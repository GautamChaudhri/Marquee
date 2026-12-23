/** What the text profile popup decides without the browser: the elements' and rules' words,
 *  the reliability meter, a draft's changes, its name's check, and which buttons show. */
import type {
	TextElement,
	TextProfile,
	TextProfileList,
	TextReliability,
	TextRule,
	TextRuleSet
} from '#lib/api/types.ts';

export type ElementKey = TextElement['key'];

export const ELEMENT_LABELS: Record<ElementKey, string> = {
	title: 'Movie title',
	tagline: 'Tagline',
	billing: 'Cast and credits',
	director: 'Director credit',
	studio: 'Studio marks',
	rating: 'Rating marks',
	format: 'Format marks',
	other: 'Other text'
};

/** A short hint under an element whose label alone does not say what it covers. */
export const ELEMENT_HINTS: Partial<Record<ElementKey, string>> = {
	rating: 'PG-13, R',
	format: '4K, IMAX, Dolby',
	other: 'Dates, awards'
};

export const RULE_LABELS: Record<TextRule, string> = {
	required: 'Required',
	optional: 'Optional',
	not_allowed: 'Not allowed'
};

/** The rules in the order the segmented control shows them. */
export const RULE_ORDER: readonly TextRule[] = ['not_allowed', 'optional', 'required'];

export const RELIABILITY_TIP = 'Share of accepted sample posters showing only allowed text';

/** Both popups', loading or not. */
export const POPUP_WIDTH = '860px';

export const NAME_MAX = 64;
export const NAME_PLACEHOLDER = 'Profile name';

/** The rules a new profile starts from: Title only's. */
export function titleOnlyRules(): TextRuleSet {
	return {
		title: 'required',
		tagline: 'not_allowed',
		billing: 'not_allowed',
		director: 'not_allowed',
		studio: 'not_allowed',
		rating: 'not_allowed',
		format: 'not_allowed',
		other: 'not_allowed'
	};
}

/** A reliability as a whole percentage. */
export function percent(found: TextReliability): number {
	return found.sample > 0 ? Math.round((found.fit / found.sample) * 100) : 0;
}

/** The meter's colour: good from 90%, warn from 70%, low under that. */
export function reliabilityTone(found: TextReliability): 'good' | 'warn' | 'low' {
	const share = found.sample > 0 ? found.fit / found.sample : 0;
	return share >= 0.9 ? 'good' : share >= 0.7 ? 'warn' : 'low';
}

/** "Posters: 24 of 25": the meter's accessible text. */
export function reliabilityWords(found: TextReliability): string {
	return `Posters: ${found.fit} of ${found.sample}`;
}

/** The rules an element takes, in the control's order. */
export function rulesOf(element: TextElement): TextRule[] {
	return RULE_ORDER.filter((rule) => element.rules.includes(rule));
}

/** A profile being edited in the popup: an existing custom profile (`id`), or a new one not
 *  yet saved (`id` null). */
export interface Draft {
	id: number | null;
	name: string;
	rules: TextRuleSet;
}

export function draftOf(profile: TextProfile): Draft {
	return { id: profile.id, name: profile.name, rules: { ...profile.rules } };
}

export function newDraft(): Draft {
	return { id: null, name: '', rules: titleOnlyRules() };
}

/** A new unsaved profile with `profile`'s rules, named "<name> copy" (cut to fit). */
export function duplicateDraft(profile: TextProfile): Draft {
	const suffix = ' copy';
	return {
		id: null,
		name: profile.name.slice(0, NAME_MAX - suffix.length).trimEnd() + suffix,
		rules: { ...profile.rules }
	};
}

export function sameRules(a: TextRuleSet, b: TextRuleSet): boolean {
	return (Object.keys(ELEMENT_LABELS) as ElementKey[]).every((key) => a[key] === b[key]);
}

/** Whether a draft differs from what is saved: a new one always does. */
export function changed(draft: Draft, saved: TextProfile | null): boolean {
	if (draft.id === null || saved === null) return true;
	return draft.name.trim() !== saved.name || !sameRules(draft.rules, saved.rules);
}

export type NameError = 'Name: Required' | 'Name: Already in use';

/** What is wrong with a draft's name, from what the list holds. */
export function nameError(draft: Draft, profiles: readonly TextProfile[]): NameError | null {
	const name = draft.name.trim();
	if (!name) return 'Name: Required';
	const lower = name.toLowerCase();
	if (profiles.some((p) => p.id !== draft.id && p.name.toLowerCase() === lower)) {
		return 'Name: Already in use';
	}
	return null;
}

/** What a save sends for an existing profile: only what changed. */
export function updateOf(draft: Draft, saved: TextProfile): { name?: string; rules?: TextRuleSet } {
	const body: { name?: string; rules?: TextRuleSet } = {};
	if (draft.name.trim() !== saved.name) body.name = draft.name.trim();
	if (!sameRules(draft.rules, saved.rules)) body.rules = { ...draft.rules };
	return body;
}

export interface FooterActions {
	delete: boolean;
	duplicate: boolean;
	save: boolean;
	activate: boolean;
}

/** The footer's buttons, as they apply: Delete (a saved custom profile that is not active),
 *  Duplicate (anything saved), Save (custom, with changes), Set as active (a saved profile
 *  that is not the active one, with nothing unsaved). */
export function footerActions(
	selected: TextProfile | null,
	draft: Draft | null,
	dirty: boolean
): FooterActions {
	if (draft && draft.id === null) {
		return { delete: false, duplicate: false, save: true, activate: false };
	}
	const custom = !!selected && !selected.builtin;
	return {
		delete: custom && !selected.active,
		duplicate: !!selected,
		save: custom && dirty,
		activate: !!selected && !selected.active && !dirty
	};
}

export function activeOf(list: TextProfileList | null): TextProfile | null {
	return list?.profiles.find((p) => p.active) ?? null;
}

/** The list once a profile was saved, in the API's order: the built-ins, then the custom ones
 *  by name. The answer to a save does not count the movies overriding with the profile, so the
 *  count in the list stays. */
export function withSaved(list: TextProfileList, saved: TextProfile): TextProfileList {
	const before = list.profiles.find((p) => p.id === saved.id);
	const custom = [
		...customs(list).filter((p) => p.id !== saved.id),
		{ ...saved, movies: before?.movies ?? 0 }
	];
	const name = (p: TextProfile) => p.name.toLowerCase();
	custom.sort((a, b) => (name(a) < name(b) ? -1 : name(a) > name(b) ? 1 : a.id - b.id));
	return { ...list, profiles: [...builtIns(list), ...custom] };
}

/** The list once a profile was deleted. */
export function withoutProfile(list: TextProfileList, id: number): TextProfileList {
	return { ...list, profiles: list.profiles.filter((p) => p.id !== id) };
}

/** The list once a movie's override went from one profile to another (null: none). */
export function withOverride(
	list: TextProfileList,
	from: number | null,
	to: number | null
): TextProfileList {
	if (from === to) return list;
	const moved = (id: number) => (id === to ? 1 : 0) - (id === from ? 1 : 0);
	return {
		...list,
		profiles: list.profiles.map((p) => ({ ...p, movies: p.movies + moved(p.id) }))
	};
}

export function builtIns(list: TextProfileList): TextProfile[] {
	return list.profiles.filter((p) => p.builtin);
}

export function customs(list: TextProfileList): TextProfile[] {
	return list.profiles.filter((p) => !p.builtin);
}
