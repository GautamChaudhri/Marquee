<script lang="ts">
	/** The Taste page while there is no taste profile: builds the first one. From the posters
	 *  Marquee already learns from when there are any, else from the posters in the movie
	 *  folders. When it cannot be built, the reason stays here. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SeedPreview } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import JobNote from '#lib/features/jobs/JobNote.svelte';
	import { isFinal } from '#lib/features/jobs/jobs.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { phrase } from '#lib/format.ts';
	import { buildReason } from './taste.ts';

	let {
		liked,
		records,
		onBuilt
	}: {
		/** The posters liked now, and every poster ever learned from: once there are any, the
		 *  profile is built from them alone. */
		liked: number;
		records: number;
		onBuilt: () => void;
	} = $props();

	let preview = $state<SeedPreview | null>(null);
	let error = $state<string | null>(null);

	const action = new JobAction(
		() =>
			records > 0
				? call(api.POST('/api/taste/rebuild', { body: { force: false } }))
				: call(api.POST('/api/taste/seed')),
		'Taste profile',
		() => {
			void read();
			onBuilt();
		}
	);
	const refusal = $derived(records > 0 ? null : (preview?.refusal ?? null));
	const ready = $derived(records > 0 || preview !== null);
	const count = $derived(records > 0 ? liked : (preview?.staged ?? preview?.posters ?? 0));
	const reason = $derived(buildReason(action.job) ?? refusal);
	const why = $derived(action.note ?? (reason && `Not built: ${phrase(reason)}`));

	async function read() {
		if (records > 0) return;
		const result = await call(api.GET('/api/taste/seed/preview'));
		if (!result.ok) {
			error = result.message;
			return;
		}
		error = null;
		preview = result.data;
	}

	let gone = false;
	onMount(async () => {
		await read();
		if (gone) return;
		const found = preview?.job;
		if (found && !isFinal(found.state)) void action.start();
	});
	onDestroy(() => {
		gone = true;
		action.stop();
	});
</script>

<Card pad="even" aria-label="Taste profile" testid="build-profile">
	<div class="line">
		<div class="words">
			<p>
				Required before any run · Built from: {records > 0 ? 'Liked posters' : 'Library posters'}
			</p>
			{#if ready && !action.active && refusal === null}
				<p>Posters: <span class="count" data-testid="build-profile-count">{count}</span></p>
			{/if}
			{#if action.active && action.job}
				<JobNote label="Build" job={action.job} testid="build-profile-job" />
			{/if}
		</div>
		{#if ready && refusal === null}
			<Button
				variant="primary"
				busy={action.active}
				onclick={() => void action.start()}
				data-testid="build-profile-start">Build taste profile</Button
			>
		{/if}
	</div>
	{#if error}
		<Notice plain tone="bad" message="Failed to load: {error}" onRetry={() => void read()} />
	{:else if !ready}
		<Notice plain tone="loading" message="Loading…" />
	{:else if why && !action.active}
		<Notice plain tone="bad" message={why} testid="build-profile-reason" />
	{/if}
</Card>

<style>
	.line {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-12) var(--space-20);
	}
	.words {
		display: flex;
		flex-direction: column;
		flex: 1 1 0;
		gap: var(--space-4);
		min-width: min(100%, 15rem);
	}
	p {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.count {
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
</style>
