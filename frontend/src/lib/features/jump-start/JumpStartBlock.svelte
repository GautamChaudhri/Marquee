<script lang="ts">
	/** The Taste page while jump start is active: how far it is, and the way to the posters to
	 *  choose. Once the profile is built the page shows that in its place. */
	import { untrack } from 'svelte';
	import { notBuilt } from '#lib/features/taste/taste.ts';
	import { jumpStart } from '#lib/stores/jumpStart.ts';
	import ProfileBlock from '#lib/features/taste/ProfileBlock.svelte';
	import Button from '#lib/ui/Button.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Facts from './Facts.svelte';
	import { chosenOf, factsOf, JUMP_TEXT } from './jumpStart.ts';
	import JumpStartProblem from './JumpStartProblem.svelte';

	let { onBuilt }: { onBuilt: () => void } = $props();

	const jump = $derived($jumpStart);

	const built = $derived(jump?.phase === 'ready');
	$effect(() => {
		if (built) untrack(onBuilt);
	});

	/** For who pressed "Start jump start", whose card this takes the place of. */
	let line = $state<HTMLElement>();
	export function focus() {
		line?.focus();
	}
</script>

{#if jump}
	<ProfileBlock from="Chosen posters" testid="jump-start-block">
		<p role="status" tabindex="-1" bind:this={line}>
			{`${JUMP_TEXT.inProgress} · `}<Facts facts={factsOf(jump)} />
		</p>
		{#snippet action()}
			<Button href="/review">{JUMP_TEXT.openReview}</Button>
		{/snippet}
		{#snippet below()}
			<div class="progress">
				<ProgressBar value={jump.liked / jump.target} label="Chosen: {chosenOf(jump)}" />
			</div>
			{#if jump.problem}
				<JumpStartProblem
					problem={{ ...jump.problem, text: notBuilt(jump.problem.text) }}
					onSolved={focus}
				/>
			{/if}
		{/snippet}
	</ProfileBlock>
{/if}

<style>
	.progress {
		padding-top: var(--space-12);
	}
</style>
