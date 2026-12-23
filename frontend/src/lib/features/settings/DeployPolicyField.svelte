<script lang="ts">
	/** The "Deploy policy" row: Off, Missing, or All, with a line on what the choice does.
	 *  The Automation tab and the setup page's Posters step both use it; each saves `value`
	 *  its own way and asks before saving "All". An unranked run has no top pick to deploy, so
	 *  while runs are unranked the row is off and keeps its value. */
	import type { AppSettings } from '#lib/api/types.ts';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import { POLICIES, POLICY_LABELS, POLICY_LINES, POLICY_UNUSED } from './settings.ts';

	let {
		value = $bindable(),
		unranked = false
	}: { value: AppSettings['deploy_policy']; unranked?: boolean } = $props();

	const options = POLICIES.map((policy) => ({ value: policy, label: POLICY_LABELS[policy] }));
</script>

{#snippet line()}
	{#if unranked}
		{POLICY_UNUSED}
	{:else}
		<span class:bad={value === 'all'}>{POLICY_LINES[value]}</span>
	{/if}
{/snippet}

<Row label="Deploy policy" labelId="policy-label" note={line} noteTestid="policy-line">
	<Segmented
		name="deploy-policy"
		{options}
		bind:value
		labelledby="policy-label"
		disabled={unranked}
		testid="policy"
	/>
</Row>

<style>
	.bad {
		color: var(--bad);
	}
</style>
