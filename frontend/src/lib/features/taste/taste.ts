/** What the Taste page says: the profile, agreement, the residual, and exemplars. */
import type { Exemplar, FeedbackListItem, Residual, TasteStatus, Tally } from '#lib/api/types.ts';
import { residualLines } from './evaluation';

/** The number of blind reviews from which the API gives a percentage. */
export const REVIEWS_FOR_PERCENT = 10;

function plural(n: number, one: string, many = `${one}s`): string {
	return `${n} ${n === 1 ? one : many}`;
}

/** The agreement lines, from blind reviews only; reviews that were not blind are apart. */
export function agreementLines(agreement: TasteStatus['agreement']): {
	blind: string[];
	apart: string[];
} {
	const t = agreement.blind;
	const blind: string[] = [];
	if (t.reviewed === 0) {
		blind.push('No blind review yet.');
	} else {
		const share =
			t.percent !== null && t.percent !== undefined ? ` (${Math.round(t.percent)}%)` : '';
		blind.push(
			`You kept the top pick in ${t.agreed} of ${plural(t.reviewed, 'blind review')}${share}.`
		);
		blind.push(`Your choice was in the top 3 in ${t.top3} of ${t.reviewed}.`);
	}
	if (t.percent === null || t.percent === undefined) {
		blind.push(
			`Not enough reviews yet for a percentage (${t.reviewed} of ${REVIEWS_FOR_PERCENT}).`
		);
	}
	const apart: string[] = [];
	if (agreement.not_blind.reviewed > 0) {
		apart.push(
			`${tallyLine(agreement.not_blind, 'review')} of runs that were not blind, counted apart and never in the percentage.`
		);
	}
	if (agreement.unknown.reviewed > 0) {
		apart.push(
			`${tallyLine(agreement.unknown, 'review')} of runs whose profile is not registered, counted apart.`
		);
	}
	return { blind, apart };
}

function tallyLine(t: Tally, what: string): string {
	return `${plural(t.reviewed, what)} (top pick kept in ${t.agreed})`;
}

/** Exemplar counts by state, as one line: "Active: 148 liked, 2 disliked · Superseded: 1". */
export function exemplarCounts(counts: TasteStatus['exemplars']): string {
	const order = ['active', 'superseded', 'revoked', 'removed'];
	const states = Object.keys(counts).sort((a, b) => order.indexOf(a) - order.indexOf(b));
	if (states.length === 0) return 'No exemplars yet.';
	return states
		.map((state) => {
			const byPolarity = counts[state] ?? {};
			const parts = [`${byPolarity.positive ?? 0} liked`, `${byPolarity.negative ?? 0} disliked`];
			return `${state[0]!.toUpperCase()}${state.slice(1)}: ${parts.join(', ')}`;
		})
		.join(' · ');
}

/** How an exemplar came to be, and what ended it if it did. */
export function exemplarSource(exemplar: Pick<Exemplar, 'source' | 'event_id'>): string {
	return exemplar.source === 'seed' ? 'From your library' : `From answer ${exemplar.event_id}`;
}

export function exemplarEnding(
	exemplar: Pick<Exemplar, 'state' | 'ended_by_event_id'>
): string | null {
	if (exemplar.state === 'active') return null;
	if (exemplar.state === 'removed') return 'Removed by you';
	const how = exemplar.state === 'revoked' ? 'Revoked' : 'Replaced';
	return exemplar.ended_by_event_id
		? `${how} by answer ${exemplar.ended_by_event_id}`
		: `${how} (before that was recorded)`;
}

/** The one marker a poster carries, only where it differs from the common case (a liked
 *  poster from the library, still used). A poster no longer used is dimmed, not marked. */
export function exemplarMarker(
	exemplar: Pick<Exemplar, 'polarity' | 'source'>
): 'Disliked' | 'Answer' | null {
	if (exemplar.polarity === 'negative') return 'Disliked';
	return exemplar.source === 'feedback' ? 'Answer' : null;
}

/** Where a poster came from and whether it is still used, in one sentence each. */
export function exemplarSentence(
	exemplar: Pick<Exemplar, 'polarity' | 'source' | 'event_id' | 'state' | 'ended_by_event_id'>
): string {
	const liked = exemplar.polarity === 'positive' ? 'Liked' : 'Disliked';
	const ending = exemplarEnding(exemplar);
	return `${liked}. ${exemplarSource(exemplar)}. ${ending ? `${ending}.` : 'Still used.'}`;
}

/** What an answer did, in plain words, without file names. */
export function answerAction(
	item: Pick<FeedbackListItem, 'action' | 'context' | 'revokes_event_id'> &
		Partial<Pick<FeedbackListItem, 'title'>>
): string {
	switch (item.action) {
		case 'approval':
			return 'Kept the top pick';
		case 'override':
			return 'Chose another poster';
		case 'rank': {
			const order = item.context?.['order'];
			const n = Array.isArray(order) ? order.length : 0;
			return n > 0 ? `Ranked ${plural(n, 'design')}` : 'Ranked the designs';
		}
		case 'reject':
			return 'Refused every design';
		case 'revoke':
			return `Undid answer ${item.revokes_event_id ?? ''}`.trim();
		case 'remove': {
			const whose = item.title ? `${item.title}’s` : 'a';
			return item.context?.['polarity'] === 'negative'
				? `Stopped learning from ${whose} disliked poster`
				: `Stopped learning from ${whose} poster`;
		}
	}
}

/** What an answer changed in the posters the profile learns from, from that movie's
 *  exemplars: those it made (their `event_id` is the answer) and those it ended. */
export function answerChange(
	item: Pick<FeedbackListItem, 'id' | 'action'> & Partial<Pick<FeedbackListItem, 'context'>>,
	exemplars: readonly Pick<
		Exemplar,
		'polarity' | 'source' | 'event_id' | 'ended_by_event_id' | 'state'
	>[]
): string {
	const made = exemplars.filter((x) => x.event_id === item.id);
	const ended = exemplars.filter((x) => x.ended_by_event_id === item.id);
	if (item.action === 'revoke') {
		if (ended.length > 0) return `stopped learning from ${plural(ended.length, 'poster')}`;
		const back = item.context?.['reactivated'];
		return Array.isArray(back) && back.length > 0
			? `learns from ${plural(back.length, 'poster')} again`
			: 'nothing changed in the profile';
	}
	// A removal always took one poster out; once undone, the row is struck through.
	if (item.action === 'remove') return 'no longer in the profile';
	const liked = made.filter((x) => x.polarity === 'positive');
	const disliked = made.filter((x) => x.polarity === 'negative');
	const replaced = ended.find((x) => x.polarity === 'positive');
	const parts: string[] = [];
	if (liked.length > 0 && replaced) {
		parts.push(
			replaced.source === 'seed'
				? 'replaced your library poster in the profile'
				: 'replaced your earlier choice in the profile'
		);
	} else if (liked.length > 0) {
		parts.push('now learns from this poster');
	}
	if (disliked.length > 0) parts.push(`learns to avoid ${plural(disliked.length, 'poster')}`);
	if (parts.length === 0) {
		if (ended.length > 0) return `stopped learning from ${plural(ended.length, 'poster')}`;
		return 'nothing changed in the profile';
	}
	return parts.join(' and ');
}

/** The learning card: its number, the words after it, the line beneath, and how far along
 *  it is (0 to 1) while it is not in use. */
export function learningFigure(residual: Residual): {
	value: string;
	unit: string | null;
	line: string | null;
	progress: number | null;
} {
	if (residual.scorer === 'weighted') {
		return { value: 'Off', unit: null, line: residualLines(residual).state, progress: null };
	}
	const active = residual.active;
	if (residual.in_use && active) {
		const before = active.baseline_accuracy;
		const after = active.candidate_accuracy;
		const line =
			before != null && after != null
				? `Held-out accuracy ${Math.round(before * 100)}% → ${Math.round(after * 100)}%`
				: null;
		return { value: 'On', unit: null, line, progress: null };
	}
	const of = residual.min_subjects;
	return {
		value: String(residual.subjects),
		unit: `of ${of} movies`,
		line: null,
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
export function removeConfirmation(title: string, liked: boolean): string {
	const which = liked ? `this poster of ${title}` : `this poster of ${title} you disliked`;
	return `Marquee stops learning from ${which}. The poster in the movie’s folder is not touched. The taste profile is rebuilt without it, and you can undo this from Your answers.`;
}

/** What the page says once a removal was recorded. */
export function removedLines(
	event: Pick<FeedbackListItem, 'id'>,
	title: string,
	status: number
): string[] {
	const lines = [`Recorded as answer ${event.id}: stopped learning from ${title}’s poster.`];
	if (status === 200) lines.push('This had already been recorded; nothing changed.');
	lines.push('Nothing is written to the movie’s folder.');
	return lines;
}
