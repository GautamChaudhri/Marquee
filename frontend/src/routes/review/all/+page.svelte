<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import {
		comesNext,
		END_MS,
		endWords,
		NEW_PASS,
		pass,
		PASS_TEXT,
		passRunHref,
		undone,
		type PreviousAnswer
	} from '#lib/features/review/pass.ts';
	import PassBar from '#lib/features/review/PassBar.svelte';
	import PreviousNotice from '#lib/features/review/PreviousNotice.svelte';
	import { pipelineLine } from '#lib/features/review/review.ts';
	import MarqueeSign from '#lib/features/setup/MarqueeSign.svelte';
	import { follow } from '#lib/poll.ts';
	import { readReviewList, reviewWait } from '#lib/stores/review.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';

	/** Where a "Review all" pass stands while it has no run open: it opens the first run (so it
	 *  is where a pass starts), waits for the runs still on their way, and says when it is over. */

	/** The runs the pass waits for; null until the list is read. */
	let coming = $state<{ running: number; queued: number } | null>(null);
	let ending = $state<{ board: string; line: string } | null>(null);
	let error = $state<string | null>(null);

	let gone = false;
	/** It was decided what comes after this page: a read still on its way decides nothing more. */
	let over = false;
	let asked = 0;
	let used = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function read(quiet: boolean) {
		const seq = ++asked;
		if (!quiet) error = null;
		const result = await readReviewList();
		if (gone || over || seq < used) return;
		if (!result.ok) {
			if (!quiet) error = result.message;
			return;
		}
		used = seq;
		error = null;
		const now = get(pass) ?? NEW_PASS;
		const step = comesNext(now, result.data);
		if (step.kind === 'wait') {
			coming = { running: result.data.running, queued: result.data.queued };
			return;
		}
		// Whatever opens now takes this page's place, so the browser's Back does not lead here.
		over = true;
		queue.stop();
		if (step.kind === 'run') await goto(passRunHref(step.run.run_id), { replace: true });
		else await end();
	}

	const queue = follow(read, reviewWait);

	/** The end: the sign for a moment, then the list. With less motion asked for, the list at
	 *  once, which says the same in a line. A pass that met no movie has nothing to say. */
	async function end() {
		const now = get(pass) ?? NEW_PASS;
		const words = endWords(now);
		const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		if (now.done.length > 0 && !still) {
			ending = words;
			timer = setTimeout(() => void toList(), END_MS);
			return;
		}
		await toList();
		if (now.done.length > 0) toast(`${words.board} · ${words.line}`, 'good');
	}

	async function toList() {
		await goto('/review', { replace: true });
	}

	async function afterUndo(answer: PreviousAnswer, wrote: boolean, here: boolean) {
		pass.update((now) => now && undone(now, answer, wrote));
		if (here) await goto(passRunHref(answer.runId));
	}

	onMount(() => {
		pass.update((now) => now ?? NEW_PASS);
		void queue.now();
	});

	onDestroy(() => {
		gone = true;
		queue.stop();
		clearTimeout(timer);
	});
</script>

<svelte:head><title>{PASS_TEXT.name} · Marquee</title></svelte:head>

{#if ending}
	<div class="stage" data-testid="pass-end">
		<div class="middle">
			<div class="sign"><MarqueeSign board={ending.board} headed size="small" /></div>
			<p class="line" role="status">{ending.line}</p>
			<TextLink href="/review">{PASS_TEXT.back}</TextLink>
		</div>
	</div>
{:else}
	<PassBar />
	{#if $pass?.previous}
		{@const previous = $pass.previous}
		<PreviousNotice {previous} runHref={passRunHref(previous.runId)} onUndone={afterUndo} />
	{/if}
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" onRetry={() => void queue.now()} />
	{:else if coming}
		<div class="stage" data-testid="pass-waiting">
			<div class="middle">
				<span class="turning" aria-hidden="true"></span>
				<h1>{PASS_TEXT.waiting}</h1>
				<p class="line" role="status">{pipelineLine(coming)}</p>
			</div>
		</div>
	{:else}
		<Notice tone="loading" message="Loading…" />
	{/if}
{/if}

<style>
	/* The middle of what is left of the window under the top bar. */
	.stage {
		display: grid;
		place-items: center;
		min-height: calc(100vh - var(--header-h) - 150px);
	}
	.middle {
		display: grid;
		justify-items: center;
		gap: var(--space-12);
		max-width: 100%;
		text-align: center;
	}
	.sign {
		width: 340px;
		max-width: 100%;
	}
	h1 {
		margin: 0;
		font-size: var(--fs-popup);
		font-weight: 600;
	}
	.line {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.turning {
		width: 18px;
		height: 18px;
		border: 2px solid var(--line2);
		border-top-color: var(--muted);
		border-radius: var(--radius-pill);
		animation: mq-spin 1s linear infinite;
	}
</style>
