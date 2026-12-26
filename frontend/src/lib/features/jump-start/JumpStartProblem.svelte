<script lang="ts">
	/** What keeps an active jump start from going on by itself, with "Try again": a start queues
	 *  the runs or the library's read again, and a rebuild builds the profile. */
	import { api, call } from '#lib/api/client.ts';
	import type { JumpStart } from '#lib/api/types.ts';
	import { refreshJumpStart, startJumpStart } from '#lib/stores/jumpStart.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { JUMP_TEXT, refusedLine } from './jumpStart.ts';

	let {
		problem,
		toTaste = false,
		onRetried = () => {}
	}: {
		problem: NonNullable<JumpStart['problem']>;
		/** Lead to the Taste page when it is the profile that was not built. */
		toTaste?: boolean;
		onRetried?: () => void;
	} = $props();

	let busy = $state(false);

	async function retry() {
		busy = true;
		if (problem.kind === 'profile') {
			const result = await call(api.POST('/api/taste/rebuild', { body: { force: false } }));
			if (!result.ok) toast(`Not queued: ${result.message}`, 'bad');
			await refreshJumpStart();
		} else {
			const result = await startJumpStart(null);
			if (!result.ok) toast(refusedLine('Not started', result.message), 'bad');
		}
		busy = false;
		onRetried();
	}
</script>

<Notice plain tone="bad" message={problem.text} testid="jump-start-problem">
	{#snippet action()}
		<Button size="sm" {busy} onclick={() => void retry()}>Try again</Button>
		{#if toTaste && problem.kind === 'profile'}
			<TextLink inline href="/taste">{JUMP_TEXT.openTaste}</TextLink>
		{/if}
	{/snippet}
</Notice>
