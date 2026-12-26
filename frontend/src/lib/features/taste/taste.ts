/** What the Taste page says: the profile, agreement, the residual, and exemplars. */
import type {
	Exemplar,
	FeedbackListItem,
	Residual,
	TasteStatus,
	Tally,
	Job
} from '#lib/api/types.ts';
import { jobLine } from '#lib/features/jobs/jobs.ts';
import { phrase } from '#lib/format.ts';
import { residualBadge } from './evaluation';

function plural(n: number, one: string, many = `${one}s`): string {
	return `${n} ${n === 1 ? one : many}`;
}

/** The reviews counted apart from the blind ones, one row per group that has any:
 *  "Not blind · Top pick kept: 1 of 2". */
export function apartRows(agreement: TasteStatus['agreement']): string[] {
	const rows: string[] = [];
	const add = (label: string, t: Tally) => {
		if (t.reviewed > 0) {
			rows.push(`${label} · Top pick kept: ${t.agreed} of ${t.reviewed}`);
		}
	};
	add('Not blind', agreement.not_blind);
	add('Blind status unknown', agreement.unknown);
	return rows;
}

/** What became of a training poster, by the API's name for its state. */
const STATES: Record<string, string> = {
	active: 'In use',
	superseded: 'Replaced',
	revoked: 'Undone',
	removed: 'Removed'
};

/** Training posters by state, as one line (the System page): "In use: 148 liked, 2 disliked ·
 *  Replaced: 1 liked, 0 disliked". */
export function exemplarCounts(counts: TasteStatus['exemplars']): string {
	const order = Object.keys(STATES);
	const states = Object.keys(counts).sort((a, b) => order.indexOf(a) - order.indexOf(b));
	if (states.length === 0) return 'None';
	return states
		.map((state) => {
			const byPolarity = counts[state] ?? {};
			const parts = [`${byPolarity.positive ?? 0} liked`, `${byPolarity.negative ?? 0} disliked`];
			return `${STATES[state] ?? state}: ${parts.join(', ')}`;
		})
		.join(' · ');
}

/** The one marker a poster carries, only where it differs from the common case (a liked
 *  poster from the library, still used). A poster no longer used is dimmed, not marked. */
export function exemplarMarker(
	exemplar: Pick<Exemplar, 'polarity' | 'source'>
): 'Disliked' | 'Answer' | null {
	if (exemplar.polarity === 'negative') return 'Disliked';
	return exemplar.source === 'feedback' ? 'Answer' : null;
}

/** What a training poster is in one line (the taste map's detail panel): "Liked · Learned
 *  from: Answer 12 · In use". */
export function exemplarSentence(
	exemplar: Pick<Exemplar, 'polarity' | 'source' | 'event_id' | 'state' | 'ended_by_event_id'>
): string {
	const liked = exemplar.polarity === 'positive' ? 'Liked' : 'Disliked';
	const { source, status } = exemplarFacts(exemplar);
	return `${liked} · Learned from: ${source} · ${status}`;
}

/** Two facts about a training poster: what it was learned from ("Library", "Answer 12") and
 *  whether it is still used ("In use", "Replaced by answer 3", "Removed"). */
export function exemplarFacts(
	exemplar: Pick<Exemplar, 'source' | 'event_id' | 'state' | 'ended_by_event_id'>
): { source: string; status: string } {
	const source =
		exemplar.source === 'seed' ? 'Library' : `Answer ${exemplar.event_id ?? ''}`.trim();
	const state = STATES[exemplar.state] ?? exemplar.state;
	const by = exemplar.state === 'superseded' || exemplar.state === 'revoked';
	return {
		source,
		status:
			by && exemplar.ended_by_event_id ? `${state} by answer ${exemplar.ended_by_event_id}` : state
	};
}

/** What an answer did, in a few words, without file names or the movie (the row names it). */
export function answerAction(
	item: Pick<FeedbackListItem, 'action' | 'context' | 'revokes_event_id'>
): string {
	switch (item.action) {
		case 'approval':
			return 'Top pick kept';
		case 'override':
			return 'Other poster chosen';
		case 'rank': {
			const order = item.context?.['order'];
			const n = Array.isArray(order) ? order.length : 0;
			return n > 0 ? `Ranked: ${plural(n, 'design')}` : 'Ranked';
		}
		case 'reject':
			return 'All designs disliked';
		case 'select':
			return 'Poster chosen';
		// It teaches nothing, so it is never on the Taste page's list.
		case 'dismiss':
			return 'Dismissed';
		case 'revoke':
			return `Undo of answer ${item.revokes_event_id ?? ''}`.trim();
		case 'remove':
			return item.context?.['polarity'] === 'negative'
				? 'Disliked training poster removed'
				: 'Training poster removed';
	}
}

/** What an answer changed in the posters the profile learns from, as short badges, from
 *  that movie's exemplars: those it made (their `event_id` is the answer) and those it
 *  ended. */
export function answerChange(
	item: Pick<FeedbackListItem, 'id' | 'action'> & Partial<Pick<FeedbackListItem, 'context'>>,
	exemplars: readonly Pick<
		Exemplar,
		'polarity' | 'source' | 'event_id' | 'ended_by_event_id' | 'state'
	>[]
): string[] {
	const made = exemplars.filter((x) => x.event_id === item.id);
	const ended = exemplars.filter((x) => x.ended_by_event_id === item.id);
	if (item.action === 'revoke') {
		if (ended.length > 0) return [`Removed: ${ended.length}`];
		const back = item.context?.['reactivated'];
		return Array.isArray(back) && back.length > 0 ? [`Restored: ${back.length}`] : ['No change'];
	}
	// What was done says it: "Training poster removed".
	if (item.action === 'remove') return [];
	const liked = made.filter((x) => x.polarity === 'positive');
	const disliked = made.filter((x) => x.polarity === 'negative');
	const replaced = ended.find((x) => x.polarity === 'positive');
	const badges: string[] = [];
	if (liked.length > 0 && replaced) {
		badges.push(
			replaced.source === 'seed' ? 'Replaced library poster' : "Replaced earlier answer's poster"
		);
	} else if (liked.length > 0) {
		badges.push('Added');
	}
	if (disliked.length > 0) badges.push(`Disliked added: ${disliked.length}`);
	if (badges.length === 0) return [ended.length > 0 ? `Removed: ${ended.length}` : 'No change'];
	return badges;
}

/** The Learning tile: its value, the words after it, the line beneath, and how far along it
 *  is (0 to 1) while it collects answers. Its state is in the popup badge's words ("In use",
 *  "Not in use", "Off"); Off (SCORER=weighted) has no line: the popup says why. */
export function learningFigure(residual: Residual): {
	value: string;
	unit: string | null;
	line: string | null;
	progress: number | null;
} {
	if (residual.scorer === 'weighted') {
		return { value: 'Off', unit: null, line: null, progress: null };
	}
	const active = residual.active;
	if (residual.in_use && active) {
		const before = active.baseline_accuracy;
		const after = active.candidate_accuracy;
		const line =
			before != null && after != null
				? `Accuracy: ${Math.round(before * 100)}% → ${Math.round(after * 100)}%`
				: null;
		return { value: residualBadge(residual).label, unit: null, line, progress: null };
	}
	const of = residual.min_subjects;
	return {
		value: String(residual.subjects),
		unit: `of ${of} movies`,
		line: residualBadge(residual).label,
		progress: of > 0 ? Math.min(1, residual.subjects / of) : 1
	};
}

/** A by-month or by-profile tally as rows, by key (months sort oldest first). */
export function agreementRows(
	tallies: Record<string, Tally>
): { key: string; reviewed: number; agreed: number; top3: number }[] {
	return Object.entries(tallies)
		.filter(([, t]) => t.reviewed > 0)
		.sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }))
		.map(([key, t]) => ({ key, reviewed: t.reviewed, agreed: t.agreed, top3: t.top3 }));
}

/** The confirmation for "Remove from training". */
export const REMOVE_CONFIRMATION =
	'The taste profile is rebuilt without this poster. The current poster is not changed. This can be undone in Your answers.';

/** What the page says once a removal was recorded: the answer, or that the same request had
 *  been recorded before (status 200). */
export function removedLine(event: Pick<FeedbackListItem, 'id'>, status: number): string {
	return status === 200 ? `Already recorded: Answer ${event.id}` : `Answer ${event.id} recorded`;
}

/** The taste rebuild an answer queued, before and after its job is read: "Taste rebuild: Succeeded ·
 *  Job 12". */
export function rebuildLine(id: number, job: Job | null): string {
	return job ? jobLine('Taste rebuild', job) : `Taste rebuild: Loading… · Job ${id}`;
}

/** What the Review page says of a profile that was not built, on the Taste page, whose headline
 *  names the profile. */
export function notBuilt(problem: string): string {
	return problem.replace(/^Taste profile: /, '');
}

/** Why a job that was to build the profile built none, or null: it failed, it was canceled, or
 *  it ended well with nothing built (its `skipped`). */
export function buildReason(job: Pick<Job, 'state' | 'error' | 'result'> | null): string | null {
	if (job?.state === 'failed') return phrase(job.error ?? 'Reason not recorded');
	if (job?.state === 'cancelled') return 'Canceled';
	if (job?.state !== 'succeeded') return null;
	const skipped = (job.result as { skipped?: unknown } | null)?.skipped;
	return typeof skipped === 'string' && skipped !== '' ? phrase(skipped) : null;
}
