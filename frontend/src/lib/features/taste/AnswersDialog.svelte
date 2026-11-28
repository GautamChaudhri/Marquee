<script lang="ts">
	import { onMount } from 'svelte';
	import Button from '#lib/ui/Button.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { AnswerFeed } from './answerFeed.svelte.ts';
	import AnswerRows from './AnswerRows.svelte';

	/** Every answer, newest first, loading more as it scrolls, with the same rows and Undo as
	 *  the page, the answer's number, and a link to its run's review page. */
	let { onChanged, onClose }: { onChanged: () => void; onClose: () => void } = $props();

	const feed = new AnswerFeed(20);
	onMount(() => {
		void feed.reload();
	});
</script>

<Modal label="Your answers" {onClose} maxWidth="820px" testid="answers-dialog">
	<ModalHead
		label="Your answers"
		term="feedback"
		count={feed.items !== null ? String(feed.total) : null}
		{onClose}
	/>
	<div class="body">
		{#if feed.error && feed.items === null}
			<Notice tone="bad" message="Your answers could not be loaded. {feed.error}">
				{#snippet action()}<Button onclick={() => feed.reload()}>Try again</Button>{/snippet}
			</Notice>
		{:else if feed.items === null}
			<Notice tone="loading" message="Loading your answers…" />
		{:else if feed.items.length === 0}
			<Notice message="No feedback yet. Answer a run on the Review page." />
		{:else}
			<AnswerRows {feed} items={feed.items} full {onChanged} />
			{#if feed.error}<Notice
					tone="bad"
					message="More answers could not be loaded. {feed.error}"
				/>{/if}
			{#if feed.more}
				<LoadMore busy={feed.loading} paused={feed.error !== null} onMore={() => feed.loadMore()} />
			{/if}
		{/if}
	</div>
</Modal>

<style>
	.body {
		padding: 10px 22px 22px;
		overflow-y: auto;
		overscroll-behavior: contain;
	}
</style>
