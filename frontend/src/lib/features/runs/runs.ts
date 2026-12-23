/** What the movie page says about a run and a deployment. */
import type { Deployment, RunDetail } from '#lib/api/types.ts';

export function blindLabel(blind: boolean | null | undefined): string {
	if (blind === true) return 'Blind';
	if (blind === false) return 'Not blind';
	return 'Blind: unknown';
}

function countOf(counts: RunDetail['counts'], name: string): number {
	const value = counts?.[name];
	return typeof value === 'number' ? value : 0;
}

export function runSummary(
	run: Pick<
		RunDetail,
		'run_type' | 'state' | 'candidate_count' | 'ranked_count' | 'counts' | 'error' | 'engine_status'
	>
): string {
	if (run.state === 'running') return 'Running';
	if (run.state === 'failed') return run.error ? `Failed: ${run.error}` : 'Failed';
	if (run.state === 'cancelled') return 'Canceled';
	if (run.run_type === 'unranked') {
		return `Posters: ${countOf(run.counts, 'posters')} · Designs: ${countOf(run.counts, 'designs')}`;
	}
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
		| 'run_type'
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
				? `Restored: Poster from before deployment ${d.restores_deployment_id}`
				: `Removed: Poster (none before deployment ${d.restores_deployment_id})`
			: d.action === 'recover'
				? 'Restored: Missing poster'
				: d.run_type === 'unranked'
					? 'Deployed: Chosen poster'
					: 'Deployed: Marquee pick';
	const by = d.initiated_by === 'policy' ? ' · Chosen by: Deploy policy' : '';
	return `${wrote}${by}`;
}

/** What a restore of this deployment would put back. */
export function restoreTarget(d: Pick<Deployment, 'previous_sha256' | 'previous_origin'>): string {
	if (!d.previous_sha256) return 'None';
	return d.previous_origin === 'marquee' ? 'Marquee' : 'Yours';
}

/** What the page asks before it restores: what comes back, or that the poster goes when there
 *  was none before, and that the current one, if there is one, is kept. The button is red when a poster in the
 *  folder is overwritten or removed (`hasPoster`: one is there now). */
export function restoreQuestion(
	d: Pick<Deployment, 'id' | 'previous_sha256' | 'previous_origin'>,
	hasPoster: boolean
): { title: string; message: string; confirmLabel: string; tone: 'bad' | 'gold' } {
	if (!d.previous_sha256) {
		return {
			title: 'Remove current poster?',
			message: `Removes the current poster: there was none before deployment ${d.id}. It is backed up first.`,
			confirmLabel: 'Remove',
			tone: 'bad'
		};
	}
	const target = d.previous_origin === 'marquee' ? "Marquee's poster" : 'your poster';
	return {
		title: 'Restore previous poster?',
		message: `Restores ${target} from before deployment ${d.id}.${
			hasPoster ? ' The current poster is backed up first.' : ''
		}`,
		confirmLabel: 'Restore',
		tone: hasPoster ? 'bad' : 'gold'
	};
}
