<script lang="ts">
	import { api, call } from '#lib/api/client.ts';
	import type { FeedbackResult, Job } from '#lib/api/types.ts';
	import { describeJob, followJob } from '#lib/features/jobs/jobs.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { randomUuid } from '#lib/uuid.ts';
	import { removeConfirmation, removedLines } from './taste';

	/** "Stop learning from this" for one poster the profile learns from: the button (only
	 *  while it is active), the confirmation, and what was recorded, with the rebuild it
	 *  queued followed to its end. `onRemoved` runs once the removal is recorded. */
	let {
		exemplar,
		onRemoved
	}: {
		exemplar: { id: number; title: string; state: string; liked: boolean };
		onRemoved: (result: FeedbackResult) => void;
	} = $props();

	let asking = $state(false);
	let busy = $state(false);
	let error = $state<string | null>(null);
	let done = $state<{ result: FeedbackResult; status: number; title: string } | null>(null);
	let rebuild = $state<Job | null>(null);
	// One key per confirmation, so a second press of the same one is the same removal.
	let key = randomUuid();

	// Another poster selected: start afresh (a new object for the same poster is not one).
	const id = $derived(exemplar.id);
	$effect(() => {
		void id;
		asking = false;
		error = null;
		done = null;
	});

	$effect(() => {
		rebuild = null;
		const id = done?.result.jobs.rebuild;
		return id ? followJob(id, (job) => (rebuild = job)) : undefined;
	});

	async function remove() {
		busy = true;
		error = null;
		const title = exemplar.title;
		const result = await call(
			api.POST('/api/taste/exemplars/{exemplar_id}/remove', {
				params: { path: { exemplar_id: exemplar.id } },
				body: { idempotency_key: key }
			})
		);
		busy = false;
		asking = false;
		if (!result.ok) {
			error = result.message;
			return;
		}
		key = randomUuid();
		done = { result: result.data, status: result.status, title };
		onRemoved(result.data);
	}
</script>

{#if done}
	<div class="result" role="status" data-testid="removed-result">
		{#each removedLines(done.result.event, done.title, done.status) as line (line)}
			<p>{line}</p>
		{/each}
		{#if done.result.jobs.rebuild}
			<p class="job" data-testid="removed-rebuild">
				Taste rebuild job {done.result.jobs.rebuild}: {rebuild ? describeJob(rebuild) : 'reading…'}
				<a href="/activity?job={done.result.jobs.rebuild}">Activity</a>
			</p>
		{/if}
	</div>
{:else if exemplar.state === 'active'}
	<Button onclick={() => (asking = true)} data-testid="stop-learning"
		>Stop learning from this</Button
	>
{/if}
{#if error}
	<Notice tone="bad" message="Marquee did not stop learning from it. {error}" />
{/if}

<ConfirmDialog
	open={asking}
	title="Stop learning from this poster?"
	message={removeConfirmation(exemplar.title, exemplar.liked)}
	confirmLabel="Stop learning from this"
	tone="bad"
	{busy}
	onConfirm={remove}
	onCancel={() => (asking = false)}
/>

<style>
	.result {
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 13px;
		color: var(--muted);
	}
	.result p {
		margin: 0;
		line-height: 1.5;
	}
	.result p:first-child {
		color: var(--text);
	}
	.job a {
		color: var(--gold-copy);
		margin-left: 4px;
	}
</style>
