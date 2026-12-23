import { describe, expect, it } from 'vitest';
import { blindLabel, deploymentSummary, restoreQuestion, restoreTarget, runSummary } from './runs';

describe('runs', () => {
	it('summarise a run', () => {
		const done = {
			run_type: 'ranked' as const,
			counts: {},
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

	it('give an unranked run’s posters and designs, and how one that failed ended', () => {
		const done = {
			run_type: 'unranked' as const,
			counts: { posters: 83, designs: 31 },
			state: 'completed' as const,
			candidate_count: 90,
			ranked_count: null,
			error: null,
			engine_status: 'completed'
		};
		expect(runSummary(done)).toBe('Posters: 83 · Designs: 31');
		expect(runSummary({ ...done, counts: null })).toBe('Posters: 0 · Designs: 0');
		expect(runSummary({ ...done, state: 'cancelled' })).toBe('Canceled');
	});

	it('say what a deployment did and what restoring it puts back', () => {
		const deploy = {
			action: 'deploy' as const,
			run_type: 'ranked' as const,
			initiated_by: 'owner' as const,
			new_sha256: 'a'.repeat(64),
			previous_sha256: 'b'.repeat(64),
			previous_origin: 'library' as const,
			source_file: 'x.jpg',
			restores_deployment_id: null
		};
		expect(deploymentSummary(deploy)).toBe('Deployed: Marquee pick');
		expect(deploymentSummary({ ...deploy, run_type: null })).toBe('Deployed: Marquee pick');
		expect(deploymentSummary({ ...deploy, run_type: 'unranked' })).toBe('Deployed: Chosen poster');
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
