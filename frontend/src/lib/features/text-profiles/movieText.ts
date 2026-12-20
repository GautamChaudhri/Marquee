/** What a movie's text settings popup and button decide without the browser: the button's
 *  tags, the checks on a phrase of additional allowed text, whether a draft changed, and
 *  the footer's line about the movie's run awaiting review. */
import type { MovieTextSettings, TextSettingsRun } from '#lib/api/types.ts';

export const PHRASES_MAX = 10;
export const PHRASE_MAX = 80;
export const PHRASE_PLACEHOLDER = 'Text as printed on the poster';
export const EXTRA_NOTE =
	"Always optional: allowed on this movie's posters under any profile, never required.";

export type PhraseError = 'Enter text' | 'Already listed' | 'Limit: 10' | 'Limit: 80 characters';

/** What is wrong with adding ``input`` to ``phrases``, or null. */
export function phraseError(input: string, phrases: readonly string[]): PhraseError | null {
	const phrase = input.trim();
	if (!phrase) return 'Enter text';
	if (phrase.length > PHRASE_MAX) return 'Limit: 80 characters';
	if (phrases.some((p) => p.toLowerCase() === phrase.toLowerCase())) return 'Already listed';
	if (phrases.length >= PHRASES_MAX) return 'Limit: 10';
	return null;
}

/** The tags on the movie's button: "Override" with an override profile, "Text: n" with
 *  additional text. */
export function movieTags(info: Pick<MovieTextSettings, 'profile_id' | 'extra_allowed'>): string[] {
	const tags: string[] = [];
	if (info.profile_id !== null) tags.push('Override');
	if (info.extra_allowed.length > 0) tags.push(`Text: ${info.extra_allowed.length}`);
	return tags;
}

/** A movie's settings being edited: the override (null: follow the active profile) and the
 *  additional text. */
export interface MovieDraft {
	profileId: number | null;
	phrases: string[];
}

export function movieDraftOf(
	info: Pick<MovieTextSettings, 'profile_id' | 'extra_allowed'>
): MovieDraft {
	return { profileId: info.profile_id, phrases: [...info.extra_allowed] };
}

export function movieDraftChanged(
	draft: MovieDraft,
	saved: Pick<MovieTextSettings, 'profile_id' | 'extra_allowed'>
): boolean {
	return (
		draft.profileId !== saved.profile_id ||
		draft.phrases.length !== saved.extra_allowed.length ||
		draft.phrases.some((phrase, index) => phrase !== saved.extra_allowed[index])
	);
}

export interface RunLine {
	text: string;
	resortable: boolean;
}

/** The footer's line about the movie's run awaiting review when it is sorted with another
 *  policy: "Run 796: Sorted with Title only" (it can be re-sorted) or "Run 796: Rerun
 *  required". Nothing when there is no such run or it is current. */
export function runLine(run: TextSettingsRun): RunLine | null {
	if (
		run.run_id === null ||
		run.run_id === undefined ||
		(run.state !== 'stale' && run.state !== 'rerun_required')
	) {
		return null;
	}
	if (run.state === 'stale') {
		return {
			text: `Run ${run.run_id}: Sorted with ${run.sorted_with ?? 'another profile'}`,
			resortable: true
		};
	}
	return { text: `Run ${run.run_id}: Rerun required`, resortable: false };
}
