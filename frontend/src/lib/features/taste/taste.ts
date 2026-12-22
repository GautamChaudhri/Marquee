/** What the Taste page says: the profile, agreement, the residual, and exemplars. */
import type {
	Exemplar,
	FeedbackListItem,
	Residual,
	TasteStatus,
	Tally,
	Job
} from '#lib/api/types.ts';
import { residualBadge } from './evaluation';

function plural(n: number, one: string, many = `${one}s`): string {
	return `${n} ${n === 1 ? one : many}`;
}

/** The reviews counted apart from the blind ones, one row per group that has any:
 *  "Not blind: 2 reviews, top pick kept in 1". */
export function apartRows(agreement: TasteStatus['agreement']): string[] {
	const rows: string[] = [];
	const add = (label: string, t: Tally) => {
		if (t.reviewed > 0) {
			rows.push(`${label}: ${plural(t.reviewed, 'review')}, top pick kept in ${t.agreed}`);
		}
	};
	add('Not blind', agreement.not_blind);
	add('Unregistered profile', agreement.unknown);
	return rows;
}

/** Exemplar counts by state, as one line (the System page): "Active: 148 liked, 2 disliked · Superseded: 1". */
export function exemplarCounts(counts: TasteStatus['exemplars']): string {
	const order = ['active', 'superseded', 'revoked', 'removed'];
	const states = Object.keys(counts).sort((a, b) => order.indexOf(a) - order.indexOf(b));
	if (states.length === 0) return 'None';
	return states
		.map((state) => {
			const byPolarity = counts[state] ?? {};
			const parts = [`${byPolarity.positive ?? 0} liked`, `${byPolarity.negative ?? 0} disliked`];
			return `${state[0]!.toUpperCase()}${state.slice(1)}: ${parts.join(', ')}`;
		})
		.join(' · ');
}

/** How an exemplar came to be, and what ended it if it did (the taste map's sentence). */
export function exemplarSource(exemplar: Pick<Exemplar, 'source' | 'event_id'>): string {
	return exemplar.source === 'seed' ? 'From your library' : `From answer ${exemplar.event_id}`;
}

export function exemplarEnding(
	exemplar: Pick<Exemplar, 'state' | 'ended_by_event_id'>
): string | null {
	if (exemplar.state === 'active') return null;
	if (exemplar.state === 'removed') return 'Removed by you';
	const how = exemplar.state === 'revoked' ? 'Revoked' : 'Replaced';
	return exemplar.ended_by_event_id ? `${how} by answer ${exemplar.ended_by_event_id}` : how;
}

/** The one marker a poster carries, only where it differs from the common case (a liked
 *  poster from the library, still used). A poster no longer used is dimmed, not marked. */
export function exemplarMarker(
	exemplar: Pick<Exemplar, 'polarity' | 'source'>
): 'Disliked' | 'Answer' | null {
	if (exemplar.polarity === 'negative') return 'Disliked';
	return exemplar.source === 'feedback' ? 'Answer' : null;
}

/** Where a poster came from and whether it is still used, in one sentence each (the taste
 *  map's detail panel). */
export function exemplarSentence(
	exemplar: Pick<Exemplar, 'polarity' | 'source' | 'event_id' | 'state' | 'ended_by_event_id'>
): string {
	const liked = exemplar.polarity === 'positive' ? 'Liked' : 'Disliked';
	const ending = exemplarEnding(exemplar);
	return `${liked}. ${exemplarSource(exemplar)}. ${ending ? `${ending}.` : 'In use.'}`;
}

/** The Posters popup's two facts about a poster: where it came from ("Library", "Answer 12")
 *  and whether it is still used ("In use", "Replaced by answer 3", "Removed"). */
export function exemplarFacts(
	exemplar: Pick<Exemplar, 'source' | 'event_id' | 'state' | 'ended_by_event_id'>
): { source: string; status: string } {
	const source =
		exemplar.source === 'seed' ? 'Library' : `Answer ${exemplar.event_id ?? ''}`.trim();
	let status: string;
	if (exemplar.state === 'active') status = 'In use';
	else if (exemplar.state === 'removed') status = 'Removed';
	else {
		const how = exemplar.state === 'revoked' ? 'Revoked' : 'Replaced';
		status = exemplar.ended_by_event_id ? `${how} by answer ${exemplar.ended_by_event_id}` : how;
	}
	return { source, status };
}

/** What an answer did, in a few words, without file names or the movie (the row names it). */
export function answerAction(
	item: Pick<FeedbackListItem, 'action' | 'context' | 'revokes_event_id'>
): string {
	switch (item.action) {
		case 'approval':
			return 'Kept top pick';
		case 'override':
			return 'Chose another poster';
		case 'rank': {
			const order = item.context?.['order'];
			const n = Array.isArray(order) ? order.length : 0;
			return n > 0 ? `Ranked ${plural(n, 'design')}` : 'Ranked designs';
		}
		case 'reject':
			return 'Rejected all';
		case 'revoke':
			return `Undo of answer ${item.revokes_event_id ?? ''}`.trim();
		case 'remove':
			return item.context?.['polarity'] === 'negative'
				? 'Stopped learning (disliked)'
				: 'Stopped learning';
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
		if (ended.length > 0) return [`${ended.length} removed`];
		const back = item.context?.['reactivated'];
		return Array.isArray(back) && back.length > 0 ? [`${back.length} restored`] : ['No change'];
	}
	// A removal always took one poster out; once undone, the row is struck through.
	if (item.action === 'remove') return ['Removed'];
	const liked = made.filter((x) => x.polarity === 'positive');
	const disliked = made.filter((x) => x.polarity === 'negative');
	const replaced = ended.find((x) => x.polarity === 'positive');
	const badges: string[] = [];
	if (liked.length > 0 && replaced) {
		badges.push(replaced.source === 'seed' ? 'Replaced library poster' : 'Replaced earlier choice');
	} else if (liked.length > 0) {
		badges.push('Added');
	}
	if (disliked.length > 0) badges.push(`${disliked.length} disliked added`);
	if (badges.length === 0) return [ended.length > 0 ? `${ended.length} removed` : 'No change'];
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

/** The confirmation for "Stop learning from this". */
export const REMOVE_CONFIRMATION =
	'Rebuilds the profile without this poster. Folder poster unchanged. Can be undone in Your answers.';

/** What the page says once a removal was recorded: the answer, or that the same request had
 *  been recorded before (status 200). */
export function removedLine(event: Pick<FeedbackListItem, 'id'>, status: number): string {
	return status === 200 ? `Already recorded: answer ${event.id}` : `Answer ${event.id} recorded`;
}

/** Why a job that was to build the profile built none, or null: it failed, it was canceled, or
 *  it ended well with nothing built (its `skipped`). */
export function buildReason(job: Pick<Job, 'state' | 'error' | 'result'> | null): string | null {
	if (job?.state === 'failed') return job.error ?? 'Failed';
	if (job?.state === 'cancelled') return 'Canceled';
	if (job?.state !== 'succeeded') return null;
	const skipped = (job.result as { skipped?: unknown } | null)?.skipped;
	return typeof skipped === 'string' && skipped !== '' ? skipped : null;
}
