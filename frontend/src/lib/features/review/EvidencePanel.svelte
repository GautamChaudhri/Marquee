<script lang="ts">
	import type { CandidateEvidence } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import EvidenceList from './EvidenceList.svelte';
	import { loadEvidence } from './evidence';

	/** One candidate's evidence, read when it is shown: the design popup's "why". */
	let { runId, candidateId }: { runId: number; candidateId: number } = $props();

	let evidence = $state<CandidateEvidence | null>(null);
	let failed = $state<string | null>(null);

	async function load(id: number) {
		evidence = null;
		failed = null;
		const result = await loadEvidence(runId, id);
		if (candidateId !== id) return;
		if (result.ok) evidence = result.data;
		else failed = result.message;
	}

	$effect(() => {
		void load(candidateId);
	});
</script>

<div class="panel" data-testid="design-evidence">
	{#if failed}
		<Notice tone="bad" message="What the engine found could not be loaded. {failed}">
			{#snippet action()}
				<Button onclick={() => load(candidateId)}>Try again</Button>
			{/snippet}
		</Notice>
	{:else if !evidence}
		<Notice tone="loading" message="Reading the run’s record…" />
	{:else}
		<EvidenceList {evidence} />
	{/if}
</div>

<style>
	.panel {
		padding-top: 12px;
		border-top: 1px solid var(--line);
	}
</style>
