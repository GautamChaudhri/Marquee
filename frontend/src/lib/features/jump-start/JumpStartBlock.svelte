<script lang="ts">
	/** The Taste page while jump start is active: how far it is, and the way to the posters to
	 *  choose. It follows jump start by itself; once the profile is built the page shows that. */
	import { onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { follow } from '#lib/poll.ts';
	import { jumpStart, refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { reviewWait } from '#lib/stores/review.ts';
	import ProfileBlock from '#lib/features/taste/ProfileBlock.svelte';
	import Button from '#lib/ui/Button.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Facts from './Facts.svelte';
	import { chosenOf, factsOf, JUMP_TEXT } from './jumpStart.ts';
	import JumpStartProblem from './JumpStartProblem.svelte';

	let { onBuilt }: { onBuilt: () => void } = $props();

	const jump = $derived($jumpStart);

	onMount(() => {
		let gone = false;
		const standing = follow(async () => {
			await refreshJumpStart();
			// Said with every read, so that a page whose own read then fails is told again.
			if (!gone && get(jumpStart)?.phase === 'ready') onBuilt();
		}, reviewWait);
		void standing.now();
		return () => {
			gone = true;
			standing.stop();
		};
	});
</script>

{#if jump}
	<ProfileBlock from="Chosen posters" testid="jump-start-block">
		<p role="status">{`${JUMP_TEXT.inProgress} · `}<Facts facts={factsOf(jump)} /></p>
		{#snippet action()}
			<Button href="/review">{JUMP_TEXT.openReview}</Button>
		{/snippet}
		{#snippet below()}
			<div class="progress">
				<ProgressBar value={jump.liked / jump.target} label="Chosen: {chosenOf(jump)}" />
			</div>
			{#if jump.problem}<JumpStartProblem problem={jump.problem} />{/if}
		{/snippet}
	</ProfileBlock>
{/if}

<style>
	.progress {
		padding-top: var(--space-12);
	}
</style>
