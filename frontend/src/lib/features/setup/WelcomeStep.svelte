<script lang="ts">
	/** Welcome: the system check, one row a check with its status dot. A failed row names its
	 *  fix. Setup begins once the database and the worker pass; model files, the processor,
	 *  and the library mount only warn. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SetupChecks } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import StepFooter from './StepFooter.svelte';

	let { onNext }: { onNext: () => void } = $props();

	let answer = $state<SetupChecks | null>(null);
	let error = $state<string | null>(null);
	let checking = $state(false);

	const TONE = { passed: 'good', warning: 'warn', failed: 'bad' } as const;
	const WORD = { passed: 'Passed', warning: 'Warning', failed: 'Failed' } as const;

	async function check() {
		checking = true;
		error = null;
		const result = await call(api.GET('/api/setup/checks'));
		checking = false;
		if (result.ok) answer = result.data;
		else error = result.message;
	}

	onMount(() => {
		void check();
	});
</script>

<section class="st-card" aria-labelledby="system-check">
	<div class="st-head">
		<h2 id="system-check">System check</h2>
		<span class="st-end">
			<Button busy={checking} onclick={check} data-testid="setup-check-again">Check again</Button>
		</span>
	</div>
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" />
	{:else if !answer}
		<Notice tone="loading" message="Checking…" />
	{:else}
		{#each answer.checks as row (row.name)}
			<div class="st-row check" data-testid="setup-check">
				<span class="st-label name">
					<StatusDot inline tone={TONE[row.state]} label={WORD[row.state]} />
					{row.name}
				</span>
				<span class="st-value line {row.state}">{row.line}</span>
				<span></span>
			</div>
		{/each}
	{/if}
</section>

<StepFooter label="Begin setup" disabled={!answer?.ready} {onNext} testid="setup-begin" />

<style>
	.name {
		display: inline-flex;
		align-items: center;
		gap: 9px;
		color: var(--text);
		font-weight: 550;
	}
	.line {
		color: var(--muted);
	}
	.line.failed {
		color: var(--bad);
	}
	.line.warning {
		color: var(--warn-copy);
	}
</style>
