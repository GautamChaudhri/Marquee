<script lang="ts">
	/** Jump start on the Review list, where its posters are chosen: how far it is and what to do;
	 *  that the profile is being built; and, once it is, the choice of ranked runs. */
	import { tick } from 'svelte';
	import {
		stopJumpStart,
		finishJumpStart,
		jumpStart,
		refreshJumpStart
	} from '#lib/stores/jumpStart.ts';
	import type { RunType } from '#lib/api/types.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Facts from './Facts.svelte';
	import {
		chosenOf,
		factsOf,
		guidance,
		JUMP_TEXT,
		noneQueued,
		refusedLine,
		STOP_CONFIRMATION,
		type Queue
	} from './jumpStart.ts';
	import JumpStartProblem from './JumpStartProblem.svelte';

	let {
		queue,
		onChanged,
		onOver
	}: {
		/** The movies on the list and on their way to it; null while that is not known. */
		queue: Queue | null;
		/** Runs were queued or canceled: read the list again. */
		onChanged: () => Promise<void>;
		/** Jump start was stopped or is complete, and the button that did it is gone. */
		onOver: () => void;
	} = $props();

	const jump = $derived($jumpStart?.state === 'active' ? $jumpStart : null);
	const said = $derived(jump ? guidance(jump, queue && queue.listed + queue.coming) : null);

	let heading = $state<HTMLElement>();

	// ── Stop ─────────────────────────────────────────────────────────────

	let asking = $state(false);
	let stopping = $state(false);
	let stopError = $state<string | null>(null);

	async function stop() {
		const here = stillHere();
		stopping = true;
		stopError = null;
		const result = await stopJumpStart();
		stopping = false;
		if (!here()) return;
		if (!result.ok) {
			stopError = refusedLine('Not stopped', result.message);
			void refreshJumpStart();
			return;
		}
		asking = false;
		void onChanged();
		await tick();
		onOver();
	}

	// ── The run type, once the profile is built ──────────────────────────

	let choosing = $state<RunType | null>(null);

	async function choose(runType: RunType) {
		const here = stillHere();
		choosing = runType;
		const result = await finishJumpStart(runType);
		choosing = null;
		if (!here()) return;
		if (!result.ok) {
			toast(refusedLine('Not saved', result.message), 'bad');
			void refreshJumpStart();
			return;
		}
		if (runType === 'ranked') toast(JUMP_TEXT.ranked, 'good');
		await tick();
		onOver();
	}
</script>

{#if jump && said}
	<div class="banner">
		<Card pad="even" labelledby="jump-start" testid="jump-start-banner">
			<div class="head">
				<h2 id="jump-start" tabindex="-1" bind:this={heading}>{JUMP_TEXT.name}</h2>
				<p class="facts" role="status" data-testid="jump-start-facts">
					<Facts facts={factsOf(jump)} />
				</p>
				{#if jump.phase === 'collecting'}
					<div class="stop">
						<Button
							size="sm"
							onclick={() => {
								stopError = null;
								asking = true;
							}}
							data-testid="jump-start-stop">{JUMP_TEXT.stop}</Button
						>
					</div>
				{/if}
			</div>
			{#if jump.phase === 'ready'}
				<p class="text">{JUMP_TEXT.ready}</p>
				<div class="foot">
					<Button
						variant="primary"
						busy={choosing === 'ranked'}
						disabled={choosing !== null}
						onclick={() => void choose('ranked')}>{JUMP_TEXT.toRanked}</Button
					>
					<Button
						busy={choosing === 'unranked'}
						disabled={choosing !== null}
						onclick={() => void choose('unranked')}>{JUMP_TEXT.keepUnranked}</Button
					>
				</div>
			{:else}
				<ProgressBar value={jump.liked / jump.target} label="Chosen: {chosenOf(jump)}" />
				{#if said.text}<p class="text">{said.text}</p>{/if}
				{#if said.note}<p class="text" data-testid="jump-start-note">{said.note}</p>{/if}
				{#if jump.problem}
					<JumpStartProblem
						problem={jump.problem}
						toTaste
						onRetried={onChanged}
						onSolved={() => heading?.focus()}
					/>
				{:else if noneQueued(jump, queue)}
					<JumpStartProblem
						problem={{ kind: 'canceled', text: JUMP_TEXT.noneQueued }}
						onRetried={onChanged}
						onSolved={() => heading?.focus()}
					/>
				{/if}
			{/if}
		</Card>
	</div>

	<ConfirmDialog
		open={asking}
		title={STOP_CONFIRMATION.title}
		message={STOP_CONFIRMATION.message}
		confirmLabel={JUMP_TEXT.stop}
		busy={stopping}
		onConfirm={() => void stop()}
		onCancel={() => (asking = false)}
	>
		{#if stopError}<Notice tone="bad" message={stopError} />{/if}
	</ConfirmDialog>
{/if}

<style>
	.banner {
		margin-bottom: var(--space-16);
	}
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-6) var(--space-12);
		margin-bottom: var(--space-12);
	}
	h2 {
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
	}
	.facts,
	.text {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.facts :global(b) {
		font-weight: 600;
	}
	.stop {
		align-self: center;
		margin-left: auto;
	}
	.text {
		max-width: 110ch;
		margin-top: var(--space-12);
	}
	.head + .text {
		margin-top: 0;
	}
	.foot {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8);
		margin-top: var(--space-12);
	}
</style>
