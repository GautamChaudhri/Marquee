/** One candidate's evidence, read from the API once per page view and kept while the page
 *  is open: moving back and forth through a grid asks for each poster only once. */
import { api, call, type ApiResult } from '#lib/api/client.ts';
import type { CandidateEvidence } from '#lib/api/types.ts';
import type { Polygon } from './rejected';

const KEEP = 200;
const kept = new Map<string, CandidateEvidence>();

export async function loadEvidence(
	runId: number,
	candidateId: number
): Promise<ApiResult<CandidateEvidence>> {
	const key = `${runId}/${candidateId}`;
	const known = kept.get(key);
	if (known) return { ok: true, status: 200, data: known };
	const result = await call(
		api.GET('/api/runs/{run_id}/candidates/{candidate_id}/evidence', {
			params: { path: { run_id: runId, candidate_id: candidateId } }
		})
	);
	if (result.ok) {
		if (kept.size >= KEEP) kept.delete(kept.keys().next().value!);
		kept.set(key, result.data);
	}
	return result;
}

/** How a region is drawn and keyed: the title; other text that counted against the poster;
 *  other text that did not; other text whose count the API leaves out, which it does
 *  wherever counting is not why the poster stands where it does. */
export type BoxKind = 'title' | 'counted' | 'uncounted' | 'text';

export function regionKind(region: CandidateEvidence['regions'][number]): BoxKind {
	if (region.kind === 'Title') return 'title';
	if (region.counted === true) return 'counted';
	if (region.counted === false) return 'uncounted';
	return 'text';
}

/** What each swatch means, as the legend under "Detected text" names it. */
export const KIND_LABELS: Record<BoxKind, string> = {
	title: 'Title',
	counted: 'Counted',
	uncounted: 'Not counted',
	text: 'Other text'
};

const KIND_ORDER: readonly BoxKind[] = ['title', 'counted', 'uncounted', 'text'];

/** The swatch kinds a list of regions uses, in the order a legend names them. */
export function kindsInUse(regions: CandidateEvidence['regions']): BoxKind[] {
	const used = new Set(regions.map(regionKind));
	return KIND_ORDER.filter((kind) => used.has(kind));
}

/** The boxes drawn over a poster, in the frame of its 500 px file: the title's area, then
 *  each region with an outline. None for a run whose reader turned posters, or a poster
 *  whose file is gone. */
export function boxesOf(evidence: CandidateEvidence): { polygon: Polygon; kind: BoxKind }[] {
	if (!evidence.drawable || !evidence.frame) return [];
	const boxes: { polygon: Polygon; kind: BoxKind }[] = [];
	if (evidence.title_area && evidence.title_area.length >= 3) {
		boxes.push({ polygon: evidence.title_area, kind: 'title' });
	}
	for (const region of evidence.regions) {
		if (!region.polygon || region.polygon.length < 3) continue;
		boxes.push({ polygon: region.polygon, kind: regionKind(region) });
	}
	return boxes;
}
