<script lang="ts">
	/** The Taste page while there is no taste profile: builds the first one. From the posters
	 *  Marquee already learns from when there are any, else from the posters in the movie
	 *  folders. When it cannot be built, the reason stays here. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SeedPreview } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import { describeJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import { sentence } from '#lib/features/setup/taste.ts';
	import Button from '#lib/ui/Button.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import Notice from '#lib/ui/Notice.svelte';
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
	const reason = $derived(action.note ?? buildReason(action.job) ?? refusal);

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

	onMount(async () => {
		await read();
		const found = preview?.job;
		if (found && !isFinal(found.state)) void action.start();
	});
	onDestroy(() => action.stop());
</script>

<section class="card" aria-label="Taste profile" data-testid="build-profile">
	<div class="head">
		<LabelTerm label="Taste profile" as="h2" />
		{#if ready && refusal === null}
			<Button
				variant="primary"
				busy={action.active}
				onclick={() => void action.start()}
				data-testid="build-profile-start">Build taste profile</Button
			>
		{/if}
	</div>
	<p>
		A run ranks posters by this profile, so none can start until it is built. It is built from
		{records > 0 ? 'the posters you like' : 'the posters in your movie folders'}.
	</p>
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}">
			{#snippet action()}<Button onclick={() => void read()}>Try again</Button>{/snippet}
		</Notice>
	{:else if !ready}
		<Notice tone="loading" message="Loading…" />
	{:else if action.active && action.job}
		<p class="line" role="status" data-testid="build-profile-job">
			Job {action.job.id}: {describeJob(action.job)}
			<a href="/activity?job={action.job.id}">View in Activity</a>
		</p>
	{:else}
		{#if refusal === null}
			<p class="line">
				Posters: <span data-testid="build-profile-count">{count}</span>
			</p>
		{/if}
		{#if reason}
			<div data-testid="build-profile-reason">
				<Notice tone="bad" message="Not built: {sentence(reason)}" />
			</div>
		{/if}
	{/if}
</section>

<style>
	.card {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--panel);
	}
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	p {
		margin: 0;
		max-width: 72ch;
		color: var(--muted);
		font-size: 13.5px;
		line-height: 1.5;
	}
	.line {
		color: var(--text);
	}
	.line a {
		margin-left: 6px;
		color: var(--gold-copy);
	}
</style>
