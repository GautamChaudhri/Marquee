/** Jump start's words and rules: the guided start of an installation that has too few
 *  hand-picked posters for a first taste profile. The owner chooses a poster for each of the
 *  movies Marquee queues, and the profile is built from those. */
import type { JumpStart, SeedPreview } from '#lib/api/types.ts';
import { READING } from './seed.ts';

export const JUMP_TEXT = {
	name: 'Jump start',
	start: 'Start jump start',
	stop: 'Stop jump start',
	question: 'Hand-picked posters',
	questionNote:
		'Yes: Marquee learns from the library posters · ' +
		'No: Written by a tool, such as Radarr or a media server',
	inProgress: 'Jump start: In progress',
	nothingLeft:
		'Movies left to queue: None. Run a movie from the Library, or add movies in Radarr and sync.',
	noneQueued: 'Runs queued: None',
	ready:
		'Ranked runs check and rank the posters and name a top pick. ' +
		'Run type can be changed later in Settings.',
	toRanked: 'Switch to Ranked',
	keepUnranked: 'Keep Unranked',
	ranked: 'Run type: Ranked',
	openTaste: 'Open Taste',
	openReview: 'Open Review',
	complete: 'Jump start complete',
	runTypeLocked: 'Locked: Unranked until jump start is complete',
	newMoviesPaused: 'Paused: Jump start in progress'
} as const;

export const STOP_CONFIRMATION = {
	title: 'Stop jump start?',
	message:
		'Run type stays Unranked and can be changed in Settings. Queued runs are canceled. ' +
		'Chosen posters keep counting toward the taste profile.'
} as const;

/** The code of a refusal to leave Unranked while jump start holds the run type. */
export const JUMP_START_ACTIVE = 'jump_start_active';

/** The answers to "Hand-picked posters"; it stands on neither until one is given. */
export const PICKED = [
	{ value: 'yes', label: 'Yes' },
	{ value: 'no', label: 'No' }
] as const;
export type Picked = (typeof PICKED)[number]['value'] | '';

/** Marquee queues a fifth more movies than posters are missing (`SURPLUS_PERCENT` in
 *  `marquee/taste/jump_start.py`), so that a few can be dismissed. */
const SURPLUS = 1.2;

// ── Before it starts ─────────────────────────────────────────────────────

/** How many posters the library gives a profile, as the build would read them. */
export function libraryCount(preview: Pick<SeedPreview, 'posters' | 'staged'>): number {
	return preview.staged ?? preview.posters;
}

/** Whether to ask who picked the library's posters. Not when there are none; also while they
 *  cannot be read. An answer once given to a start is not asked again. */
export function asksWhoPicked(
	jump: Pick<JumpStart, 'state' | 'hand_picked'>,
	preview: Pick<SeedPreview, 'posters' | 'staged'>
): boolean {
	if (jump.state !== 'off' && jump.hand_picked !== null) return false;
	return libraryCount(preview) > 0;
}

/** The one thing to do while there is no profile. */
export type Offer =
	/** Nothing, until the question is answered. */
	| { kind: 'ask' }
	/** Build the profile from the library's posters: they are the owner's, and enough. */
	| { kind: 'build' }
	/** The same, but the library cannot be read now, so either press would be refused. */
	| { kind: 'blocked' }
	/** Start jump start. */
	| { kind: 'start'; line: string; note: string | null };

/** `handPicked`: the answer given, or null; `asked`: whether the question is on the page. */
export function offerOf(
	jump: Pick<JumpStart, 'state' | 'target' | 'liked' | 'movies' | 'available'>,
	preview: Pick<SeedPreview, 'posters' | 'staged' | 'refusal' | 'exemplars'>,
	asked: boolean,
	handPicked: boolean | null
): Offer {
	if (asked && handPicked === null) return { kind: 'ask' };
	const own = asked && handPicked ? libraryCount(preview) : 0;
	if (own >= jump.target) {
		if (preview.refusal === null) return { kind: 'build' };
		// Training posters that exist already refuse a build from the library, but not a start,
		// which learns from it.
		if (jump.state === 'off' && preview.exemplars === 0) return { kind: 'blocked' };
	}

	const missing = Math.max(jump.target - jump.liked - own, 0);
	const line = [
		own > 0 && `From the library: ${own}`,
		(missing > 0 || own === 0) && `Posters to choose: ${missing}`
	];
	return {
		kind: 'start',
		line: line.filter(Boolean).join(' · '),
		note: startNote(jump, missing, own)
	};
}

function startNote(
	{ target, movies, available }: Pick<JumpStart, 'target' | 'movies' | 'available'>,
	missing: number,
	own: number
): string | null {
	if (missing === 0) return null;
	if (movies < target) return tooSmall(movies, target);
	// A movie whose own poster is learned from is not run.
	const queued = Math.min(Math.ceil(missing * SURPLUS), Math.max(available - own, 0));
	if (queued === 0) return null;
	return (
		`Marquee fetches the posters of ${queued} ${queued === 1 ? 'movie' : 'movies'}, unranked. ` +
		'One is chosen for each on the Review page.'
	);
}

function tooSmall(movies: number, target: number): string {
	return `Movies in library: ${movies} · Required: ${target}`;
}

/** The line once it has started. `coming`: the movies with a run running or queued. */
export function startedLine(jump: Pick<JumpStart, 'reading'>, coming: number): string {
	if (jump.reading) return `Started · ${READING}`;
	return coming > 0 ? `Started · Runs queued: ${coming}` : 'Started';
}

// ── While it is active ───────────────────────────────────────────────────

/** A fact: its label, if it has one, and its value. */
export interface Fact {
	label: string | null;
	value: string;
}

/** "12 of 30". A choice too many does not read as one of more than there are. */
export function chosenOf({ liked, target }: Pick<JumpStart, 'liked' | 'target'>): string {
	return `${Math.min(liked, target)} of ${target}`;
}

/** Where an active jump start stands. */
export function factsOf(jump: Pick<JumpStart, 'phase' | 'liked' | 'target' | 'reading'>): Fact[] {
	if (jump.phase === 'ready')
		return [
			{ label: 'Taste profile', value: 'Built' },
			{ label: 'Liked posters', value: `${jump.liked}` }
		];
	const facts: Fact[] = [{ label: 'Chosen', value: chosenOf(jump) }];
	if (jump.phase === 'building') facts.push({ label: 'Taste profile', value: 'Building' });
	else if (jump.reading) facts.push({ label: null, value: READING });
	return facts;
}

/** What to do, and what keeps it from being done. Nothing while the library is read or the
 *  profile is built: there is nothing to do then. `inPlay`: the movies awaiting a choice or on
 *  their way to one; null while that is not known. */
export function guidance(
	jump: Pick<JumpStart, 'phase' | 'liked' | 'target' | 'reading' | 'movies' | 'available'>,
	inPlay: number | null
): { text: string | null; note: string | null } {
	const { phase, liked, target, movies, available } = jump;
	if (phase !== 'collecting' || jump.reading || liked >= target) return { text: null, note: null };
	const text =
		`A taste profile needs ${target} chosen posters. Choose one for each movie below. ` +
		'Run type stays Unranked until the profile is built.';
	if (movies < target) return { text, note: tooSmall(movies, target) };
	const short = inPlay !== null && liked + inPlay < target;
	return { text, note: short && available === 0 ? JUMP_TEXT.nothingLeft : null };
}

/** What the Review list says of jump start's runs, by its newest read. */
export interface Queue {
	/** Movies awaiting a choice. */
	listed: number;
	/** Movies with a run running or queued. */
	coming: number;
	/** That read was sent before jump start could queue runs again, after it had read the library
	 *  or had a problem: the runs it queues then are not in this count. */
	held: boolean;
}

/** Whether jump start waits for runs that nothing brings: those queued were canceled, which it
 *  does not make up for by itself. `queue`: null while it is not known. */
export function noneQueued(
	jump: Pick<JumpStart, 'phase' | 'liked' | 'target' | 'reading' | 'available' | 'problem'>,
	queue: Queue | null
): boolean {
	if (jump.phase !== 'collecting' || jump.reading || jump.problem) return false;
	if (queue === null || queue.held || queue.coming > 0) return false;
	return jump.liked + queue.listed < jump.target && jump.available > 0;
}

/** Whether a change (an answer) is the one that gave a first profile enough posters. */
export function reachedTarget(
	before: Pick<JumpStart, 'state' | 'liked' | 'target'> | null,
	after: Pick<JumpStart, 'state' | 'liked' | 'target'> | null
): boolean {
	if (before?.state !== 'active' || after?.state !== 'active') return false;
	return before.liked < before.target && after.liked >= after.target;
}

/** What the Taste page shows while there is no profile. `lost`: one was built, and its file is
 *  gone. `rebuild`: build it from the posters liked now, which are enough. `active`: how far
 *  jump start is. `first`: how to get a first one. */
export function noProfileBlock(
	lost: boolean,
	jump: Pick<JumpStart, 'state' | 'phase' | 'liked' | 'target'> | null
): 'rebuild' | 'active' | 'first' {
	if (lost) return 'rebuild';
	if (jump === null) return 'first';
	const active = jump.state === 'active';
	if (active && jump.phase !== 'collecting') return 'active';
	if (jump.liked >= jump.target) return 'rebuild';
	return active ? 'active' : 'first';
}

/** A refusal in one line. The API begins its own with what was not done. */
export function refusedLine(
	what: 'Not started' | 'Not stopped' | 'Not saved',
	message: string
): string {
	return message.startsWith(`${what}: `) ? message : `${what}: ${message}`;
}
