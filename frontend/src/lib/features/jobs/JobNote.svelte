<script lang="ts">
	/** A job started from a page, in one line: "Sync: Queued · Job 12", with a link to it. */
	import type { Job } from '#lib/api/types.ts';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { jobLine } from './jobs.ts';

	let { label, job, testid }: { label: string; job: Job; testid?: string } = $props();
</script>

<p role="status" data-testid={testid}>
	{jobLine(label, job)}
	<TextLink inline href="/activity?job={job.id}">View in Activity</TextLink>
</p>

<style>
	p {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4) var(--space-12);
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
</style>
