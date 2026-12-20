import { describe, expect, it } from 'vitest';
import type { Candidate } from '#lib/api/types.ts';
import {
	blindLabel,
	deploymentSummary,
	rankedCandidates,
	restoreMessage,
	restoreTarget,
	runSummary
} from './runs';

function candidate(id: number, rank: number | null): Candidate {
	return {
		id,
		source_file: `${id}.jpg`,
		provider: 'tmdb',
		creator: null,
		sha256: null,
		stage_reached: null,
		gate_decision: null,
		rejection_reason: rank === null ? 'text_heavy' : null,
		rank,
		final_score: rank === null ? null : 1 - rank / 10,
		stack: null,
		is_pick: rank === 1,
		image_url: null,
		large_image_url: null,
		score_parts: null,
		group: rank === null ? 'other_text' : 'ranked',
		reason: rank === null ? 'Other text' : null
	};
}

describe('runs', () => {
	it('show the ranked candidates, best first', () => {
		const shown = rankedCandidates([
			candidate(1, 3),
			candidate(2, null),
			candidate(3, 1),
			candidate(4, 2)
		]);
		expect(shown.map((c) => c.id)).toEqual([3, 4, 1]);
	});

	it('summarise a run', () => {
		const done = {
			state: 'completed' as const,
			candidate_count: 40,
			ranked_count: 12,
			error: null,
			engine_status: 'completed'
		};
		expect(runSummary(done)).toBe('Ranked: 12 of 40');
		expect(runSummary({ ...done, engine_status: 'flagged_manual', ranked_count: 0 })).toBe(
			'Ranked: 0 of 40'
		);
		expect(runSummary({ ...done, state: 'failed', error: 'TMDB answered 500' })).toBe(
			'Failed · TMDB answered 500'
		);
		expect(runSummary({ ...done, state: 'running' })).toBe('Running');
		expect(blindLabel(true)).toBe('Blind');
		expect(blindLabel(false)).toBe('Not blind');
		expect(blindLabel(null)).toBe('Blind: unknown');
	});

	it('say what a deployment did and what restoring it puts back', () => {
		const deploy = {
			action: 'deploy' as const,
			initiated_by: 'owner' as const,
			new_sha256: 'a'.repeat(64),
			previous_sha256: 'b'.repeat(64),
			previous_origin: 'library' as const,
			source_file: 'x.jpg',
			restores_deployment_id: null
		};
		expect(deploymentSummary(deploy)).toBe('Deployed: Marquee pick');
		expect(deploymentSummary({ ...deploy, initiated_by: 'policy' })).toBe(
			'Deployed: Marquee pick · Deploy policy'
		);
		expect(deploymentSummary({ ...deploy, action: 'recover' })).toBe('Restored missing poster');
		expect(deploymentSummary({ ...deploy, action: 'recover', initiated_by: 'policy' })).toBe(
			'Restored missing poster · Deploy policy'
		);
		expect(deploymentSummary({ ...deploy, action: 'restore', restores_deployment_id: 4 })).toBe(
			'Restored: before deployment 4'
		);
		expect(
			deploymentSummary({
				...deploy,
				action: 'restore',
				new_sha256: null,
				restores_deployment_id: 4
			})
		).toBe('Removed: before deployment 4');
		expect(restoreTarget(deploy)).toBe('Your poster');
		expect(restoreTarget({ ...deploy, previous_origin: 'marquee' })).toBe("Marquee's poster");
		expect(restoreTarget({ previous_sha256: null, previous_origin: null })).toBe('None');
		expect(restoreMessage({ ...deploy, id: 2 })).toBe(
			'Restores your poster (from before deployment 2). Current poster is backed up first.'
		);
		expect(restoreMessage({ id: 2, previous_sha256: null, previous_origin: null })).toBe(
			'Removes the current poster (state before deployment 2). Current poster is backed up first.'
		);
	});
});
