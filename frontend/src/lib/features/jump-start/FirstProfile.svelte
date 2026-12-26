<script lang="ts">
	/** While there is no taste profile: setup's last step, and the Taste page. It asks who picked
	 *  the library's posters, and ends in one action. Enough hand-picked ones build the profile:
	 *  the job reads them (the wall fills with the library's own posters as they are read) and
	 *  builds from them; one already under way when the page opens is followed, not queued again.
	 *  Otherwise jump start is started, and setup then says how many runs are on their way. It
	 *  never holds up "Open Marquee". */
	import { onDestroy, tick } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SeedPreview } from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import { isFinal } from '#lib/features/jobs/jobs.ts';
	import { buildReason } from '#lib/features/taste/taste.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import { jumpStart, refreshJumpStart, startJumpStart } from '#lib/stores/jumpStart.ts';
	import { followReviews, refreshPendingReviews, runsComing } from '#lib/stores/review.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import {
		asksWhoPicked,
		JUMP_TEXT,
		libraryCount,
		offerOf,
		PICKED,
		refusedLine,
		startedLine,
		type Picked
	} from './jumpStart.ts';
	import JumpStartProblem from './JumpStartProblem.svelte';
	import { postersRead, seedStage, wallTiles } from './seed.ts';

	let {
		place,
		synced = true,
		onBuilt = () => {},
		onStarted = () => line?.focus()
	}: {
		/** The Taste page's header says that there is no profile, so the card does not. */
		place: 'setup' | 'taste';
		/** Nothing is known of the library before its first sync. */
		synced?: boolean;
		/** A build ended, or a profile was found. */
		onBuilt?: () => void;
		/** Jump start started, and the button that did it is gone: put the focus where its news
		 *  is. */
		onStarted?: () => void;
	} = $props();

	let preview = $state<SeedPreview | null>(null);
	let ready = $state(false);
	let error = $state<string | null>(null);

	const action = new JobAction(
		() => call(api.POST('/api/taste/seed')),
		'Taste profile',
		() => {
			void read();
			onBuilt();
		}
	);
	const job = $derived(action.job ?? preview?.job ?? null);
	const stage = $derived(seedStage(job));
	const building = $derived(stage === 'queued' || stage === 'reading' || stage === 'building');
	const jump = $derived($jumpStart);
	const started = $derived(jump?.state === 'active');
	const built = $derived(ready || stage === 'built' || jump?.phase === 'ready');
	const total = $derived(preview ? libraryCount(preview) : 0);
	const postersDone = $derived(postersRead(job, total));
	const tiles = $derived(preview ? wallTiles(preview.movie_ids) : []);
	const showWall = $derived(building || stage === 'built');

	const PROFILE_WORDS = {
		queued: 'Queued',
		reading: 'Reading posters',
		building: 'Building',
		built: 'Built',
		failed: 'Failed'
	} as const;
	const profileWord = $derived.by(() => {
		if (built) return PROFILE_WORDS.built;
		if (jump?.phase === 'building') return PROFILE_WORDS.building;
		return building || reason ? PROFILE_WORDS[stage as 'failed'] : 'Not built';
	});

	// ── The question and the one action ──────────────────────────────────

	let picked = $state<Picked>('');
	/** The API's refusal of a start without an answer: it could read posters this page could not
	 *  offer to. */
	let required = $state<string | null>(null);
	let starting = $state(false);
	let startNote = $state<string | null>(null);

	/** Nothing is under way and nothing is built: there is something to decide. */
	const open = $derived(
		synced && preview !== null && jump !== null && !built && !building && !started
	);
	const asked = $derived(
		open &&
			(required !== null || (preview !== null && jump !== null && asksWhoPicked(jump, preview)))
	);
	const handPicked = $derived(asked && picked !== '' ? picked === 'yes' : null);
	const offer = $derived(
		open && preview && jump ? offerOf(jump, preview, asked, handPicked) : null
	);
	const variant = $derived(place === 'taste' ? 'primary' : 'secondary');
	/** Why the last build from the library left nothing: of interest while another could be made. */
	const reason = $derived(
		built || building || started || offer?.kind === 'start' || offer?.kind === 'blocked'
			? null
			: buildReason(job)
	);
	/** Why there can be none. Training posters that exist already are no reason to give: jump
	 *  start counts them. */
	const libraryNote = $derived(
		offer && jump?.state === 'off' && preview?.exemplars === 0 ? preview.refusal : null
	);
	const refused = $derived(startNote ?? (offer?.kind === 'build' ? action.note : null));
	const later = $derived(place === 'setup' && offer?.kind === 'build');

	async function start() {
		const here = stillHere();
		starting = true;
		startNote = null;
		const result = await startJumpStart(handPicked);
		starting = false;
		if (result.ok) {
			void refreshPendingReviews();
			await tick();
			if (!here()) return;
			// On the Taste page another block has this one's place by now.
			if (document.activeElement === document.body) onStarted();
			return;
		}
		if (gone) return;
		if (result.status === 422) required = result.message;
		else startNote = refusedLine('Not started', result.message);
		// Something changed since this was read: what is offered may be another thing now.
		void read();
	}

	function build() {
		startNote = null;
		void action.start();
	}

	/** The line that says it has started. */
	let line = $state<HTMLElement>();

	// ── Reading ──────────────────────────────────────────────────────────

	let gone = false;
	let reads = 0;

	async function read() {
		const mine = ++reads;
		const [found, taste, standing] = await Promise.all([
			call(api.GET('/api/taste/seed/preview')),
			call(api.GET('/api/taste')),
			refreshJumpStart()
		]);
		if (gone || mine !== reads) return;
		const failed = [found, taste, standing].find((result) => !result.ok);
		if (!found.ok || !taste.ok || failed) {
			error = failed && !failed.ok ? failed.message : null;
			return;
		}
		error = null;
		preview = found.data;
		ready = taste.data.profile_ready;
		if (ready) onBuilt();
	}

	/** Read where things stand, and follow a build found under way. */
	async function load() {
		await read();
		const found = preview?.job;
		if (!gone && found && !isFinal(found.state) && !action.active) action.follow(found);
	}

	// Once the sync is done.
	$effect(() => {
		if (synced) void load();
	});

	// Started: the runs on their way, until setup is left. On the Taste page the layout follows
	// them.
	$effect(() => {
		if (!started || place === 'taste') return;
		const standing = followReviews(refreshPendingReviews);
		void standing.now();
		return standing.stop;
	});

	onDestroy(() => {
		gone = true;
		action.stop();
	});
</script>

<Card labelledby="taste-profile" testid="first-profile">
	<CardHead title="Taste profile" id="taste-profile">
		{#snippet actions()}
			{#if offer?.kind === 'build'}
				<Button {variant} busy={action.active} onclick={build} data-testid="first-profile-build"
					>Build taste profile</Button
				>
			{:else if offer?.kind === 'start'}
				<Button
					{variant}
					busy={starting}
					onclick={() => void start()}
					data-testid="jump-start-start">{JUMP_TEXT.start}</Button
				>
			{/if}
		{/snippet}
	</CardHead>
	{#if error}
		<Notice plain tone="bad" message="Failed to load: {error}" onRetry={() => void load()} />
	{:else}
		{#if place === 'setup' || building}
			<Row label="Status"><span data-testid="first-profile-status">{profileWord}</span></Row>
		{/if}
		{#if synced && !preview}
			<Notice plain tone="loading" message="Loading…" />
		{/if}
		{#if asked}
			<Row
				label={JUMP_TEXT.question}
				labelId="hand-picked-label"
				note={JUMP_TEXT.questionNote}
				error={handPicked === null ? required : null}
				testid="hand-picked-row"
			>
				<Segmented
					name="hand-picked"
					options={PICKED}
					bind:value={picked}
					labelledby="hand-picked-label"
					disabled={starting}
					testid="hand-picked"
				/>
			</Row>
		{:else if started && jump && jump.hand_picked !== null}
			<Row label={JUMP_TEXT.question} labelId="hand-picked-label" note={JUMP_TEXT.questionNote}>
				<Segmented
					name="hand-picked"
					options={PICKED}
					value={jump.hand_picked ? 'yes' : 'no'}
					labelledby="hand-picked-label"
					disabled
					testid="hand-picked"
				/>
			</Row>
		{/if}
		{#if offer?.kind === 'build' && stage === null}
			<Row label="Posters to read"><span data-testid="first-profile-count">{total}</span></Row>
		{:else if offer?.kind === 'start' && jump?.state === 'stopped'}
			<Row label="Liked posters">
				<span data-testid="jump-start-liked">{jump.liked} of {jump.target} required</span>
			</Row>
		{:else if offer?.kind === 'start'}
			<Row label={JUMP_TEXT.name} note={offer.note} noteTestid="jump-start-note">
				<span data-testid="jump-start-line">{offer.line}</span>
			</Row>
		{:else if started && jump && !built}
			<Row label={JUMP_TEXT.name}>
				<span tabindex="-1" bind:this={line} data-testid="jump-start-line"
					>{startedLine(jump, $runsComing)}</span
				>
			</Row>
		{/if}
		{#if started && jump?.problem}<JumpStartProblem
				problem={jump.problem}
				onSolved={() => line?.focus()}
			/>{/if}
		{#if showWall && total > 0}
			<Row label="Posters read">
				<span data-testid="first-profile-read">{postersDone} of {total}</span>
			</Row>
			<div class="progress">
				<ProgressBar
					value={total ? postersDone / total : 0}
					label="Posters read: {postersDone} of {total}"
				/>
			</div>
			{#if tiles.length}
				<div class="wall-frame">
					<ul class="wall" aria-hidden="true" data-testid="first-profile-wall">
						{#each tiles as tile (tile.id)}
							<li class:lit={tile.place < postersDone}>
								{#if tile.place < postersDone}
									<img src="/api/movies/{tile.id}/poster?width=160" alt="" loading="lazy" />
								{/if}
							</li>
						{/each}
					</ul>
				</div>
			{/if}
		{/if}
		{#if refused}
			<Notice plain tone="bad" message={refused} testid="first-profile-refused" />
		{/if}
		{#if synced && reason}
			<Notice
				plain
				tone="bad"
				message={place === 'setup' ? reason : `Not built: ${reason}`}
				testid="first-profile-reason"
			/>
		{/if}
		{#if !synced || libraryNote || later}
			<div class="notes">
				{#if !synced}<Note>Requires: Library sync</Note>{/if}
				{#if libraryNote}<Note testid="first-profile-note">{libraryNote}</Note>{/if}
				{#if later}
					<Note testid="first-profile-later">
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
