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
	import { phrase } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Row from '#lib/ui/Row.svelte';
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

	/** Read what a seed would do, and follow a job found under way. */
	async function load() {
		await readPreview();
		const found = preview?.job;
		if (found && !isFinal(found.state) && action.job === null) void action.start();
	}

	// Once the sync is done.
	$effect(() => {
		if (synced) void load();
	});
	onDestroy(() => action.stop());
</script>

<Card labelledby="taste-profile" testid="setup-taste">
	<CardHead title="Taste profile" id="taste-profile">
		{#snippet actions()}
			{#if canBuild}
				<Button busy={action.active} onclick={() => void action.start()} data-testid="setup-seed"
					>Build taste profile</Button
				>
			{/if}
		{/snippet}
	</CardHead>
	{#if error}
		<Notice plain tone="bad" message="Failed to load: {error}" onRetry={() => void load()} />
	{:else}
		<Row label="Status"><span data-testid="setup-profile">{profileWord}</span></Row>
		{#if synced && preview && !built && !active && stage === null && preview.refusal === null}
			<Row label="Posters to read"><span data-testid="setup-seed-count">{total}</span></Row>
		{/if}
		{#if showWall && total > 0}
			<Row label="Posters read">
				<span data-testid="setup-posters-read">{read} of {total}</span>
			</Row>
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
		{#if action.note}<Notice
				plain
				tone="bad"
				message={action.note}
				testid="setup-seed-refused"
			/>{/if}
		{#if synced && stage === 'failed' && !built && job?.error}
			<Notice plain tone="bad" message={phrase(job.error)} />
		{/if}
		{#if !synced || (!built && !active && preview)}
			<div class="notes">
				{#if !synced}
					<Note>Requires: Library sync</Note>
				{:else}
					{#if preview?.refusal && !(stage === 'failed' && job?.error)}
						<Note testid="setup-seed-note">{sentence(preview.refusal)}</Note>
					{/if}
					<Note testid="setup-seed-later">
						Runs: Available once the profile is built · Build later: Taste page
					</Note>
				{/if}
			</div>
		{/if}
	{/if}
</Card>

<style>
	.progress {
		padding: var(--space-4) 0 var(--space-12);
	}
	.notes {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		padding: var(--space-12) 0;
		border-top: 1px solid var(--line);
	}
	.wall-frame {
		container-type: inline-size;
	}
	.wall {
		list-style: none;
		margin: 0;
		padding: 0 0 var(--space-12);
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
		border-radius: var(--radius-xs);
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
