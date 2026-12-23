<script lang="ts">
	import { tick } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { FeedbackResult, Job } from '#lib/api/types.ts';
	import { followJob } from '#lib/features/jobs/jobs.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import { randomUuid } from '#lib/uuid.ts';
	import { rebuildLine, REMOVE_CONFIRMATION, removedLine } from './taste';

	/** "Remove from training" for one training poster: the button (only while it is in use),
	 *  the confirmation, and what was recorded, with the rebuild it queued followed to its end.
	 *  `onRemoved` runs once the removal is recorded. It belongs to one poster: put it in a
	 *  `{#key}` of the poster's id, so what was said of one never stands under another. */
	let {
		exemplar,
		onRemoved
	}: {
		exemplar: { id: number; title: string; state: string };
		onRemoved: (result: FeedbackResult) => void;
	} = $props();

	let asking = $state(false);
	let busy = $state(false);
	let error = $state<string | null>(null);
	let done = $state<{ result: FeedbackResult; status: number } | null>(null);
	let rebuild = $state<Job | null>(null);
	let outcome = $state<HTMLElement>();
	let failure = $state<HTMLElement>();
	// One key per confirmation, so a second press of the same one is the same removal.
	let key = randomUuid();

	$effect(() => {
		rebuild = null;
		const id = done?.result.jobs.rebuild;
		return id ? followJob(id, (job) => (rebuild = job)) : undefined;
	});

	async function remove() {
		if (busy) return;
		busy = true;
		error = null;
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
			// The button stands at the end of a list or a panel that scrolls.
			await tick();
			failure?.scrollIntoView({ block: 'nearest' });
			return;
		}
		key = randomUuid();
		done = { result: result.data, status: result.status };
		onRemoved(result.data);
		// The button is gone, and the focus with it: it goes to what took its place.
		await tick();
		outcome?.focus();
	}
</script>

{#if error}
	<div class="failure" bind:this={failure}>
		<Notice tone="bad" message="Not removed: {error}" />
	</div>
{/if}
{#if done}
	<div class="result" role="status" tabindex="-1" bind:this={outcome} data-testid="removed-result">
		<p>{removedLine(done.result.event, done.status)}</p>
		{#if done.result.jobs.rebuild}
			<p class="job" data-testid="removed-rebuild">
				{rebuildLine(done.result.jobs.rebuild, rebuild)}
				<TextLink inline href="/activity?job={done.result.jobs.rebuild}">View in Activity</TextLink>
			</p>
		{/if}
	</div>
{:else if exemplar.state === 'active'}
	<Button variant="danger" onclick={() => (asking = true)} data-testid="stop-learning"
		>Remove from training</Button
	>
{/if}

<ConfirmDialog
	open={asking}
	title="Remove {exemplar.title} from training posters?"
	message={REMOVE_CONFIRMATION}
	confirmLabel="Remove from training"
	tone="bad"
	{busy}
	onConfirm={remove}
	onCancel={() => (asking = false)}
/>

<style>
	.failure {
		margin-bottom: var(--space-12);
	}
	.result {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		border-radius: var(--radius-xs);
		font-size: var(--fs-control);
	}
	p {
		margin: 0;
	}
	.job {
		color: var(--muted);
	}
</style>
