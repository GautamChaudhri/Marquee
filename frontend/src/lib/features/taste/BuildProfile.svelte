<script lang="ts">
	/** The Taste page while there is no taste profile and Marquee has liked posters to build one
	 *  from: enough for a first one, or those a lost one was built from. When it cannot be built,
	 *  the reason stays here. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import JobNote from '#lib/features/jobs/JobNote.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProfileBlock from './ProfileBlock.svelte';
	import { buildReason } from './taste.ts';

	let {
		liked,
		problem = null,
		onBuilt
	}: {
		/** The posters liked now. */
		liked: number;
		/** Why the last build, which the page did not follow, left none. */
		problem?: string | null;
		onBuilt: () => void;
	} = $props();

	const build = new JobAction(
		() => call(api.POST('/api/taste/rebuild', { body: { force: false } })),
		'Taste profile',
		() => onBuilt()
	);
	const reason = $derived(buildReason(build.job));
	const why = $derived(
		build.note ?? (reason ? `Not built: ${reason}` : build.job === null ? problem : null)
	);

	// A build under way, which an answer queued, is followed: a press answers that same job.
	onMount(async () => {
		const mine = build.job;
		const result = await call(
			api.GET('/api/jobs', {
				params: { query: { kind: ['taste_rebuild'], state: ['queued', 'running'], limit: 1 } }
			})
		);
		if (!gone && result.ok && result.data.items.length > 0 && build.job === mine)
			void build.start();
	});

	let gone = false;
	onDestroy(() => {
		gone = true;
		build.stop();
	});
</script>

<ProfileBlock from="Liked posters" testid="build-profile">
	{#if !build.active}
		<p>Posters: <span class="count" data-testid="build-profile-count">{liked}</span></p>
	{:else if build.job}
		<JobNote label="Build" job={build.job} testid="build-profile-job" />
	{/if}
	{#snippet action()}
		<Button
			variant="primary"
			busy={build.active}
			onclick={() => void build.start()}
			data-testid="build-profile-start">Build taste profile</Button
		>
	{/snippet}
	{#snippet below()}
		{#if why && !build.active}
			<Notice plain tone="bad" message={why} testid="build-profile-reason" />
		{/if}
	{/snippet}
</ProfileBlock>
