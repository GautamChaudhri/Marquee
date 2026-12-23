/** What the Taste page and the results page say about a blind evaluation and the residual. */
import type { Evaluation, EvaluationResult, EvaluationTally, Residual } from '#lib/api/types.ts';
import { formatEstimate, formatWhen } from '#lib/format.ts';

/** Roughly how long one masked run takes on the GPU, for the confirmation. */
export const SECONDS_PER_MOVIE = 20;

/** How a running evaluation is getting on, from its batch's children: "Movies: 40 of 148 ·
 *  Running: 2". */
export function progressLine(item: Evaluation): string {
	const done = (item.progress.succeeded ?? 0) + (item.progress.failed ?? 0);
	const running = item.progress.running ?? 0;
	return `Movies: ${done} of ${item.queued}${running ? ` · Running: ${running}` : ''}`;
}

const SCORERS: Record<Evaluation['scorer'], string> = {
	weighted: 'Weighted',
	residual: 'Learned correction'
};

/** The scorer an evaluation's runs were ranked with, in the app's own words. */
export function scorerName(item: Pick<Evaluation, 'scorer'>): string {
	return SCORERS[item.scorer];
}

/** Why an evaluation stopped short, when it did. */
export function stateLine(item: Evaluation): string | null {
	if (item.state === 'cancelled') {
		return `Canceled · Movies not evaluated: ${item.not_run}`;
	}
	if (item.state === 'failed') {
		return `Failed runs: ${item.summary.all.failed} of ${item.queued}`;
	}
	return null;
}

/** When the taste profile was last measured, for the profile's facts: the moment the latest
 *  blind evaluation ended, or "None". */
export function lastEvaluation(
	latest: Pick<Evaluation, 'finished_at' | 'created_at'> | null
): string {
	return latest ? formatWhen(latest.finished_at ?? latest.created_at) : 'None';
}

/** The posters chosen in answers, counted apart: "From answers · Posters: 1 · Top pick
 *  match: 1". */
export function chosenLine(tally: Pick<EvaluationTally, 'evaluated' | 'same_design'>): string {
	return `From answers · Posters: ${tally.evaluated} · Top pick match: ${tally.same_design}`;
}

/** About how long an evaluation of `movies` takes, formatted consistently with batch estimates. */
export function duration(movies: number): string {
	return formatEstimate(movies * SECONDS_PER_MOVIE);
}

const STAGES: Record<string, string> = {
	fetch: 'download',
	dedup: 'duplicate',
	resolution: 'resolution',
	style: 'style',
	'style-features': 'style',
	'gate-style': 'style',
	ocr: 'text',
	phash: 'duplicate',
	features: 'final',
	'detail-features': 'final',
	gate: 'final'
};

/** What happened to the owner's poster in one masked run, as one badge: its words, the
 *  outcome's colour token, a note under it where there is one, and the badge's hover text. */
export function outcomeBadge(row: EvaluationResult): {
	label: string;
	token: string;
	note: string | null;
	title: string | null;
} {
	const key = landingKey(row);
	const token = OUTCOMES.find((o) => o.key === key)?.token ?? '--land-none';
	switch (row.outcome) {
		case 'ranked': {
			const label = row.pick_is_match
				? 'Top pick'
				: row.same_design
					? 'Top pick · Other variant'
					: `Design ${row.card ?? '?'} of ${row.cards ?? '?'}`;
			return { label, token, note: null, title: null };
		}
		case 'gated': {
			const stage = STAGES[row.stage ?? ''] ?? row.stage;
			return {
				label: row.reason ? gateLabel(row.reason) : NO_REASON,
				token,
				note: null,
				title: stage ? `Rejected at: ${stage[0]!.toUpperCase()}${stage.slice(1)}` : null
			};
		}
		case 'not_offered':
			return {
				label: OUTCOME_LABEL.not_offered,
				token,
				note:
					row.best_cosine !== null && row.best_cosine !== undefined
						? `Closest similarity: ${row.best_cosine.toFixed(2)}`
						: null,
				title: null
			};
		default:
			return { label: 'Failed', token, note: row.reason ?? null, title: null };
	}
}

/** The residual's state as one badge: in use, not in use, or off (SCORER=weighted). */
export function residualBadge(residual: Residual): {
	label: 'In use' | 'Not in use' | 'Off';
	tone: 'good' | 'neutral';
} {
	if (residual.scorer === 'weighted') return { label: 'Off', tone: 'neutral' };
	return residual.in_use
		? { label: 'In use', tone: 'good' }
		: { label: 'Not in use', tone: 'neutral' };
}

/** The API's `why` as it is, or null where it adds nothing: in use, and the last training is
 *  the one in use. */
export function residualWhy(residual: Residual): string | null {
	const last = residual.last_training;
	if (residual.in_use && residual.active && (!last || last.id === residual.active.id)) return null;
	return residual.why.trim() || null;
}

/** Held-out agreement without and with the residual, in percent, when the active artifact
 *  has both. */
export function residualAccuracy(
	residual: Residual
): { without: number; with: number; heldOut: number } | null {
	const active = residual.active;
	if (!active || active.baseline_accuracy == null || active.candidate_accuracy == null) {
		return null;
	}
	return {
		without: Math.round(active.baseline_accuracy * 100),
		with: Math.round(active.candidate_accuracy * 100),
		heldOut: active.held_out_subjects ?? 0
	};
}

/** What the active residual leans on: its six largest weights, by size. */
export function residualFeatures(residual: Residual): { name: string; weight: number }[] {
	return Object.entries(residual.active?.weights ?? {})
		.map(([name, weight]) => ({ name, weight }))
		.filter((f) => f.weight !== 0)
		.sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight))
		.slice(0, 6);
}

/** A share as a whole percent, or null when there is nothing to share. */
export function percentOf(count: number, of: number): number | null {
	return of > 0 ? Math.round((100 * count) / of) : null;
}

/** How a figure moved since an earlier evaluation, in percentage points: "+16 points since
 *  evaluation 4", "−3 points since evaluation 4", or "No change since evaluation 4". */
export function changeSince(
	now: number,
	was: number,
	evaluationId: number
): { text: string; tone: 'good' | 'low' | 'muted' } {
	const points = now - was;
	const since = `since evaluation ${evaluationId}`;
	const moved = `${Math.abs(points)} ${Math.abs(points) === 1 ? 'point' : 'points'} ${since}`;
	if (points > 0) return { text: `+${moved}`, tone: 'good' };
	if (points < 0) return { text: `−${moved}`, tone: 'low' };
	return { text: `No change ${since}`, tone: 'muted' };
}

export type OutcomeKey = 'top' | 'top3' | 'top5' | 'lower' | 'gated' | 'not_offered' | 'failed';

/** Every place a hand pick can land, in the bar's order, with its words and its colour's
 *  token: the Taste page's bar and the taste map both read them from here. */
export const OUTCOMES: readonly { key: OutcomeKey; label: string; token: string }[] = [
	{ key: 'top', label: 'Top pick', token: '--land-top' },
	{ key: 'top3', label: 'Designs 2–3', token: '--land-top3' },
	{ key: 'top5', label: 'Designs 4–5', token: '--land-top5' },
	{ key: 'lower', label: 'Designs 6+', token: '--land-lower' },
	{ key: 'gated', label: 'Rejected', token: '--land-gated' },
	{ key: 'not_offered', label: 'Not offered', token: '--land-none' },
	{ key: 'failed', label: 'Failed', token: '--land-failed' }
];

const OUTCOME_LABEL = Object.fromEntries(OUTCOMES.map((o) => [o.key, o.label])) as Record<
	OutcomeKey,
	string
>;

/** Where one movie's hand pick landed, as one of the bar's segments: the same rules the
 *  evaluation's tally counts by (top pick when the pick was its design, then by card). */
export function landingKey(
	landing: { outcome: string; card?: number | null; same_design?: boolean | null } | null
): OutcomeKey | null {
	if (!landing) return null;
	switch (landing.outcome) {
		case 'ranked': {
			if (landing.same_design) return 'top';
			const card = landing.card ?? Infinity;
			if (card <= 3) return 'top3';
			if (card <= 5) return 'top5';
			return 'lower';
		}
		case 'gated':
			return 'gated';
		case 'not_offered':
			return 'not_offered';
		case 'failed':
			return 'failed';
		default:
			return null;
	}
}

export interface OutcomeSegment {
	key: OutcomeKey;
	label: string;
	count: number;
	/** Its share of the whole bar, from 0 to 1. */
	share: number;
}

/** Where the owner's posters landed, as the bar's segments in order: the whole is every
 *  poster evaluated. "Failed" is there only when a run failed. */
export function outcomeSegments(tally: EvaluationTally): OutcomeSegment[] {
	const parts: [OutcomeKey, number][] = [
		['top', tally.same_design],
		['top3', tally.top3 - tally.same_design],
		['top5', tally.top5 - tally.top3],
		['lower', tally.ranked - tally.top5],
		['gated', tally.gated],
		['not_offered', tally.not_offered]
	];
	if (tally.failed > 0) parts.push(['failed', tally.failed]);
	const whole = tally.evaluated;
	return parts.map(([key, raw]) => {
		const count = Math.max(0, raw);
		return { key, label: OUTCOME_LABEL[key], count, share: whole > 0 ? count / whole : 0 };
	});
}

/** The bar's legend as one sentence, for a screen reader: "Top pick: 77, Designs 2–3: 32, …".
 *  An outcome that counts nothing is left out, as it is in the legend. */
export function outcomeLabel(segments: readonly OutcomeSegment[]): string {
	return segments
		.filter((s) => s.count > 0)
		.map((s) => `${s.label}: ${s.count}`)
		.join(', ');
}

/** The section names the review page's Rejected tab uses for the same reasons (every code in
 *  marquee/artwork/evidence.py). */
const NO_REASON = 'Reason not recorded';
const GATE_REASONS: Record<string, string> = {
	dedup_sha256: 'Duplicate',
	dedup_phash: 'Duplicate',
	dedup_min_width: 'Too small',
	resolution_floor: 'Too small',
	off_style_floor: 'Style mismatch',
	no_text: 'No text found',
	no_title: 'No title found',
	text_heavy: 'Excess text',
	missing_required: 'Required text missing',
	format_blocklist: 'Format badge',
	has_title: 'Title present',
	aesthetic_floor: 'Low aesthetic score',
	fan_junk_combo: 'Low aesthetic score',
	download_error: 'Processing failed',
	feature_error: 'Processing failed',
	ocr_error: 'Processing failed',
	ocr_rejected: 'Text check'
};

/** A gate's reason in plain words; one this page does not know shows as the engine wrote it. */
export function gateLabel(reason: string): string {
	const code = reason.includes(':') ? reason.slice(0, reason.indexOf(':')).trim() : reason;
	return GATE_REASONS[code] ?? reason;
}

/** Why a gate removed the owner's posters, most frequent first. A key is "stage: reason";
 *  a reason this page knows gets a plain label with the engine's reason as its term, any
 *  other key shows as it is. Reasons that read the same are one row, their terms side by side. */
export function gateRows(
	gatedBy: Record<string, number>
): { label: string; term: string | null; count: number }[] {
	const rows = new Map<string, { label: string; term: string | null; count: number }>();
	for (const [key, count] of Object.entries(gatedBy)) {
		const rest = key.includes(': ') ? key.slice(key.indexOf(': ') + 2) : key;
		const code = rest.includes(':') ? rest.slice(0, rest.indexOf(':')).trim() : rest;
		const plain = GATE_REASONS[code];
		// The tally writes a missing reason as "?".
		const label = code === '?' ? NO_REASON : (plain ?? key);
		const row = rows.get(label) ?? { label, term: null, count: 0 };
		row.count += count;
		const terms = row.term?.split(', ') ?? [];
		if (plain && !terms.includes(code)) row.term = [...terms, code].join(', ');
		rows.set(label, row);
	}
	return [...rows.values()].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

export interface TrendPoint {
	id: number;
	/** "Top pick match", in percent. */
	top: number;
	/** "First 3 designs", in percent. */
	top3: number;
}

/** Every evaluation that succeeded, oldest first, as points for the trend. One with no
 *  hand-picked poster evaluated has no point. */
export function trendPoints(items: readonly Evaluation[]): TrendPoint[] {
	return items
		.filter((item) => item.state === 'succeeded' && item.summary.seed.evaluated > 0)
		.sort((a, b) => a.id - b.id)
		.map((item) => {
			const t = item.summary.seed;
			return {
				id: item.id,
				top: percentOf(t.same_design, t.evaluated) ?? 0,
				top3: percentOf(t.top3, t.evaluated) ?? 0
			};
		});
}

/** Earlier evaluations the trend has no point for (cancelled or failed), oldest first, as
 *  "Evaluation 3 (Canceled)". */
export function notCharted(items: readonly Evaluation[]): { id: number; text: string }[] {
	return items
		.filter((item) => item.state === 'cancelled' || item.state === 'failed')
		.sort((a, b) => a.id - b.id)
		.map((item) => ({
			id: item.id,
			text: `Evaluation ${item.id} (${item.state === 'cancelled' ? 'Canceled' : 'Failed'})`
		}));
}

/** What a blind evaluation of this many movies asks before it starts. */
export function evaluationConfirmation(movies: number): string {
	const size = movies > 0 ? `Movies: ${movies} · Estimated time: ${duration(movies)}. ` : '';
	return `${size}Candidates are downloaded again. Posters, answers, and the taste profile are not changed.`;
}
