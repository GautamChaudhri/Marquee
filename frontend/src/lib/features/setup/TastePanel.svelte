<script lang="ts">
	/** Step 5's taste profile panel. Once the first sync is done it says how many library
	 *  posters a seed would read and offers to build the profile; the job then reads them
	 *  (the wall fills with the library's own posters as they are read) and builds the
	 *  profile. A job already queued or running when the page opens is followed, not queued
	 *  again. It never holds up "Open Marquee". */
	import { onDestroy } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SeedPreview } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import { isFinal } from '#lib/features/jobs/jobs.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import { postersRead, seedStage, sentence, wallTiles } from './taste';

	let { synced }: { synced: boolean } = $props();

	let preview = $state<SeedPreview | null>(null);
	let error = $state<string | null>(null);

	const action = new JobAction(
		() => call(api.POST('/api/taste/seed')),
		'Taste profile',
		() => void readPreview()
	);
	const job = $derived(action.job ?? preview?.job ?? null);
	const stage = $derived(seedStage(job));
	const active = $derived(stage === 'queued' || stage === 'reading' || stage === 'building');
	const built = $derived((preview?.exemplars ?? 0) > 0);
	const total = $derived(preview?.staged ?? preview?.posters ?? 0);
	const read = $derived(postersRead(job, total));
	const tiles = $derived(preview ? wallTiles(preview.movie_ids) : []);
	const showWall = $derived(active || stage === 'built');
	const nothing = $derived(preview !== null && preview.posters === 0 && preview.staged === null);
	const canBuild = $derived(
		synced && preview !== null && !built && !active && preview.refusal === null
	);

	const PROFILE_WORDS = {
		queued: 'Queued',
		reading: 'Reading posters',
		building: 'Building',
		built: 'Built',
		failed: 'Failed'
	} as const;
	const profileWord = $derived(
		built ? 'Built' : stage !== null && stage !== 'built' ? PROFILE_WORDS[stage] : 'Not built'
	);

	async function readPreview() {
		const result = await call(api.GET('/api/taste/seed/preview'));
		if (!result.ok) {
			error = result.message;
			return;
		}
		error = null;
		preview = result.data;
	}

	// Read once the sync is done; follow a job a reload found under way.
	$effect(() => {
		if (!synced) return;
		void readPreview().then(() => {
			const found = preview?.job;
			if (found && !isFinal(found.state) && action.job === null) void action.start();
		});
	});
	onDestroy(() => action.stop());
</script>

<section class="st-card" aria-labelledby="taste-profile" data-testid="setup-taste">
	<div class="st-head">
		<h2 id="taste-profile">Taste profile</h2>
		<span class="st-end">
			{#if canBuild}
				<Button
					variant="primary"
					busy={action.active}
					onclick={() => void action.start()}
					data-testid="setup-seed">Build taste profile</Button
				>
			{/if}
		</span>
	</div>
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" />
	{:else}
		<div class="st-row">
			<span class="st-label">Profile</span>
			<span class="st-value" data-testid="setup-profile">{profileWord}</span>
			<span></span>
		</div>
		{#if synced && preview && !built && !active && stage === null && preview.refusal === null}
			<div class="st-row">
				<span class="st-label">Posters to read</span>
				<span class="st-value" data-testid="setup-seed-count">{total}</span>
				<span></span>
			</div>
		{/if}
		{#if showWall && total > 0}
			<div class="st-row">
				<span class="st-label">Posters read</span>
				<span class="st-value" data-testid="setup-posters-read">{read} of {total}</span>
				<span></span>
			</div>
			<div class="progress">
				<ProgressBar value={total ? read / total : 0} label="Posters read: {read} of {total}" />
			</div>
			{#if tiles.length}
				<div class="wall-frame">
					<ul class="wall" aria-hidden="true" data-testid="setup-wall">
						{#each tiles as tile (tile.id)}
							<li class:lit={tile.place < read}>
								{#if tile.place < read}
									<img src="/api/movies/{tile.id}/poster?width=160" alt="" loading="lazy" />
								{/if}
							</li>
						{/each}
					</ul>
				</div>
			{/if}
		{/if}
		{#if !synced}
			<p class="st-note">Starts after the library sync.</p>
		{:else if stage === 'failed' && !built && job?.error}
			<Notice tone="bad" message={job.error} />
		{:else if !built && !active && nothing}
			<p class="st-note" data-testid="setup-seed-note">The profile starts from your reviews.</p>
		{:else if !built && !active && preview?.refusal}
			<p class="st-note" data-testid="setup-seed-note">{sentence(preview.refusal)}.</p>
		{/if}
	{/if}
</section>

<style>
	.progress {
		padding: 4px 0 12px;
	}
	.wall-frame {
		container-type: inline-size;
	}
	.wall {
		list-style: none;
		margin: 0;
		padding: 0 0 4px;
		display: grid;
		grid-template-columns: repeat(16, 1fr);
		gap: 6px;
	}
	@container (max-width: 520px) {
		.wall {
			grid-template-columns: repeat(8, 1fr);
		}
	}
	.wall li {
		aspect-ratio: 2 / 3;
		border-radius: 3px;
		background: var(--ink2);
		border: 1px solid var(--line);
		overflow: hidden;
	}
	.wall li.lit {
		border-color: var(--gold-deep);
	}
	.wall img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
		animation: arrive 0.35s ease-out;
	}
	@keyframes arrive {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}
</style>
