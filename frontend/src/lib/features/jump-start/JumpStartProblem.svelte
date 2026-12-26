<script lang="ts">
	/** What keeps an active jump start from going on by itself, with "Try again": a start queues
	 *  the runs or the library's read again, and a rebuild builds the profile. */
	import { onDestroy, tick } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { JumpStart } from '#lib/api/types.ts';
	import { stillHere } from '#lib/stillHere.ts';
	import { refreshJumpStart, startJumpStart } from '#lib/stores/jumpStart.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { JUMP_TEXT, refusedLine } from './jumpStart.ts';

	let {
		problem,
		toTaste = false,
		onRetried = async () => {},
		onSolved = () => {}
	}: {
		/** One of the API's, or `canceled`: no run is left, which is no failure. */
		problem: NonNullable<JumpStart['problem']> | { kind: 'canceled'; text: string };
		/** Lead to the Taste page when it is the profile that was not built. */
		toTaste?: boolean;
		/** Read again what the page shows of it. */
		onRetried?: () => Promise<void>;
		/** It worked: this line is gone, and the button in it. Put the focus where jump start is
		 *  named. */
		onSolved?: () => void;
	} = $props();

	const canceled = $derived(problem.kind === 'canceled');

	let busy = $state(false);
	let gone = false;
	onDestroy(() => (gone = true));

	async function retry() {
		const here = stillHere();
		const [retried, solved] = [onRetried, onSolved];
		busy = true;
		if (problem.kind === 'profile') {
			const result = await call(api.POST('/api/taste/rebuild', { body: { force: false } }));
			if (!result.ok && here()) toast(`Not queued: ${result.message}`, 'bad');
			await refreshJumpStart();
		} else {
			const result = await startJumpStart(null);
			if (!result.ok && here()) toast(refusedLine('Not started', result.message), 'bad');
		}
		if (!here()) return;
		const read = retried();
		await tick();
		// The status alone ends a problem; that runs are queued again, the list says.
		if (!gone) {
			await read;
			await tick();
		}
		busy = false;
		if (gone && here() && document.activeElement === document.body) solved();
	}
</script>

<Notice
	plain
	tone={canceled ? 'info' : 'bad'}
	message={problem.text}
	testid={canceled ? 'jump-start-none-queued' : 'jump-start-problem'}
>
	{#snippet action()}
		<Button size="sm" {busy} onclick={() => void retry()}>Try again</Button>
		{#if toTaste && problem.kind === 'profile'}
			<TextLink inline href="/taste">{JUMP_TEXT.openTaste}</TextLink>
		{/if}
	{/snippet}
</Notice>
