/** What the movie page says about a run and a deployment. */
import type { Candidate, Deployment, RunDetail } from '#lib/api/types.ts';

/** The ranked candidates, best first. */
export function rankedCandidates(candidates: Candidate[]): Candidate[] {
	return candidates
		.filter((c): c is Candidate & { rank: number } => c.rank !== null && c.rank !== undefined)
		.sort((a, b) => a.rank - b.rank || a.id - b.id);
}

export function blindLabel(blind: boolean | null | undefined): string {
	if (blind === true) return 'Blind';
	if (blind === false) return 'Not blind';
	return 'Blind: unknown';
}

export function runSummary(
	run: Pick<RunDetail, 'state' | 'candidate_count' | 'ranked_count' | 'error' | 'engine_status'>
): string {
	if (run.state === 'running') return 'Running';
	if (run.state === 'failed') return run.error ? `Failed · ${run.error}` : 'Failed';
	if (run.state === 'cancelled') return 'Canceled';
	const ranked = run.ranked_count ?? 0;
	const considered = run.candidate_count ?? 0;
	if (run.engine_status === 'flagged_manual') return `Ranked: 0 of ${considered}`;
	return `Ranked: ${ranked} of ${considered}`;
}

/** One line for what a deployment did. */
export function deploymentSummary(
	d: Pick<
		Deployment,
		| 'action'
		| 'initiated_by'
		| 'new_sha256'
		| 'previous_sha256'
		| 'previous_origin'
		| 'source_file'
		| 'restores_deployment_id'
	>
): string {
	const wrote =
		d.action === 'restore'
			? d.new_sha256
				? `Restored: before deployment ${d.restores_deployment_id}`
				: `Removed: before deployment ${d.restores_deployment_id}`
			: d.action === 'recover'
				? 'Restored missing poster'
				: 'Deployed: Marquee pick';
	const by = d.initiated_by === 'policy' ? ' · Deploy policy' : '';
	return `${wrote}${by}`;
}

/** What a restore of this deployment would put back. */
export function restoreTarget(d: Pick<Deployment, 'previous_sha256' | 'previous_origin'>): string {
	if (!d.previous_sha256) return 'None';
	return d.previous_origin === 'marquee' ? "Marquee's poster" : 'Your poster';
}

/** The restore confirmation's text: what comes back, and that the current poster is kept. */
export function restoreMessage(
	d: Pick<Deployment, 'id' | 'previous_sha256' | 'previous_origin'>
): string {
	const backup = 'Current poster is backed up first.';
	if (!d.previous_sha256) {
		return `Removes the current poster (state before deployment ${d.id}). ${backup}`;
	}
	const target = d.previous_origin === 'marquee' ? "Marquee's poster" : 'your poster';
	return `Restores ${target} (from before deployment ${d.id}). ${backup}`;
}
