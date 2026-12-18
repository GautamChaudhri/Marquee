<script lang="ts">
	import type { JobChildren } from '#lib/api/types.ts';
	import { batchSegments } from './activity';

	/** A batch's children as one bar, a segment for each state in its state's colour:
	 *  succeeded, running, queued, failed, cancelled. A reader hears the counts. */
	let { children, thin = false }: { children: JobChildren | null | undefined; thin?: boolean } =
		$props();

	const WORDS = {
		succeeded: 'Succeeded',
		running: 'Running',
		queued: 'Queued',
		failed: 'Failed',
		cancelled: 'Cancelled'
	} as const;

	const segments = $derived(batchSegments(children));
	const label = $derived(segments.map((s) => `${WORDS[s.state]}: ${s.count}`).join(' · '));
</script>

<div class="bar" class:thin role="img" aria-label={label || 'No movies'} data-testid="batch-bar">
	{#each segments as segment (segment.state)}
		<span class="seg {segment.state}" style:flex-grow={segment.share}></span>
	{/each}
</div>

<style>
	.bar {
		display: flex;
		gap: 1px;
		height: 6px;
		border-radius: var(--radius-pill);
		background: var(--line);
		overflow: hidden;
	}
	.bar.thin {
		height: 4px;
	}
	.seg {
		flex-basis: 0;
		min-width: 2px;
	}
	.succeeded {
		background: var(--good);
	}
	.running {
		background: var(--info);
	}
	.queued {
		background: var(--queue);
	}
	.failed {
		background: var(--bad);
	}
	.cancelled {
		background: var(--faint);
	}
</style>
