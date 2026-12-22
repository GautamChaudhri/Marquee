/** The setup pages: their order, what each needs before the next opens, the sign's reader
 *  board for each, and where a visit lands. The step is in the address (`?step=`), and a
 *  reload resumes from what the server says is in place. */

export const STEPS = ['welcome', 'account', 'library', 'sources', 'posters', 'sync'] as const;
export type SetupStep = (typeof STEPS)[number];

/** What `GET /api/setup/state` lists as missing, in the order the pages ask for it. */
export const REQUIREMENTS = ['account', 'radarr', 'library_folders', 'tmdb'] as const;
export type Requirement = (typeof REQUIREMENTS)[number];

/** The numbered steps after Welcome. */
export const NUMBERED = STEPS.length - 1;

export const STEP_TITLES: Record<SetupStep, string> = {
	welcome: 'Setup',
	account: 'Account',
	library: 'Library',
	sources: 'Poster sources',
	posters: 'Posters',
	sync: 'First sync'
};

/** What a step must leave in place before the next opens. */
export const NEEDS: Record<SetupStep, readonly Requirement[]> = {
	welcome: [],
	account: ['account'],
	library: ['radarr', 'library_folders'],
	sources: ['tmdb'],
	posters: [],
	sync: []
};

/** The same words the API's refusal uses ("Missing: Radarr connection, library folders."). */
export const REQUIREMENT_WORDS: Record<Requirement, string> = {
	account: 'account',
	radarr: 'Radarr connection',
	library_folders: 'library folders',
	tmdb: 'TMDB connection'
};

export function stepFromParam(value: string | null): SetupStep | null {
	return (STEPS as readonly string[]).includes(value ?? '') ? (value as SetupStep) : null;
}

export function stepIndex(step: SetupStep): number {
	return STEPS.indexOf(step);
}

/** The sign's reader board: "Setup" on Welcome, else "Step 2 of 5: Library". */
export function boardLine(step: SetupStep): string {
	if (step === 'welcome') return STEP_TITLES.welcome;
	return `Step ${stepIndex(step)} of ${NUMBERED}: ${STEP_TITLES[step]}`;
}

/** What of `step`'s own needs is still missing, in the page's order. */
export function unmet(step: SetupStep, missing: readonly Requirement[]): Requirement[] {
	return NEEDS[step].filter((need) => missing.includes(need));
}

/** "Missing: Radarr connection, library folders." or null when nothing is. */
export function missingLine(needs: readonly Requirement[]): string | null {
	if (needs.length === 0) return null;
	const words = needs.map((need) => REQUIREMENT_WORDS[need]).join(', ');
	return `Missing: ${words}.`;
}

/** Where a visit lands. The step asked for, when every step before it is done; otherwise the
 *  first step whose needs are unmet. Once all four are in place, Posters: nothing records that
 *  its choices were looked at, and they matter before the first sync. With no
 *  account and no step asked for, Welcome. */
export function landing(asked: SetupStep | null, missing: readonly Requirement[]): SetupStep {
	const firstUnmet = STEPS.find((step) => unmet(step, missing).length > 0) ?? null;
	if (asked !== null) {
		const blocked = firstUnmet !== null && stepIndex(firstUnmet) < stepIndex(asked);
		if (!blocked) return asked;
	}
	if (firstUnmet === 'account' && asked === null) return 'welcome';
	return firstUnmet ?? 'posters';
}

/** The step before `step`, or null on Welcome. */
export function previous(step: SetupStep): SetupStep | null {
	const index = stepIndex(step);
	return index > 0 ? STEPS[index - 1] : null;
}

/** The step after `step`, or null on the last. */
export function next(step: SetupStep): SetupStep | null {
	const index = stepIndex(step);
	return index < STEPS.length - 1 ? STEPS[index + 1] : null;
}

export function hrefFor(step: SetupStep): string {
	return `/setup?step=${step}`;
}
