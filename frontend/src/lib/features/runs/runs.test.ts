import { describe, expect, it } from 'vitest';
import type { Candidate } from '#lib/api/types.ts';
import {
	blindLabel,
	deploymentSummary,
	rankedCandidates,
	restoreQuestion,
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
		reason: rank === null ? 'Excess text' : null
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
			'Failed: TMDB answered 500'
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
			'Deployed: Marquee pick · Chosen by: Deploy policy'
		);
		expect(deploymentSummary({ ...deploy, action: 'recover' })).toBe('Restored: Missing poster');
		expect(deploymentSummary({ ...deploy, action: 'recover', initiated_by: 'policy' })).toBe(
			'Restored: Missing poster · Chosen by: Deploy policy'
		);
		expect(deploymentSummary({ ...deploy, action: 'restore', restores_deployment_id: 4 })).toBe(
			'Restored: Poster from before deployment 4'
		);
		expect(
			deploymentSummary({
				...deploy,
				action: 'restore',
				new_sha256: null,
				restores_deployment_id: 4
			})
		).toBe('Removed: Poster (none before deployment 4)');
		expect(restoreTarget(deploy)).toBe('Yours');
		expect(restoreTarget({ ...deploy, previous_origin: 'marquee' })).toBe('Marquee');
		expect(restoreTarget({ previous_sha256: null, previous_origin: null })).toBe('None');
	});

	it('ask before a restore in the words and the colour of what it does', () => {
		const deployed = {
			id: 2,
			previous_sha256: 'b'.repeat(64),
			previous_origin: 'library' as const
		};
		expect(restoreQuestion(deployed, true)).toEqual({
			title: 'Restore previous poster?',
			message:
				'Restores your poster from before deployment 2. The current poster is backed up first.',
			confirmLabel: 'Restore',
			tone: 'bad'
		});
		expect(restoreQuestion({ ...deployed, previous_origin: 'marquee' }, true).message).toBe(
			"Restores Marquee's poster from before deployment 2. The current poster is backed up first."
		);
		// With no poster in the folder nothing is overwritten, and there is nothing to back up.
		expect(restoreQuestion(deployed, false)).toEqual({
			title: 'Restore previous poster?',
			message: 'Restores your poster from before deployment 2.',
			confirmLabel: 'Restore',
			tone: 'gold'
		});
		expect(restoreQuestion({ id: 2, previous_sha256: null, previous_origin: null }, true)).toEqual({
			title: 'Remove current poster?',
			message:
				'Removes the current poster: there was none before deployment 2. It is backed up first.',
			confirmLabel: 'Remove',
			tone: 'bad'
		});
	});
});
