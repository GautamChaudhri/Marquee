<script lang="ts">
	/** Welcome: the system check, one row a check with its status dot. A failed row names its
	 *  fix. Setup begins once the database and the worker pass; model files, the processor,
	 *  and the library mount only warn. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SetupChecks } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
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

<Card labelledby="health-check">
	<CardHead title="Health check" id="health-check">
		{#snippet actions()}
			<Button busy={checking} onclick={check} data-testid="setup-check-again">Check again</Button>
		{/snippet}
	</CardHead>
	{#if error}
		<Notice plain tone="bad" message="Failed to load: {error}" />
	{:else if !answer}
		<Notice plain tone="loading" message="Checking…" />
	{:else}
		{#each answer.checks as row (row.name)}
			<Row label={row.name} testid="setup-check">
				<span class="line {row.state}">
					<span class="dot"
						><StatusDot inline tone={TONE[row.state]} label={WORD[row.state]} /></span
					>
					<span>{row.line}</span>
				</span>
			</Row>
		{/each}
	{/if}
</Card>

<StepFooter label="Begin setup" disabled={!answer?.ready} {onNext} testid="setup-begin" />

<style>
	/* The dot keeps to the first line of its text, however the text wraps. */
	.line {
		display: flex;
		gap: 9px;
		line-height: 1.5;
	}
	.dot {
		display: inline-flex;
		align-items: center;
		height: 1lh;
	}
	.failed {
		color: var(--bad);
	}
	.warning {
		color: var(--warn-copy);
	}
</style>
